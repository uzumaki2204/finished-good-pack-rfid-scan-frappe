"""Production and shipment progress from Frappe-owned snapshots."""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import frappe

from finished_good_pack_rfid_scan.reporting import ROLES

ARCHIVE = "Finished Good Pack Archive"
SESSION = "RFID Scan Session"
SCAN = "RFID Scan Detail"
PAGE_SIZE = 100
ROLLUP = "Finished Good Progress Daily"
PRELOAD = "Pre-loading"
VN = ZoneInfo("Asia/Ho_Chi_Minh")


def _authorize():
    if frappe.session.user == "Guest" or not ROLES.intersection(frappe.get_roles()):
        frappe.throw("Không có quyền xem tiến độ thành phẩm.", frappe.PermissionError)


def _dates(from_date, to_date):
    today = datetime.now(VN).date()
    try:
        start = date.fromisoformat(from_date) if from_date else today.replace(day=1)
        end = date.fromisoformat(to_date) if to_date else today
    except (TypeError, ValueError):
        frappe.throw("Ngày không hợp lệ.", frappe.ValidationError)
    if end < start or (end - start).days > 365:
        frappe.throw("Chọn khoảng ngày hợp lệ, tối đa 366 ngày.", frappe.ValidationError)
    return start, end


def _aggregate(where, params, filters):
    args = {**params, "limit": PAGE_SIZE, "offset": (filters["page"] - 1) * PAGE_SIZE}
    rows = frappe.db.sql(f"""
        SELECT r.company, r.product_code, r.market_code,
               SUM(r.packed_qty) AS packed_qty,
               SUM(r.warehouse_qty) AS warehouse_qty,
               SUM(r.preload_qty) AS preload_qty,
               SUM(r.rfid_qty) AS rfid_qty,
               SUM(r.shipped_qty) AS shipped_qty,
               SUM(r.incomplete_rfid_qty) AS incomplete_rfid_qty,
               SUM(r.unmapped_scan_qty) AS unmapped_scan_qty,
               MAX(r.scan_coverage_through) AS scan_coverage_through,
            SUM(r.packed_qty) - SUM(r.preload_qty) AS packed_to_preload_gap,
            SUM(r.preload_qty) - SUM(r.rfid_qty) AS preload_to_rfid_gap,
            SUM(r.rfid_qty) - SUM(r.shipped_qty) AS rfid_to_shipped_gap,
            SUM(r.packed_qty) - SUM(r.shipped_qty) AS total_unshipped_gap
        FROM `tab{ROLLUP}` r WHERE {where}
        GROUP BY r.company, r.product_code, r.market_code
        ORDER BY r.product_code, r.market_code, r.company
        LIMIT %(limit)s OFFSET %(offset)s
    """, args, as_dict=True)
    count = frappe.db.sql(f"""
        SELECT COUNT(*) FROM (
            SELECT r.company, r.product_code, r.market_code
            FROM `tab{ROLLUP}` r
            WHERE {where}
            GROUP BY r.company, r.product_code, r.market_code
        ) x
    """, params)[0][0]
    return rows, count


@frappe.whitelist(methods=["GET"])
def progress(from_date: str | None = None, to_date: str | None = None,
             company: str | None = None, product_code: str | None = None,
             market_code: str | None = None, page: str | int = 1):
    """Return indexed daily rollups with stage quantities and reconciliation gaps."""
    _authorize()
    start, end, start_utc, end_utc = _dates(from_date, to_date)
    try:
        page = int(page)
    except (TypeError, ValueError):
        frappe.throw("Số trang không hợp lệ.", frappe.ValidationError)
    if page < 1:
        frappe.throw("Số trang không hợp lệ.", frappe.ValidationError)

    filters = {"page": page}
    conditions = ["r.report_date >= %(start)s", "r.report_date <= %(end)s"]
    params = {"start": start, "end": end}
    if company:
        if not isinstance(company, str) or not frappe.has_permission("Company", "read", company):
            frappe.throw("Không có quyền xem công ty đã chọn.", frappe.PermissionError)
        conditions.append("r.company = %(company)s")
        params["company"] = company
    if product_code:
        if not isinstance(product_code, str) or len(product_code) > 98:
            frappe.throw("Mã hàng không hợp lệ.", frappe.ValidationError)
        conditions.append("r.product_code = %(product_code)s")
        params["product_code"] = product_code
    if market_code:
        if not isinstance(market_code, str) or len(market_code) > 2:
            frappe.throw("Mã thị trường không hợp lệ.", frappe.ValidationError)
        conditions.append("r.market_code = %(market_code)s")
        params["market_code"] = market_code
    where = " AND ".join(conditions)
    rows, total = _aggregate(where, params, filters)
    return {"items": [{
        "company": row.company,
        "productCode": row.product_code,
        "marketCode": row.market_code,
        "packedQty": int(row.packed_qty or 0),
        "preloadingQty": int(row.preload_qty or 0),
        "rfidQty": int(row.rfid_qty or 0),
        "shippedQty": int(row.shipped_qty or 0),
        "warehouseQty": int(row.warehouse_qty or 0),
        "packedToPreloadingGap": int(row.packed_to_preload_gap or 0),
        "preloadingToRfidGap": int(row.preload_to_rfid_gap or 0),
        "rfidToShippedGap": int(row.rfid_to_shipped_gap or 0),
        "totalUnshippedGap": int(row.total_unshipped_gap or 0),
        "incompleteRfidQty": int(row.incomplete_rfid_qty or 0),
        "unmappedScanQty": int(row.unmapped_scan_qty or 0),
        "scanCoverageThrough": str(row.scan_coverage_through) if row.scan_coverage_through else None,
    } for row in rows], "total": total, "page": page, "pageSize": PAGE_SIZE,
        "fromDate": str(start), "toDate": str(end), "cohort": "packed_at"}


def _scan_groups(company):
    rows = frappe.db.sql(f"""
        SELECT d.product_code, d.market_code, d.color_code, d.size_code,
               COUNT(DISTINCT d.normalized_rfid) AS quantity,
               MAX(s.session_completed_at) AS coverage
        FROM `tab{SCAN}` d
        JOIN `tab{SESSION}` s ON s.name=d.session AND s.status='Completed'
        WHERE d.company=%s AND d.sample_code IS NOT NULL AND d.sample_code != ''
            AND d.normalized_rfid IS NOT NULL AND d.normalized_rfid != ''
        GROUP BY d.product_code, d.market_code, d.color_code, d.size_code
    """, (company,), as_dict=True)
    return {(row.product_code or "", row.market_code or "", row.color_code or "", row.size_code or ""):
            {"quantity": int(row.quantity or 0), "coverage": row.coverage} for row in rows}


def _archive_groups(company, day):
    rows = frappe.db.sql(f"""
        SELECT product_code, market_code, color_code, size_code,
               SUM(carton_quantity) AS packed_qty,
               SUM(CASE WHEN preloaded_at IS NOT NULL THEN carton_quantity ELSE 0 END) AS preload_qty,
               SUM(CASE WHEN load_status='Shipped' THEN carton_quantity ELSE 0 END) AS shipped_qty,
               MAX(shipping_checked_at) AS refreshed_at
        FROM `tab{ARCHIVE}`
        WHERE company=%s AND DATE(packed_at)=%s AND is_deleted=0
        GROUP BY product_code, market_code, color_code, size_code
    """, (company, day), as_dict=True)
    return {(row.product_code or "", row.market_code or "", row.color_code or "", row.size_code or ""):
            {"packed_qty": int(row.packed_qty or 0), "preload_qty": int(row.preload_qty or 0),
             "shipped_qty": int(row.shipped_qty or 0), "refreshed_at": row.refreshed_at}
            for row in rows}


def refresh_rollup(company, day, refreshed_at=None):
    """Rebuild only changed day/company rollup from saved archive and completed scans."""
    if not frappe.db.table_exists(ROLLUP) or not frappe.db.table_exists(ARCHIVE):
        return
    refreshed_at = refreshed_at or frappe.utils.now_datetime()
    start_dt = datetime.combine(day, datetime.min.time())
    end_dt = start_dt + timedelta(days=1)
    coverage = frappe.db.get_value(SESSION, {"company": company, "status": "Completed",
        "session_completed_at": ["<", end_dt]}, "MAX(session_completed_at)")
    args = {"company": company, "day": day, "end": end_dt, "coverage": coverage,
            "refreshed_at": refreshed_at}
    archive_rows = frappe.db.sql(f"""
        SELECT product_code, market_code, SUM(carton_quantity) packed_qty,
               SUM(CASE WHEN load_status='Pre-loading' THEN carton_quantity ELSE 0 END) preload_qty,
               SUM(CASE WHEN load_status='Shipped' THEN carton_quantity ELSE 0 END) shipped_qty
        FROM `tab{ARCHIVE}`
        WHERE company=%(company)s AND packed_at >= %(day)s AND packed_at < %(end)s
            AND is_deleted=0
        GROUP BY product_code, market_code
    """, args, as_dict=True)
    scans = frappe.db.sql("""
        SELECT SUBSTRING(d.sample_code, 3) product_code,
               LEFT(d.sample_code, 2) market_code, COUNT(DISTINCT d.normalized_rfid) rfid_qty
        FROM `tabRFID Scan Detail` d
        JOIN `tabRFID Scan Session` s ON s.name=d.session
        WHERE s.company=%(company)s AND s.status='Completed'
            AND s.session_completed_at >= %(day)s AND s.session_completed_at < %(end)s
            AND d.sample_code IS NOT NULL AND d.sample_code != ''
        GROUP BY product_code, market_code
    """, args, as_dict=True)
    scan_map = {(row.product_code, row.market_code): int(row.rfid_qty or 0) for row in scans}
    rows = {}
    for row in archive_rows:
        key = (row.product_code, row.market_code)
        rows[key] = {"packed_qty": int(row.packed_qty or 0),
                     "preload_qty": int(row.preload_qty or 0),
                     "shipped_qty": int(row.shipped_qty or 0), "rfid_qty": 0}
    for key, quantity in scan_map.items():
        if key in rows:
            rows[key]["rfid_qty"] = quantity
    for name in frappe.get_all(ROLLUP, filters={"company": company, "report_date": day}, pluck="name"):
        frappe.delete_doc(ROLLUP, name, ignore_permissions=True)
    for (product, market), counts in rows.items():
        if not product:
            continue
        key = frappe.generate_hash(f"{company}|{day}|{product}|{market}", length=64)
        frappe.get_doc({"doctype": ROLLUP, "progress_key": key, "report_date": day,
            "company": company, "product_code": product, "market_code": market or "",
            "packed_qty": counts["packed_qty"], "preload_qty": counts["preload_qty"],
            "rfid_qty": counts["rfid_qty"], "shipped_qty": counts["shipped_qty"],
            "incomplete_rfid_qty": max(0, counts["preload_qty"] - counts["rfid_qty"]),
            "unmapped_scan_qty": max(0, counts["rfid_qty"] - counts["packed_qty"]),
            "scan_coverage_through": coverage, "refreshed_at": refreshed_at
        }).insert(ignore_permissions=True)


def _coverage(company):
    filters = {"status": "Completed"}
    if company:
        filters["company"] = company
    latest = frappe.db.get_value(SESSION, filters, "MAX(session_completed_at)")
    return str(latest) if latest else None
