"""Read booking pack and RFID data from SQL Server on the Frappe host."""

from datetime import datetime
import time
import uuid
from types import SimpleNamespace

import frappe

from finished_good_pack_rfid_scan.errors import RfidError
from finished_good_pack_rfid_scan.i18n import message
from finished_good_pack_rfid_scan.plan import resolve_booking
from finished_good_pack_rfid_scan import start_metrics


DRIVERS = {"ODBC Driver 18 for SQL Server", "ODBC Driver 17 for SQL Server"}
READ_OBJECTS = (
    "dbo.T_BOOKING",
    "dbo.V_Booking",
    "dbo.T_BOOKING_CONTAINER",
    "dbo.T_CONTAINER",
    "dbo.T_BOOKING_SUBDO_DETAIL",
    "dbo.T_DO_INFO",
    "dbo.T_PO_INFO",
    "dbo.T_CONTAINER_PACK",
    "dbo.T_PACK",
    "dbo.V_Pack",
    "dbo.V_PackDetail",
)

BOOKING_HEADER_QUERY = """
SELECT DISTINCT
    vb.InnerBookingId AS innerBookingId,
    vb.DispBookingId AS dispBookingId,
    vb.BookingRequestNo AS bookingRequestNo,
    vb.ConPreShipPackCnt AS conPreShipPackCnt,
    vb.ConActShipPackCnt AS conActShipPackCnt,
    b.ModifyTime AS modifyTime
FROM dbo.V_Booking AS vb
INNER JOIN dbo.T_BOOKING AS b
    ON b.InnerBookingId = vb.InnerBookingId
WHERE b.IsDel = 0
  AND (vb.InnerBookingId = ? OR vb.DispBookingId = ? OR vb.BookingRequestNo = ?)
"""

BOOKING_SOURCES_QUERY = """
SELECT DISTINCT
    c.InnerContainerId AS innerContainerId,
    c.DispContainerId AS dispContainerId,
    vp.OrderNo AS orderNo,
    vp.DONo AS doNo,
    vp.SetCode AS setCode,
    COALESCE(po.SampleCode, vp.SampleCode) AS sampleCode,
    vp.DispPackNum AS usedPackNum,
    bsd.LoadQuantity AS quantity,
    COALESCE(di.Warehouse, vp.Warehouse) AS warehouse,
    bc.IsDel AS sourceIsDel,
    bc.IsVirtual AS isVirtual
FROM dbo.T_BOOKING AS b
INNER JOIN dbo.T_BOOKING_CONTAINER AS bc
    ON bc.InnerBookingId = b.InnerBookingId
   AND bc.IsDel = 0
   AND bc.IsVirtual = 0
INNER JOIN dbo.T_CONTAINER AS c
    ON c.InnerContainerId = bc.InnerContainerId
   AND c.IsDel = 0
INNER JOIN dbo.T_CONTAINER_PACK AS cp
    ON cp.InnerContainerId = c.InnerContainerId
   AND cp.IsDel = 0
INNER JOIN dbo.T_PACK AS p
    ON p.InnerPackNum = cp.InnerPackNum
   AND p.IsDel = 0
INNER JOIN dbo.V_Pack AS vp
    ON vp.InnerPackNum = p.InnerPackNum
LEFT JOIN dbo.T_DO_INFO AS di
    ON di.DONo = vp.DONo
   AND di.OrderNo = vp.OrderNo
   AND di.IsDel = 0
LEFT JOIN dbo.T_PO_INFO AS po
    ON po.OrderNo = vp.OrderNo
   AND po.IsDel = 0
LEFT JOIN dbo.T_BOOKING_SUBDO_DETAIL AS bsd
    ON bsd.BookingRequestNo = b.BookingRequestNo
   AND bsd.PONo = vp.OrderNo
   AND bsd.DONo = vp.DONo
   AND bsd.SetCode = vp.SetCode
WHERE b.InnerBookingId = ?
  AND b.IsDel = 0
"""

BOOKING_QUERY = """
SELECT DISTINCT
    vp.InnerPackNum AS innerPackNum,
    vp.DispPackNum AS dispPackNum,
    vp.OrderNo AS orderNo,
    vp.DONo AS doNo,
    vp.SetCode AS setCode,
    vp.SampleCode AS sampleCode,
    vp.ItemCode AS itemCode,
    vp.QtyPerSet AS qtyPerSet,
    vp.Warehouse AS warehouse,
    vp.ShipToPortCode AS shipToPortCode,
    vp.ShipToPort AS shipToPort,
    vpd.RFID AS rfid,
    vpd.SKUCode AS skuCode,
    vpd.ColorCode AS colorCode,
    vpd.Color AS colorName,
    vpd.SizeCode AS sizeCode,
    vpd.Size AS sizeName,
    vpd.IsMetalCheck AS isMetalCheck
FROM dbo.T_BOOKING AS b
INNER JOIN dbo.T_BOOKING_CONTAINER AS bc
    ON bc.InnerBookingId = b.InnerBookingId
   AND bc.IsDel = 0
   AND bc.IsVirtual = 0
INNER JOIN dbo.T_CONTAINER AS c
    ON c.InnerContainerId = bc.InnerContainerId
   AND c.IsDel = 0
INNER JOIN dbo.T_CONTAINER_PACK AS cp
    ON cp.InnerContainerId = c.InnerContainerId
   AND cp.IsDel = 0
INNER JOIN dbo.T_PACK AS p
    ON p.InnerPackNum = cp.InnerPackNum
   AND p.IsDel = 0
INNER JOIN dbo.V_Pack AS vp
    ON vp.InnerPackNum = p.InnerPackNum
LEFT JOIN dbo.V_PackDetail AS vpd
    ON vpd.InnerPackNum = p.InnerPackNum
WHERE b.InnerBookingId = ?
  AND b.IsDel = 0
"""


def _odbc_value(value):
    return "{" + str(value or "").replace("}", "}}") + "}"


def _clean(value):
    if value is None:
        return ""
    if isinstance(value, bytes):
        value = value.decode("ascii", errors="ignore")
    return str(value).replace("\x00", "").strip()


def enabled_account(company):
    db = getattr(frappe, "db", None)
    if not db or not callable(getattr(db, "table_exists", None)):
        return None
    if not db.table_exists("RFID SQL Account"):
        return None
    name = db.get_value("RFID SQL Account", {"company": company, "enabled": 1}, "name")
    if not name:
        return None
    account = frappe.get_doc("RFID SQL Account", name)
    password = account.get_password("password", raise_exception=False)
    if not password:
        raise RfidError("error.sql_account_password")
    if account.driver not in DRIVERS:
        raise RfidError("error.sql_driver_invalid")
    return account, password


def _connection_string(account, password):
    trust_certificate = "yes" if account.trust_server_certificate else "no"
    return ";".join((
        f"DRIVER={_odbc_value(account.driver)}",
        f"SERVER={_odbc_value(account.server)}",
        f"DATABASE={_odbc_value(account.database)}",
        f"UID={_odbc_value(account.username)}",
        f"PWD={_odbc_value(password)}",
        "Encrypt=yes",
        f"TrustServerCertificate={trust_certificate}",
    ))


def _assert_source_read_access(cursor):
    values = ",".join("(?)" for _ in READ_OBJECTS)
    cursor.execute(f"""
        SELECT
            source_object.object_name,
            HAS_PERMS_BY_NAME(source_object.object_name, N'OBJECT', N'SELECT')
        FROM (VALUES {values}) AS source_object(object_name)
    """, READ_OBJECTS)
    permissions_by_object = cursor.fetchall()
    for permission_row in permissions_by_object:
        if permission_row[1] != 1:
            raise RfidError("error.sql_select_required", 403)
    if len(permissions_by_object) != len(READ_OBJECTS):
        raise RfidError("error.sql_select_required", 403)


def _connect(account, password):
    try:
        import pyodbc
    except ImportError:
        raise RfidError("error.sql_driver_missing", 503) from None

    try:
        connection = pyodbc.connect(_connection_string(account, password), timeout=8)
        connection.timeout = 30
        return connection
    except pyodbc.Error:
        raise RfidError("error.sql_connection", 502) from None


def test_connection(server, database, username, password="", driver="ODBC Driver 18 for SQL Server",
                    trust_server_certificate=0, name=""):
    """Test SQL credentials and source permissions without saving them."""
    if not isinstance(password, str):
        password = ""
    if name:
        saved_account = frappe.get_doc("RFID SQL Account", name)
        saved_account.check_permission("write")
        if not password.strip():
            password = saved_account.get_password("password", raise_exception=False) or ""
    elif not (frappe.has_permission("RFID SQL Account", "create")
              or frappe.has_permission("RFID SQL Account", "write")):
        frappe.throw(message("error.sql_test_forbidden"), frappe.PermissionError)

    required = (server, database, username, password)
    if any(not isinstance(value, str) or not value.strip() for value in required):
        return {"success": False, "message": message("error.sql_test_fields")}
    if any(len(value) > limit for value, limit in ((server, 255), (database, 128),
                                                    (username, 128), (password, 1024))):
        return {"success": False, "message": message("error.sql_test_fields")}
    if not isinstance(driver, str) or driver not in DRIVERS:
        return {"success": False, "message": message("error.sql_driver_invalid")}

    trust_certificate = trust_server_certificate in (1, True, "1", "true", "True")
    account = SimpleNamespace(
        server=server,
        database=database,
        username=username,
        driver=driver,
        trust_server_certificate=trust_certificate,
    )
    connection = None
    try:
        connection = _connect(account, password)
        cursor = connection.cursor()
        _assert_source_read_access(cursor)
        probe_booking_id = "__rfid_sql_connection_test__" + uuid.uuid4().hex
        cursor.execute(BOOKING_HEADER_QUERY, (probe_booking_id,) * 3)
        cursor.fetchone()
        cursor.execute(BOOKING_SOURCES_QUERY, probe_booking_id)
        cursor.fetchone()
        cursor.execute(BOOKING_QUERY, probe_booking_id)
        cursor.fetchone()
    except RfidError as error:
        return {"success": False, "message": str(error)}
    except Exception:
        return {"success": False, "message": message("error.sql_query")}
    finally:
        if connection is not None:
            connection.close()

    return {"success": True, "message": message("success.sql_connection_test")}


def _row_dict(cursor, row):
    return dict(zip((column[0] for column in cursor.description), row))


def _as_int(value):
    try:
        return int(value or 0)
    except (TypeError, ValueError, OverflowError):
        return 0


def _market(code):
    if not code:
        return None
    return frappe.db.get_value("Market", {"code": code, "is_active": 1}, ["name", "name_en"], as_dict=True)


def load_booking(company, booking_id, market_lookup=None, configured=None):
    """Load booking header, assigned cartons and RFID details directly from SQL Server."""
    configured = configured or enabled_account(company)
    if not configured:
        raise RfidError("error.sql_account_missing")
    normalized_id = _clean(booking_id)
    if not normalized_id:
        raise RfidError("error.bookings_required")
    account, password = configured
    market_lookup = market_lookup or _market
    metrics = start_metrics.current()
    started = time.perf_counter() if metrics else None
    connection = _connect(account, password)
    if metrics:
        metrics.add("sql_connect_ms", start_metrics.elapsed(started))

    started = time.perf_counter() if metrics else None
    packs = {}
    details = {}
    try:
        cursor = connection.cursor()
        _assert_source_read_access(cursor)

        cursor.execute(BOOKING_HEADER_QUERY, (normalized_id,) * 3)
        header_rows = [_row_dict(cursor, row) for row in cursor.fetchall()]
        matching = [row for row in header_rows if normalized_id.casefold() in {
            _clean(row.get("innerBookingId")).casefold(),
            _clean(row.get("dispBookingId")).casefold(),
            _clean(row.get("bookingRequestNo")).casefold(),
        }]
        if not matching:
            raise RfidError("error.booking_missing", booking_id=normalized_id)
        booking_row = max(matching, key=lambda row: str(row.get("modifyTime") or ""))
        booking = {
            "innerBookingId": _clean(booking_row.get("innerBookingId")),
            "dispBookingId": _clean(booking_row.get("dispBookingId")),
            "bookingRequestNo": _clean(booking_row.get("bookingRequestNo")),
            "conPreShipPackCnt": _as_int(booking_row.get("conPreShipPackCnt")),
            "conActShipPackCnt": _as_int(booking_row.get("conActShipPackCnt")),
            "modifyTime": booking_row.get("modifyTime"),
        }
        if not booking["innerBookingId"]:
            raise RfidError("error.plan_invalid")
        if booking["conActShipPackCnt"] <= 0:
            raise RfidError("error.booking_unready", booking_id=normalized_id)

        cursor.execute(BOOKING_SOURCES_QUERY, booking["innerBookingId"])
        source_rows = [_row_dict(cursor, row) for row in cursor.fetchall()]
        sources_by_carton = {}
        for source in source_rows:
            source["innerContainerId"] = _clean(source.get("innerContainerId"))
            source["dispContainerId"] = _clean(source.get("dispContainerId"))
            source["orderNo"] = _clean(source.get("orderNo"))
            source["doNo"] = _clean(source.get("doNo"))
            source["setCode"] = _clean(source.get("setCode"))
            source["sampleCode"] = _clean(source.get("sampleCode"))
            source["usedPackNum"] = _clean(source.get("usedPackNum"))
            source["warehouse"] = _clean(source.get("warehouse"))
            source["sourceIsDel"] = _as_int(source.get("sourceIsDel"))
            source["isVirtual"] = bool(source.get("isVirtual"))
            if source.get("quantity") is None:
                raise RfidError("error.sql_source_quantity_missing", 502)
            try:
                source["quantity"] = int(float(source["quantity"]))
            except (TypeError, ValueError, OverflowError):
                raise RfidError("error.sql_source_quantity_invalid", 502) from None
            carton_key = (
                source["orderNo"].casefold(), source["doNo"].casefold(),
                source["usedPackNum"].casefold(),
            )
            prior = sources_by_carton.get(carton_key)
            if prior and prior["quantity"] != source["quantity"]:
                raise RfidError("error.sql_source_quantity_ambiguous", 502)
            sources_by_carton.setdefault(carton_key, source)
        sources = list(sources_by_carton.values())

        cursor.execute(BOOKING_QUERY, booking["innerBookingId"])
        for row in cursor.fetchall():
            value = _row_dict(cursor, row)
            pack_id = _clean(value.get("innerPackNum"))
            if not pack_id:
                continue
            pack = packs.setdefault(pack_id, {
                "innerPackNum": pack_id,
                "dispPackNum": _clean(value.get("dispPackNum")),
                "orderNo": _clean(value.get("orderNo")),
                "doNo": _clean(value.get("doNo")),
                "setCode": _clean(value.get("setCode")),
                "sampleCode": _clean(value.get("sampleCode")),
                "itemCode": _clean(value.get("itemCode")),
                "qtyPerSet": value.get("qtyPerSet") or 0,
                "warehouse": _clean(value.get("warehouse")),
                "shipToPortCode": _clean(value.get("shipToPortCode")),
                "shipToPort": _clean(value.get("shipToPort")),
            })
            rfid = _clean(value.get("rfid"))
            if not rfid:
                continue
            detail = {
                "innerPackNum": pack_id,
                "dispPackNum": _clean(value.get("dispPackNum")),
                "orderNo": _clean(value.get("orderNo")),
                "doNo": _clean(value.get("doNo")),
                "setCode": _clean(value.get("setCode")),
                "rfid": rfid,
                "skuCode": _clean(value.get("skuCode")),
                "colorCode": _clean(value.get("colorCode")),
                "colorName": _clean(value.get("colorName")),
                "sizeCode": _clean(value.get("sizeCode")),
                "sizeName": _clean(value.get("sizeName")),
                "isMetalCheck": _clean(value.get("isMetalCheck")),
            }
            details.setdefault(pack_id, {})[rfid] = detail
    except RfidError:
        raise
    except Exception:
        raise RfidError("error.sql_query", 502) from None
    finally:
        connection.close()

    if metrics:
        metrics.add("sql_query_ms", start_metrics.elapsed(started))
        metrics.count("cartons", len(packs))
        metrics.count("rfid_rows", sum(len(rows) for rows in details.values()))

    details_by_pack = {pack_id: list(rows.values()) for pack_id, rows in details.items()}
    started = time.perf_counter() if metrics else None
    plan = resolve_booking(company, booking, sources, list(packs.values()), details_by_pack, market_lookup)
    if metrics:
        metrics.add("plan_ms", start_metrics.elapsed(started))
    return plan, {
        "fullCheck": True,
        "checkedAtUtc": datetime.now().astimezone().isoformat(),
        "detailCalls": 0,
        "source": "sql_server",
    }


def preload_booking(company, booking_id):
    return refresh_booking(company, booking_id, full=True)[0]


def refresh_booking(company, booking_id, full=False, previous=None):
    """Refresh a booking from SQL; every refresh reads a complete SQL snapshot."""
    del full, previous
    return load_booking(company, booking_id)
