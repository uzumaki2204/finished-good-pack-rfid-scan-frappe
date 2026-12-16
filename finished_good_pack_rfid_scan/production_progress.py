"""Production and shipment progress from Frappe-owned snapshots."""

from datetime import date, datetime, timedelta
from hashlib import sha256
from zoneinfo import ZoneInfo

import frappe

from finished_good_pack_rfid_scan.reporting import ROLES

try:
    from frappe import _
except ImportError:  # Allow standalone unit tests outside bench without full frappe package.
    def _(text):
        return text

ARCHIVE = "Finished Good Pack Archive"
SESSION = "RFID Scan Session"
SCAN = "RFID Scan Detail"
PAGE_SIZE = 100
ROLLUP = "Finished Good Progress Daily"
VN = ZoneInfo("Asia/Ho_Chi_Minh")


def _authorize():
    if frappe.session.user == "Guest" or not ROLES.intersection(frappe.get_roles()):
        frappe.throw(_("Không có quyền xem tiến độ thành phẩm."), frappe.PermissionError)


def _dates(from_date, to_date):
    today = datetime.now(VN).date()
    try:
        start = date.fromisoformat(from_date) if from_date else today.replace(day=1)
        end = date.fromisoformat(to_date) if to_date else today
    except (TypeError, ValueError):
        frappe.throw(_("Ngày không hợp lệ."), frappe.ValidationError)
    if end < start or (end - start).days > 365:
        frappe.throw(_("Chọn khoảng ngày hợp lệ, tối đa 366 ngày."), frappe.ValidationError)
    return start, end


def _aggregate(params, page):
    args = {**params, "limit": PAGE_SIZE, "offset": (page - 1) * PAGE_SIZE}
    rows = frappe.db.sql("""
        SELECT r.company, r.product_code, r.market_code,
               SUM(r.packed_qty) AS packed_qty,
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
        FROM `tabFinished Good Progress Daily` r
        WHERE r.report_date >= %(start)s
          AND r.report_date <= %(end)s
          AND (%(company)s IS NULL OR r.company = %(company)s)
          AND (%(product_code)s IS NULL OR r.product_code = %(product_code)s)
          AND (%(market_code)s IS NULL OR r.market_code = %(market_code)s)
        GROUP BY r.company, r.product_code, r.market_code
        ORDER BY r.product_code, r.market_code, r.company
        LIMIT %(limit)s OFFSET %(offset)s
    """, args, as_dict=True)
    count = frappe.db.sql("""
        SELECT COUNT(*) FROM (
            SELECT r.company, r.product_code, r.market_code
            FROM `tabFinished Good Progress Daily` r
            WHERE r.report_date >= %(start)s
              AND r.report_date <= %(end)s
              AND (%(company)s IS NULL OR r.company = %(company)s)
              AND (%(product_code)s IS NULL OR r.product_code = %(product_code)s)
              AND (%(market_code)s IS NULL OR r.market_code = %(market_code)s)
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
    start, end = _dates(from_date, to_date)
    try:
        page = int(page)
    except (TypeError, ValueError):
        frappe.throw(_("Số trang không hợp lệ."), frappe.ValidationError)
    if page < 1:
        frappe.throw(_("Số trang không hợp lệ."), frappe.ValidationError)

    resolved_company = None
    if company:
        if not isinstance(company, str) or not frappe.has_permission("Company", "read", company):
            frappe.throw(_("Không có quyền xem công ty đã chọn."), frappe.PermissionError)
        resolved_company = company

    resolved_product = None
    if product_code:
        if not isinstance(product_code, str) or len(product_code.strip()) > 98:
            frappe.throw(_("Mã hàng không hợp lệ."), frappe.ValidationError)
        resolved_product = product_code.strip() or None

    resolved_market = None
    if market_code:
        if not isinstance(market_code, str) or len(market_code.strip()) > 2:
            frappe.throw(_("Mã thị trường không hợp lệ."), frappe.ValidationError)
        resolved_market = market_code.strip() or None

    params = {
        "start": start, "end": end,
        "company": resolved_company,
        "product_code": resolved_product,
        "market_code": resolved_market,
    }
    rows, total = _aggregate(params, page)
    return {"items": [{
        "company": row.company,
        "productCode": row.product_code,
        "marketCode": row.market_code,
        "packedQty": int(row.packed_qty or 0),
        "preloadingQty": int(row.preload_qty or 0),
        "rfidQty": int(row.rfid_qty or 0),
        "shippedQty": int(row.shipped_qty or 0),
        "warehouseQty": max(0, int(row.packed_to_preload_gap or 0)),
        "packedToPreloadingGap": int(row.packed_to_preload_gap or 0),
        "preloadingToRfidGap": int(row.preload_to_rfid_gap or 0),
        "rfidToShippedGap": int(row.rfid_to_shipped_gap or 0),
        "totalUnshippedGap": int(row.total_unshipped_gap or 0),
        "incompleteRfidQty": int(row.incomplete_rfid_qty or 0),
        "unmappedScanQty": int(row.unmapped_scan_qty or 0),
        "scanCoverageThrough": str(row.scan_coverage_through) if row.scan_coverage_through else None,
    } for row in rows], "total": total, "page": page, "pageSize": PAGE_SIZE,
        "fromDate": str(start), "toDate": str(end), "cohort": "packed_at"}


def refresh_rollup(company, day, refreshed_at=None):
    """Rebuild one day/company rollup from saved archive and completed RFID scans."""
    if not company or not day or not frappe.db.table_exists(ROLLUP) or not frappe.db.table_exists(ARCHIVE):
        return
    if isinstance(day, datetime):
        day = day.date()
    elif isinstance(day, str):
        day = date.fromisoformat(day)
    refreshed_at = refreshed_at or frappe.utils.now_datetime()
    start_dt = datetime.combine(day, datetime.min.time())
    end_dt = start_dt + timedelta(days=1)
    coverage = frappe.db.get_value(
        SESSION,
        {"company": company, "status": "Completed"},
        "session_completed_at",
        order_by="session_completed_at desc",
    )
    args = {"company": company, "day": start_dt, "end": end_dt}
    # Sum quantity (piece count per color/size row) rather than carton_quantity, which repeats on every row.
    archive_rows = frappe.db.sql("""
        SELECT product_code, market_code,
               SUM(quantity) AS packed_qty,
               SUM(CASE WHEN load_status IN ('Pre-loading', 'Truck Loading', 'Shipped')
                             OR preloaded_at IS NOT NULL OR loaded_at IS NOT NULL
                        THEN quantity ELSE 0 END) AS preload_qty,
               SUM(CASE WHEN load_status = 'Shipped' THEN quantity ELSE 0 END) AS shipped_qty
        FROM `tabFinished Good Pack Archive`
        WHERE company = %(company)s AND is_deleted = 0
            AND packed_at >= %(day)s AND packed_at < %(end)s
        GROUP BY product_code, market_code
    """, args, as_dict=True)
    scans = frappe.db.sql("""
        SELECT c.product_code, c.market_code, COUNT(DISTINCT d.normalized_rfid) AS rfid_qty
        FROM (
            SELECT DISTINCT order_no, do_no, disp_pack_num, product_code, market_code
            FROM `tabFinished Good Pack Archive`
            WHERE company = %(company)s AND is_deleted = 0
                AND packed_at >= %(day)s AND packed_at < %(end)s
                AND COALESCE(order_no, '') != ''
                AND COALESCE(do_no, '') != ''
                AND COALESCE(disp_pack_num, '') != ''
        ) c
        JOIN `tabRFID Scan Detail` d
          ON d.company = %(company)s AND d.order_no = c.order_no
         AND d.do_no = c.do_no AND d.disp_pack_num = c.disp_pack_num
        JOIN `tabRFID Scan Session` s ON s.name = d.session AND s.status = 'Completed'
        WHERE COALESCE(d.normalized_rfid, '') != ''
        GROUP BY c.product_code, c.market_code
    """, args, as_dict=True)
    scan_map = {(row.product_code, row.market_code): int(row.rfid_qty or 0) for row in scans}
    rows = {}
    for row in archive_rows:
        key = (row.product_code, row.market_code)
        rows[key] = {"packed_qty": int(row.packed_qty or 0),
                     "preload_qty": int(row.preload_qty or 0),
                     "shipped_qty": int(row.shipped_qty or 0),
                     "rfid_qty": scan_map.get(key, 0)}
    frappe.db.delete(ROLLUP, {"company": company, "report_date": day})
    for (product, market), counts in rows.items():
        if not product:
            continue
        key = sha256(f"{company}\x1f{day}\x1f{product}\x1f{market}".encode()).hexdigest()
        frappe.get_doc({
            "doctype": ROLLUP, "progress_key": key, "report_date": day,
            "company": company, "product_code": product, "market_code": market or "",
            "packed_qty": counts["packed_qty"], "preload_qty": counts["preload_qty"],
            "rfid_qty": counts["rfid_qty"], "shipped_qty": counts["shipped_qty"],
            "incomplete_rfid_qty": max(0, counts["preload_qty"] - counts["rfid_qty"]),
            "unmapped_scan_qty": max(0, counts["rfid_qty"] - counts["packed_qty"]),
            "scan_coverage_through": coverage, "refreshed_at": refreshed_at,
        }).insert(ignore_permissions=True)


def refresh_session_rollups(company: str, session_id: str):
    """Refresh rollups for packed dates belonging to cartons in a completed scan session."""
    if not company or not session_id or not frappe.db.table_exists(ROLLUP) or not frappe.db.table_exists(ARCHIVE):
        return
    days = frappe.db.sql("""
        SELECT DISTINCT DATE(a.packed_at) AS packed_day
        FROM `tabRFID Scan Detail` d
        JOIN `tabFinished Good Pack Archive` a
          ON a.company = d.company AND a.order_no = d.order_no
         AND a.do_no = d.do_no AND a.disp_pack_num = d.disp_pack_num
        WHERE d.session = %(session)s AND d.company = %(company)s AND a.is_deleted = 0
    """, {"session": session_id, "company": company}, as_dict=True)
    now = frappe.utils.now_datetime()
    for row in days:
        if row.packed_day:
            refresh_rollup(company, row.packed_day, now)


def backfill_existing_rollups():
    """Populate daily rollups for all archived packed dates not yet built."""
    if not frappe.db.table_exists(ROLLUP) or not frappe.db.table_exists(ARCHIVE):
        return
    days = frappe.db.sql("""
        SELECT DISTINCT company, DATE(packed_at) AS packed_day
        FROM `tabFinished Good Pack Archive`
        WHERE is_deleted = 0 AND packed_at IS NOT NULL
    """, as_dict=True)
    now = frappe.utils.now_datetime()
    for row in days:
        if row.company and row.packed_day:
            refresh_rollup(row.company, row.packed_day, now)
