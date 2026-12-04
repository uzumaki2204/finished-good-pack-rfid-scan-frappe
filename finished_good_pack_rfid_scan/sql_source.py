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
    "dbo.T_BOOKING_CONTAINER",
    "dbo.T_CONTAINER",
    "dbo.T_CONTAINER_PACK",
    "dbo.T_PACK",
    "dbo.T_PACK_DETAIL",
    "dbo.V_Pack",
    "dbo.V_PackDetail",
)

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
        "ApplicationIntent=ReadOnly",
    ))


def _assert_read_only(cursor):
    cursor.execute("""
        SELECT IS_SRVROLEMEMBER(N'sysadmin'),
               IS_MEMBER(N'db_owner'),
               IS_MEMBER(N'db_datawriter'),
               IS_MEMBER(N'db_ddladmin')
    """)
    roles = cursor.fetchone()
    if not roles or any(value == 1 for value in roles):
        raise RfidError("error.sql_read_only_required", 403)

    for object_name in READ_OBJECTS:
        cursor.execute("""
            SELECT HAS_PERMS_BY_NAME(?, N'OBJECT', N'SELECT'),
                   HAS_PERMS_BY_NAME(?, N'OBJECT', N'INSERT'),
                   HAS_PERMS_BY_NAME(?, N'OBJECT', N'UPDATE'),
                   HAS_PERMS_BY_NAME(?, N'OBJECT', N'DELETE'),
                   HAS_PERMS_BY_NAME(?, N'OBJECT', N'ALTER'),
                   HAS_PERMS_BY_NAME(?, N'OBJECT', N'CONTROL')
        """, (object_name,) * 6)
        permissions = cursor.fetchone()
        if (not permissions or permissions[0] != 1
                or any(value == 1 for value in permissions[1:])):
            raise RfidError("error.sql_read_only_required", 403)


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


def test_connection(server, database, username, password, driver="ODBC Driver 18 for SQL Server",
                    trust_server_certificate=0):
    """Test unsaved SQL credentials and source permissions without saving them."""
    if not (frappe.has_permission("RFID SQL Account", "create")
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
        _assert_read_only(cursor)
        probe_booking_id = "__rfid_sql_connection_test__" + uuid.uuid4().hex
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


def load_booking(company, booking, sources, market_lookup, configured=None):
    """Fetch physical booking cartons and RFID rows in one parameterized query."""
    configured = configured or enabled_account(company)
    if not configured:
        raise RfidError("error.sql_account_missing")
    account, password = configured
    metrics = start_metrics.current()
    started = time.perf_counter() if metrics else None
    connection = _connect(account, password)
    if metrics:
        metrics.add("sql_connect_ms", start_metrics.elapsed(started))

    packs = {}
    details = {}
    started = time.perf_counter() if metrics else None
    try:
        cursor = connection.cursor()
        _assert_read_only(cursor)
        cursor.execute(BOOKING_QUERY, booking["innerBookingId"])
        for row in cursor.fetchall():
            value = dict(zip((column[0] for column in cursor.description), row))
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
