"""Archive SQL Server carton totals by market, product, color and size."""

from datetime import date, datetime, timedelta
from hashlib import sha256
from zoneinfo import ZoneInfo

import frappe

from finished_good_pack_rfid_scan import sql_source

DOCTYPE = "Finished Good Pack Archive"
BATCH = 100
SOURCE_OBJECTS = ("dbo.T_PACK", "dbo.T_PACK_DETAIL", "dbo.V_PackDetail",
                  "dbo.T_PACK_DELETE", "dbo.T_PACK_DETAIL_DELETE",
                  "dbo.T_ORDER_DETAIL", "dbo.T_SET_DETAIL")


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


def _save(company, record, groups, raw_total, deleted=False, delete_id=None, deleted_at=None):
    header = _header(record)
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
        if frappe.db.exists(DOCTYPE, key):
            frappe.db.set_value(DOCTYPE, key, values, update_modified=False)
        else:
            frappe.get_doc({"doctype": DOCTYPE, **values}).insert(ignore_permissions=True)
    for old in frappe.get_all(DOCTYPE, filters={"company": company,
                "inner_pack_num": header["inner_pack_num"]}, pluck="name"):
        if old not in keys:
            frappe.delete_doc(DOCTYPE, old, ignore_permissions=True)


def _batch(cursor, company, pack_ids, deletions):
    ids = sorted(set(pack_ids) | {str(row["InnerPackNum"]) for row in deletions})
    if not ids:
        return
    placeholders = ",".join("?" for _ in ids)
    live = {str(row["InnerPackNum"]): row for row in _rows(cursor, f"""
        SELECT InnerPackNum, DispPackNum, OrderNo, DONo, SetCode,
               SampleCode, QtyPerSet, CreateTime
        FROM dbo.T_PACK WHERE InnerPackNum IN ({placeholders}) AND IsDel = 0
    """, tuple(ids))}
    live_groups = _grouped(cursor, list(live))
    live_totals = _totals(cursor, list(live))
    for pack, record in live.items():
        _save(company, record, live_groups.get(pack, []), live_totals.get(pack, 0))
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
        total = deleted_totals.get(pack, 0)
        groups = deleted_groups.get(pack, [])
        existing = frappe.get_all(DOCTYPE, filters={"company": company,
                                    "inner_pack_num": pack}, pluck="name")
        if not total and existing:
            for name in existing:
                frappe.db.set_value(DOCTYPE, name,
                    {"is_deleted": 1, "deleted_at": record["OperateTime"],
                     "source_delete_id": str(record["ID"]), "synced_at": frappe.utils.now_datetime()},
                    update_modified=False)
        else:
            _save(company, record, groups, total, deleted=True,
                  delete_id=record["ID"], deleted_at=record["OperateTime"])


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
        deletions = _deleted(cursor, start, end)
        sorted_ids = sorted(ids)
        deleted_by_pack = {}
        for row in deletions:
            pack = str(row["InnerPackNum"])
            if pack not in deleted_by_pack or (row["OperateTime"], row["ID"]) > (
                deleted_by_pack[pack]["OperateTime"], deleted_by_pack[pack]["ID"]):
                deleted_by_pack[pack] = row
        for offset in range(0, len(sorted_ids), BATCH):
            _batch(cursor, company, sorted_ids[offset:offset + BATCH], [])
        deleted_rows = list(deleted_by_pack.values())
        for offset in range(0, len(deleted_rows), BATCH):
            _batch(cursor, company, [], deleted_rows[offset:offset + BATCH])
    finally:
        connection.close()


def _source_today():
    return datetime.now(ZoneInfo("Asia/Ho_Chi_Minh")).date()


def sync_day(day):
    """Replay one SQL Server calendar day; safe to run again after interruption."""
    day = _date(day)
    if day >= _source_today():
        raise ValueError("Only completed SQL Server days can be archived")
    for company in frappe.get_all("RFID SQL Account", filters={"enabled": 1}, pluck="company"):
        _company_day(company, day)


def daily():
    """Catch up from activation date and replay recent days for late source writes."""
    today = _source_today()
    if not frappe.db.exists("DocType", DOCTYPE):
        return
    for account in frappe.get_all("RFID SQL Account", filters={"enabled": 1},
                                  fields=["name", "company", "archive_synced_through"]):
        checkpoint = _date(account.archive_synced_through) if account.archive_synced_through else None
        first = min(checkpoint + timedelta(days=1), today - timedelta(days=3)) if checkpoint else today - timedelta(days=3)
        for offset in range((today - first).days):
            day = first + timedelta(days=offset)
            _company_day(account.company, day)
            if checkpoint is None or day > checkpoint:
                frappe.db.set_value("RFID SQL Account", account.name,
                    "archive_synced_through", day, update_modified=False)
                checkpoint = day
            frappe.db.commit()


def backfill(start, end):
    """Bench console: backfill('2026-12-01', '2026-12-15'), inclusive."""
    day, last = _date(start), _date(end)
    if day > last:
        raise ValueError("Start must not exceed end")
    while day <= last:
        sync_day(day)
        frappe.db.commit()
        day += timedelta(days=1)
