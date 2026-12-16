"""Archive SQL Server carton totals by market, product, color and size."""

from datetime import date, datetime, timedelta
from hashlib import sha256
from traceback import extract_tb
from zoneinfo import ZoneInfo

import frappe

from finished_good_pack_rfid_scan import sql_source

PROGRESS_DOCTYPE = "Finished Good Progress Daily"


def _rebuild_progress(company, day, refreshed_at):
    from finished_good_pack_rfid_scan.production_progress import refresh_rollup

    refresh_rollup(company, day, refreshed_at)


def _mark_progress_day(value):
    flags = getattr(frappe, "flags", None)
    if flags is None or not value:
        return
    day = _date(value)
    days = getattr(flags, "pack_progress_days", None)
    if not isinstance(days, set):
        days = set()
        flags.pack_progress_days = days
    days.add(day)

DOCTYPE = "Finished Good Pack Archive"
RUN_DOCTYPE = "Finished Good Pack Sync"
BATCH = 100
SOURCE_OBJECTS = ("dbo.T_PACK", "dbo.T_PACK_DETAIL", "dbo.V_PackDetail",
                  "dbo.T_PACK_DELETE", "dbo.T_PACK_DETAIL_DELETE",
                  "dbo.T_ORDER_DETAIL", "dbo.T_SET_DETAIL", "dbo.T_CONTAINER_PACK",
                  "dbo.T_CONTAINER", "dbo.T_BOOKING_CONTAINER", "dbo.T_BOOKING")


def _key(company, pack, sku, color, size):
    parts = (company, pack, sku, color, size)
    return sha256("\x1f".join(str(part or "") for part in parts).encode()).hexdigest()


def _date(value):
    if isinstance(value, datetime):
        value = value.date()
    if isinstance(value, str):
        value = date.fromisoformat(value)
    if not isinstance(value, date):
        raise ValueError("Expected ISO calendar date")
    return value


def _rows(cursor, query, params=()):
    cursor.execute(query, params)
    names = [column[0] for column in cursor.description]
    while batch := cursor.fetchmany(BATCH):
        for row in batch:
            yield dict(zip(names, row))


def _ids(cursor, table, field, start, end):
    # ponytail: daily date scans rely on source indexes; ask DBA for time indexes if scans grow slow.
    return {str(row["InnerPackNum"]) for row in _rows(cursor,
        f"SELECT DISTINCT InnerPackNum FROM {table} WHERE {field} >= ? AND {field} < ?",
        (start, end))}


def _container_change_ids(cursor, start, end):
    return {str(row["InnerPackNum"]) for row in _rows(cursor, """
        SELECT cp.InnerPackNum FROM dbo.T_CONTAINER c
        JOIN dbo.T_CONTAINER_PACK cp ON cp.InnerContainerId = c.InnerContainerId
            AND cp.IsDel = 0
        WHERE (c.ActEFD >= ? AND c.ActEFD < ?)
            OR (c.ModifyTime >= ? AND c.ModifyTime < ?)
    """, (start, end, start, end))}


def _deleted(cursor, start, end):
    return list(_rows(cursor, """
        SELECT ID, InnerPackNum, DispPackNum, OrderNo, DONo, SetCode,
               SampleCode, QtyPerSet, CreateTime, OperateTime
        FROM dbo.T_PACK_DELETE WHERE OperateTime >= ? AND OperateTime < ?
        ORDER BY OperateTime, ID
    """, (start, end)))


def _grouped(cursor, ids, deleted=False):
    if not ids:
        return {}
    placeholders = ",".join("?" for _ in ids)
    if deleted:
        # Detail history has no color/size. Join same lookup sources used by V_PackDetail.
        query = f"""
            SELECT d.InnerPackNum, d.SKUCode, od.ColorCode, sd.Color,
                   od.SizeCode, sd.Size, COUNT(DISTINCT d.RFID) AS Quantity
            FROM dbo.T_PACK_DETAIL_DELETE AS d
            JOIN dbo.T_ORDER_DETAIL AS od ON od.OrderNo = d.OrderNo
                 AND od.SKUCode = LEFT(d.SKUCode, 13)
            JOIN dbo.T_SET_DETAIL AS sd ON sd.OrderNo = od.OrderNo
                 AND sd.ColorCode = od.ColorCode AND sd.SizeCode = od.SizeCode
                 AND sd.PatternDimensionCode = od.PatternDimensionCode
            WHERE d.InnerPackNum IN ({placeholders})
            GROUP BY d.InnerPackNum, d.SKUCode, od.ColorCode, sd.Color, od.SizeCode, sd.Size
        """
    else:
        query = f"""
            SELECT InnerPackNum, SKUCode, ColorCode, Color, SizeCode, Size,
                   COUNT(DISTINCT RFID) AS Quantity
            FROM dbo.V_PackDetail WHERE InnerPackNum IN ({placeholders}) AND IsDel = 0
            GROUP BY InnerPackNum, SKUCode, ColorCode, Color, SizeCode, Size
        """
    groups = {}
    for row in _rows(cursor, query, tuple(ids)):
        groups.setdefault(str(row["InnerPackNum"]), []).append(row)
    return groups


def _totals(cursor, ids, deleted=False):
    if not ids:
        return {}
    table = "dbo.T_PACK_DETAIL_DELETE" if deleted else "dbo.T_PACK_DETAIL"
    placeholders = ",".join("?" for _ in ids)
    query = f"""SELECT InnerPackNum, COUNT_BIG(*) AS Quantity FROM {table}
                 WHERE InnerPackNum IN ({placeholders}) {'' if deleted else 'AND IsDel = 0'}
                 GROUP BY InnerPackNum"""
    return {str(row["InnerPackNum"]): int(row["Quantity"])
            for row in _rows(cursor, query, tuple(ids))}


def _header(record):
    sample = str(record["SampleCode"] or "").strip()
    if len(sample) < 3:
        raise ValueError("Missing or short SampleCode for carton " + str(record["InnerPackNum"]))
    quantity = record["QtyPerSet"]
    if quantity is None or quantity <= 0 or int(quantity) != quantity:
        raise ValueError("Invalid QtyPerSet for carton " + str(record["InnerPackNum"]))
    return {
        "inner_pack_num": str(record["InnerPackNum"]),
        "disp_pack_num": record["DispPackNum"],
        "order_no": record["OrderNo"], "do_no": record["DONo"],
        "set_code": record["SetCode"], "sample_code": sample,
        "market_code": sample[:2], "product_code": sample[2:],
        "carton_quantity": int(quantity), "packed_at": record["CreateTime"],
    }


def _safe_integrity_reason(error):
    text = str(error).lower()
    if "duplicate" in text:
        return "Duplicate key; check archive record or naming series"
    if "foreign key" in text:
        return "Foreign key; check Company and linked records"
    if "cannot be null" in text:
        return "Required column is empty"
    return "Database constraint failed"


def _save(company, record, groups, raw_total, deleted=False, delete_id=None, deleted_at=None,
          shipping=None):
    header = _header(record)
    shipping = shipping or _shipping(None, deleted=deleted)
    if not deleted and not raw_total and frappe.db.exists(DOCTYPE,
            {"company": company, "inner_pack_num": header["inner_pack_num"],
             "detail_available": 1}):
        raise ValueError("Previously archived detail missing for carton " + header["inner_pack_num"])
    if raw_total and sum(int(group["Quantity"]) for group in groups) != raw_total:
        raise ValueError("Color/size detail count differs for carton " + header["inner_pack_num"])
    if raw_total > header["carton_quantity"]:
        raise ValueError("Detail count exceeds carton quantity " + header["inner_pack_num"])
    # No details for historical carton: preserve total but do not invent color/size.
    groups = groups or [{"SKUCode": "", "ColorCode": "", "Color": "",
                          "SizeCode": "", "Size": "", "Quantity": header["carton_quantity"],
                          "unavailable": True}]
    if raw_total and raw_total < header["carton_quantity"]:
        groups.append({"SKUCode": "", "ColorCode": "", "Color": "",
                       "SizeCode": "", "Size": "",
                       "Quantity": header["carton_quantity"] - raw_total,
                       "unavailable": True})
    keys = set()
    now = frappe.utils.now_datetime()
    for group in groups:
        key = _key(company, header["inner_pack_num"], group["SKUCode"],
                   group["ColorCode"], group["SizeCode"])
        if key in keys:
            raise ValueError("Duplicate color/size group for carton " + header["inner_pack_num"])
        keys.add(key)
        values = dict(header, company=company, archive_key=key,
                      sku_code=group["SKUCode"] or "",
                      color_code=group["ColorCode"] or "",
                      color_name=group["Color"] or "",
                      size_code=group["SizeCode"] or "",
                      size_name=group["Size"] or "",
                      quantity=int(group["Quantity"]),
                      detail_available=int(not group.get("unavailable", False)),
                      is_deleted=int(deleted), deleted_at=deleted_at if deleted else None,
                      source_delete_id=str(delete_id) if deleted else None, synced_at=now)
        values.update(shipping)
        if frappe.db.exists(DOCTYPE, key):
            frappe.db.set_value(DOCTYPE, key, values, update_modified=False)
        else:
            frappe.get_doc({"doctype": DOCTYPE, **values}).insert(ignore_permissions=True)
    for old in frappe.get_all(DOCTYPE, filters={"company": company,
                "inner_pack_num": header["inner_pack_num"]}, pluck="name"):
        if old not in keys:
            frappe.delete_doc(DOCTYPE, old, ignore_permissions=True)
    _mark_progress_day(header.get("packed_at"))
    return len(groups), header["carton_quantity"]

def _shipping(row, deleted=False):
    raw_status = row["ContainerShipStatus"] if row else None
    status = int(raw_status) if raw_status is not None else 0
    if not row:
        label = "Unknown" if deleted else "Not Loaded"
    elif (row["Links"] != 1 or row["Bookings"] > 1 or row["ContainerIsDel"] != 0
          or not row["ActShipTime"] or raw_status not in (3, 4)):
        label = "Unknown"
    elif raw_status == 4:
        label = "Shipped" if row["ActEFD"] else "Unknown"
    else:
        label = "Truck Loading"
    raw_booking = row["BookingShipStatus"] if row and row["Bookings"] == 1 else None
    booking_code = int(raw_booking) if raw_booking is not None else 0
    booking_label = {2: "Pre Loading Finished", 3: "Truck Loading",
                     4: "Shipped"}.get(raw_booking, "Unknown")
    return {"load_status": label,
            "container_status_code": status,
            "booking_status_code": booking_code,
            "booking_status": booking_label,
            "container_id": row["InnerContainerId"] if row else None,
            "container_number": row["DispContainerId"] if row else None,
            "booking_id": row["InnerBookingId"] if row and row["Bookings"] == 1 else None,
            "loaded_at": row["ActShipTime"] if row else None,
            "departed_on": row["ActEFD"] if row else None,
            "shipping_checked_at": frappe.utils.now_datetime()}


def _shipping_rows(cursor, ids):
    if not ids:
        return {}
    placeholders = ",".join("?" for _ in ids)
    query = f"""
        SELECT cp.InnerPackNum, MAX(cp.InnerContainerId) AS InnerContainerId,
               MAX(cp.ActShipTime) AS ActShipTime,
               COUNT(DISTINCT cp.InnerContainerId) AS Links,
               MAX(c.DispContainerId) AS DispContainerId,
               MAX(c.ContainerShipStatus) AS ContainerShipStatus,
               MAX(c.IsDel) AS ContainerIsDel,
               MAX(c.ActEFD) AS ActEFD,
               COUNT(DISTINCT bc.InnerBookingId) AS Bookings,
               MAX(bc.InnerBookingId) AS InnerBookingId,
               MAX(b.BookingShipStatus) AS BookingShipStatus
        FROM dbo.T_CONTAINER_PACK cp
        LEFT JOIN dbo.T_CONTAINER c ON c.InnerContainerId = cp.InnerContainerId
        LEFT JOIN dbo.T_BOOKING_CONTAINER bc ON bc.InnerContainerId = cp.InnerContainerId
            AND bc.IsDel = 0 AND bc.IsVirtual = 0
        LEFT JOIN dbo.T_BOOKING b ON b.InnerBookingId = bc.InnerBookingId AND b.IsDel = 0
        WHERE cp.InnerPackNum IN ({placeholders}) AND cp.IsDel = 0
        GROUP BY cp.InnerPackNum
    """
    return {str(row["InnerPackNum"]): row for row in _rows(cursor, query, tuple(ids))}


def _refresh_shipping(cursor, company, ids):
    shipping = _shipping_rows(cursor, ids)
    for pack in ids:
        for row in frappe.get_all(DOCTYPE, filters={"company": company,
                   "inner_pack_num": pack}, fields=["name", "is_deleted", "packed_at"]):
            values = _shipping(shipping.get(pack), deleted=bool(row.is_deleted))
            frappe.db.set_value(DOCTYPE, row.name, values, update_modified=False)
            _mark_progress_day(getattr(row, "packed_at", None))


def _batch(cursor, company, pack_ids, deletions):
    totals = {"source_cartons": 0, "archive_rows": 0, "archive_quantity": 0}
    ids = sorted(set(pack_ids) | {str(row["InnerPackNum"]) for row in deletions})
    if not ids:
        return totals
    placeholders = ",".join("?" for _ in ids)
    live = {str(row["InnerPackNum"]): row for row in _rows(cursor, f"""
        SELECT InnerPackNum, DispPackNum, OrderNo, DONo, SetCode,
               SampleCode, QtyPerSet, CreateTime
        FROM dbo.T_PACK WHERE InnerPackNum IN ({placeholders}) AND IsDel = 0
    """, tuple(ids))}
    live_groups = _grouped(cursor, list(live))
    live_totals = _totals(cursor, list(live))
    shipping = _shipping_rows(cursor, ids)
    for pack, record in live.items():
        rows, quantity = _save(company, record, live_groups.get(pack, []),
                               live_totals.get(pack, 0), shipping=_shipping(shipping.get(pack)))
        totals["source_cartons"] += 1
        totals["archive_rows"] += rows
        totals["archive_quantity"] += quantity
    latest = {}
    for row in deletions:
        pack = str(row["InnerPackNum"])
        if pack not in live and (pack not in latest or
            (row["OperateTime"], row["ID"]) >
            (latest[pack]["OperateTime"], latest[pack]["ID"])):
            latest[pack] = row
    deleted_groups = _grouped(cursor, list(latest), deleted=True)
    deleted_totals = _totals(cursor, list(latest), deleted=True)
    for pack, record in latest.items():
        prior = frappe.db.get_value(DOCTYPE,
            {"company": company, "inner_pack_num": pack, "is_deleted": 1}, "deleted_at")
        if prior and frappe.utils.get_datetime(prior) > record["OperateTime"]:
            continue
        totals["source_cartons"] += 1
        total = deleted_totals.get(pack, 0)
        groups = deleted_groups.get(pack, [])
        existing = frappe.get_all(DOCTYPE, filters={"company": company,
                                    "inner_pack_num": pack}, fields=["name", "packed_at"])
        if not total and existing:
            for row in existing:
                name = row.name if hasattr(row, "name") else row
                frappe.db.set_value(DOCTYPE, name,
                    {**_shipping(shipping.get(pack), deleted=True), "is_deleted": 1,
                     "deleted_at": record["OperateTime"],
                     "source_delete_id": str(record["ID"]),
                     "synced_at": frappe.utils.now_datetime()},
                    update_modified=False)
                _mark_progress_day(getattr(row, "packed_at", None))
            totals["archive_rows"] += len(existing)
            totals["archive_quantity"] += sum(
                frappe.db.get_value(DOCTYPE, row.name if hasattr(row, "name") else row, "quantity") or 0
                for row in existing)
        else:
            rows, quantity = _save(company, record, groups, total, deleted=True,
                                   delete_id=record["ID"], deleted_at=record["OperateTime"],
                                   shipping=_shipping(shipping.get(pack), deleted=True))
            totals["archive_rows"] += rows
            totals["archive_quantity"] += quantity
    return totals

def _company_day(company, start):
    account = sql_source.enabled_account(company)
    if not account:
        raise ValueError("Missing enabled SQL account for company " + company)
    connection = sql_source._connect(*account)
    try:
        connection.timeout = 120
        cursor = connection.cursor()
        placeholders = ",".join("(?)" for _ in SOURCE_OBJECTS)
        permissions = list(_rows(cursor, f"""
            SELECT object_name, HAS_PERMS_BY_NAME(object_name, 'OBJECT', 'SELECT') AS allowed
            FROM (VALUES {placeholders}) AS source(object_name)
        """, SOURCE_OBJECTS))
        if len(permissions) != len(SOURCE_OBJECTS) or any(row["allowed"] != 1 for row in permissions):
            raise PermissionError("SQL archive source requires SELECT permission")
        end = start + timedelta(days=1)
        ids = _ids(cursor, "dbo.T_PACK", "CreateTime", start, end)
        ids |= _ids(cursor, "dbo.T_PACK_DETAIL", "CreateTime", start, end)
        shipping_ids = _ids(cursor, "dbo.T_CONTAINER_PACK", "ActShipTime", start, end)
        shipping_ids |= _container_change_ids(cursor, start, end)
        deletions = _deleted(cursor, start, end)
        stats = {"source_cartons": 0, "source_deletions": len(deletions),
                 "archive_rows": 0, "archive_quantity": 0}
        sorted_ids = sorted(ids)
        deleted_by_pack = {}
        for row in deletions:
            pack = str(row["InnerPackNum"])
            if pack not in deleted_by_pack or (row["OperateTime"], row["ID"]) > (
                deleted_by_pack[pack]["OperateTime"], deleted_by_pack[pack]["ID"]):
                deleted_by_pack[pack] = row
        for offset in range(0, len(sorted_ids), BATCH):
            batch = _batch(cursor, company, sorted_ids[offset:offset + BATCH], [])
            for key, value in batch.items():
                stats[key] += value
        deleted_rows = list(deleted_by_pack.values())
        for offset in range(0, len(deleted_rows), BATCH):
            batch = _batch(cursor, company, [], deleted_rows[offset:offset + BATCH])
            for key, value in batch.items():
                stats[key] += value
        remaining = sorted(shipping_ids - ids - set(deleted_by_pack))
        for offset in range(0, len(remaining), BATCH):
            _refresh_shipping(cursor, company, remaining[offset:offset + BATCH])
        return stats
    finally:
        connection.close()


def _source_today():
    return datetime.now(ZoneInfo("Asia/Ho_Chi_Minh")).date()


def _range(start, end, *, include_today=False):
    try:
        start, end = _date(start), _date(end)
    except (TypeError, ValueError) as error:
        raise ValueError("Enter valid dates in YYYY-MM-DD format") from error
    last = _source_today() if include_today else _source_today() - timedelta(days=1)
    if start > end or end > last or (end - start).days >= 31:
        raise ValueError("Choose up to 31 SQL Server days in chronological order within allowed dates")
    return start, end


def _active_run(company):
    active = frappe.get_all(RUN_DOCTYPE, filters={"company": company,
        "status": ["in", ["Queued", "Running"]]},
        fields=["name"], limit_page_length=1)
    return active[0].name if active else None


def _queue(account, start, end, mode, requested_by=None):
    active = _active_run(account.company)
    if active:
        raise ValueError("Pack sync already queued or running: " + active)
    record = frappe.get_doc({"doctype": RUN_DOCTYPE, "company": account.company,
        "mode": mode, "from_date": start, "to_date": end, "status": "Queued",
        "requested_by": requested_by})
    record.insert(ignore_permissions=True)
    frappe.enqueue("finished_good_pack_rfid_scan.pack_archive.run_sync", queue="long",
                   timeout=21600, enqueue_after_commit=True, run_id=record.name)
    return record.name


@frappe.whitelist(methods=["POST"])
def start_backfill(account: str, from_date: str, to_date: str):
    """Schedule a bounded manual date range from an authorized SQL Account form."""
    config = frappe.get_doc("RFID SQL Account", account)
    config.check_permission("write")
    if not config.enabled:
        raise ValueError("Enable the RFID SQL Account first")
    try:
        start, end = _range(from_date, to_date, include_today=True)
    except ValueError as error:
        frappe.throw(str(error), frappe.ValidationError)
    return {"run_id": _queue(config, start, end, "Manual", frappe.session.user)}


def run_sync(run_id):
    """Persist per-day progress; roll back failed day while retaining earlier days."""
    run = frappe.get_doc(RUN_DOCTYPE, run_id)
    if run.status != "Queued":
        return
    site = str(getattr(frappe.local, "site", "") or "default")
    lock = "fg-pack-" + sha256((site + "\x1f" + run.company).encode()).hexdigest()[:32]
    if not frappe.db.sql("SELECT GET_LOCK(%s, 0)", (lock,))[0][0]:
        run.status, run.error_message = "Failed", "Another pack sync is running for this company"
        run.finished_at = frappe.utils.now_datetime()
        run.save(ignore_permissions=True)
        frappe.db.commit()  # nosemgrep: frappe-manual-commit -- persist lock failure before worker exits.
        return
    day = None
    try:
        run.status, run.started_at = "Running", frappe.utils.now_datetime()
        run.save(ignore_permissions=True)
        frappe.db.commit()  # nosemgrep: frappe-manual-commit -- expose Running while worker reads source.
        start, end = _range(run.from_date, run.to_date, include_today=run.mode == "Manual")
        for offset in range((end - start).days + 1):
            day = start + timedelta(days=offset)
            stats = _company_day(run.company, day)
            updates = {key: int(run.get(key) or 0) + value for key, value in stats.items()}
            updates.update(last_completed_date=day, days_completed=int(run.days_completed or 0) + 1)
            flags = getattr(frappe, "flags", None)
            changed_days = sorted(getattr(flags, "pack_progress_days", ()) or ())
            now = frappe.utils.now_datetime()
            for changed_day in changed_days:
                _rebuild_progress(run.company, changed_day, now)
            if run.mode == "Automatic":
                checkpoint = frappe.db.get_value("RFID SQL Account", {"company": run.company},
                                                 "archive_synced_through")
                if not checkpoint or day > _date(checkpoint):
                    frappe.db.set_value("RFID SQL Account", run.company,
                        "archive_synced_through", day, update_modified=False)
            frappe.db.set_value(RUN_DOCTYPE, run.name, updates, update_modified=False)
            run.update(updates)
            frappe.db.commit()  # nosemgrep: frappe-manual-commit -- commit day, rollup and checkpoint together.
            if flags is not None:
                flags.pack_progress_days = set()
        run.status, run.finished_at = "Completed", frappe.utils.now_datetime()
        run.save(ignore_permissions=True)
        frappe.db.commit()  # nosemgrep: frappe-manual-commit -- expose completion before releasing lock.
    except Exception as error:
        frappe.db.rollback()
        run = frappe.get_doc(RUN_DOCTYPE, run_id)
        run.status, run.finished_at = "Failed", frappe.utils.now_datetime()
        failed_day = str(day) if day else "before first day"
        reason = _safe_integrity_reason(error) if type(error).__name__ == "IntegrityError" else "contact administrator"
        frame = next((frame for frame in reversed(extract_tb(error.__traceback__))
                      if frame.filename.endswith("pack_archive.py")), None)
        location = f" at {frame.name}:{frame.lineno}" if frame else ""
        run.error_message = f"Sync failed on {failed_day} ({type(error).__name__}){location}: {reason}"
        run.save(ignore_permissions=True)
        frappe.db.commit()  # nosemgrep: frappe-manual-commit -- retain failure after day rollback.
    finally:
        frappe.db.sql("SELECT RELEASE_LOCK(%s)", (lock,))


def daily():
    """Queue catch-up and three-day replay for each configured company."""
    today = _source_today()
    if not frappe.db.exists("DocType", RUN_DOCTYPE):
        return
    for account in frappe.get_all("RFID SQL Account", filters={"enabled": 1},
                                  fields=["name", "company", "archive_synced_through"]):
        checkpoint = _date(account.archive_synced_through) if account.archive_synced_through else None
        first = min(checkpoint + timedelta(days=1), today - timedelta(days=3)) if checkpoint else today - timedelta(days=3)
        if _active_run(account.company):
            continue
        _queue(account, first, min(first + timedelta(days=30), today - timedelta(days=1)),
               "Automatic")


def backfill(start, end):
    """Bench console compatibility: replay a bounded range for all enabled companies."""
    start, end = _range(start, end, include_today=True)
    for company in frappe.get_all("RFID SQL Account", filters={"enabled": 1}, pluck="company"):
        for offset in range((end - start).days + 1):
            _company_day(company, start + timedelta(days=offset))
            frappe.db.commit()  # nosemgrep: frappe-manual-commit -- preserve each completed CLI day.
