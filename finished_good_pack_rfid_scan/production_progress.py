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
PAGE_SIZE = 500
DETAIL_LIMIT = 500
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


def _unit(unit):
    if not isinstance(unit, str) or unit not in ("carton", "piece"):
        frappe.throw(_("Đơn vị không hợp lệ."), frappe.ValidationError)
    return unit


def _validate_filters(company=None, product_code=None, market_code=None):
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

    return resolved_company, resolved_product, resolved_market


def _aggregate(params, page, unit):
    args = {**params, "limit": PAGE_SIZE, "offset": (page - 1) * PAGE_SIZE}
    suffix = "_qty" if unit == "carton" else "_pieces"
    fields = ",\n               ".join(
        f"SUM(r.{stage}{suffix}) AS {stage}_qty" for stage in ("packed", "preload", "rfid", "shipped")
    )
    rows = frappe.db.sql("""
        SELECT r.company,
               COALESCE(NULLIF(c.company_name, ''), r.company) AS company_name,
               r.product_code,
               __STAGE_FIELDS__,
               MAX(r.scan_coverage_through) AS scan_coverage_through
        FROM `tabFinished Good Progress Daily` r
        LEFT JOIN `tabCompany` c ON c.name = r.company
        WHERE r.report_date >= %(start)s
          AND r.report_date <= %(end)s
          AND (%(company)s IS NULL OR r.company = %(company)s)
          AND (%(product_code)s IS NULL OR r.product_code = %(product_code)s)
          AND (%(market_code)s IS NULL OR r.market_code = %(market_code)s)
        GROUP BY r.company, company_name, r.product_code
        ORDER BY company_name ASC, r.product_code ASC
        LIMIT %(limit)s OFFSET %(offset)s
    """.replace("__STAGE_FIELDS__", fields), args, as_dict=True)
    summary_rows = frappe.db.sql("""
        SELECT COUNT(*) AS total,
               COALESCE(SUM(x.packed_qty), 0) AS packed_qty,
               COALESCE(SUM(x.preload_qty), 0) AS preload_qty,
               COALESCE(SUM(x.rfid_qty), 0) AS rfid_qty,
               COALESCE(SUM(x.shipped_qty), 0) AS shipped_qty
        FROM (
            SELECT r.company, r.product_code,
                   __STAGE_FIELDS__
            FROM `tabFinished Good Progress Daily` r
            WHERE r.report_date >= %(start)s
              AND r.report_date <= %(end)s
              AND (%(company)s IS NULL OR r.company = %(company)s)
              AND (%(product_code)s IS NULL OR r.product_code = %(product_code)s)
              AND (%(market_code)s IS NULL OR r.market_code = %(market_code)s)
            GROUP BY r.company, r.product_code
        ) x
    """.replace("__STAGE_FIELDS__", fields), params, as_dict=True)
    summary = summary_rows[0] if summary_rows else None
    return rows, summary


@frappe.whitelist(methods=["GET"])
def progress(from_date: str | None = None, to_date: str | None = None,
             company: str | None = None, product_code: str | None = None,
             market_code: str | None = None, page: str | int = 1,
             unit: str = "carton"):
    """Return indexed daily rollups grouped by company name (A-Z) and product."""
    _authorize()
    unit = _unit(unit)
    start, end = _dates(from_date, to_date)
    try:
        page = int(page)
    except (TypeError, ValueError):
        frappe.throw(_("Số trang không hợp lệ."), frappe.ValidationError)
    if page < 1:
        frappe.throw(_("Số trang không hợp lệ."), frappe.ValidationError)

    resolved_company, resolved_product, resolved_market = _validate_filters(
        company, product_code, market_code
    )
    params = {
        "start": start, "end": end,
        "company": resolved_company,
        "product_code": resolved_product,
        "market_code": resolved_market,
    }
    rows, summary = _aggregate(params, page, unit)
    total = int(getattr(summary, "total", 0) or 0) if summary else 0
    return {
        "items": [{
            "company": row.company,
            "companyName": row.company_name or row.company,
            "productCode": row.product_code,
            "packedQty": int(row.packed_qty or 0),
            "preloadingQty": int(row.preload_qty or 0),
            "rfidQty": int(row.rfid_qty or 0),
            "shippedQty": int(row.shipped_qty or 0),
            "scanCoverageThrough": str(row.scan_coverage_through) if row.scan_coverage_through else None,
        } for row in rows],
        "summary": {
            "packedQty": int(getattr(summary, "packed_qty", 0) or 0) if summary else 0,
            "preloadingQty": int(getattr(summary, "preload_qty", 0) or 0) if summary else 0,
            "rfidQty": int(getattr(summary, "rfid_qty", 0) or 0) if summary else 0,
            "shippedQty": int(getattr(summary, "shipped_qty", 0) or 0) if summary else 0,
        },
        "total": total,
        "page": page,
        "pageSize": PAGE_SIZE,
        "fromDate": str(start),
        "toDate": str(end),
        "unit": unit,
        "cohort": "packed_at",
    }


@frappe.whitelist(methods=["GET"])
def product_details(company: str, product_code: str,
                    from_date: str | None = None, to_date: str | None = None,
                    market_code: str | None = None, unit: str = "carton"):
    """Return market, color and size counts for an expanded company/product row."""
    _authorize()
    unit = _unit(unit)
    start, end = _dates(from_date, to_date)
    resolved_company, resolved_product, resolved_market = _validate_filters(
        company, product_code, market_code
    )
    if not resolved_company or not resolved_product:
        frappe.throw(_("Thiếu công ty hoặc mã hàng để xem chi tiết."), frappe.ValidationError)

    start_dt = datetime.combine(start, datetime.min.time())
    end_dt = datetime.combine(end + timedelta(days=1), datetime.min.time())
    # Identifiers below are fixed; request input only selects one of these two expressions.
    if unit == "carton":
        aggregates = (
            "COUNT(DISTINCT a.inner_pack_num)",
            "COUNT(DISTINCT CASE WHEN a.loaded_at IS NOT NULL THEN a.inner_pack_num END)",
            "COUNT(DISTINCT CASE WHEN a.load_status = 'Shipped' THEN a.inner_pack_num END)",
            "COUNT(DISTINCT CASE WHEN EXISTS (__SCAN_QUERY__) THEN a.inner_pack_num END)",
        )
    else:
        aggregates = (
            "SUM(a.quantity)",
            "SUM(CASE WHEN a.loaded_at IS NOT NULL THEN a.quantity ELSE 0 END)",
            "SUM(CASE WHEN a.load_status = 'Shipped' THEN a.quantity ELSE 0 END)",
            "SUM(CASE WHEN EXISTS (__SCAN_QUERY__) THEN a.quantity ELSE 0 END)",
        )
    scan = """SELECT 1 FROM `tabRFID Scan Detail` d
        JOIN `tabRFID Scan Session` s ON s.name = d.session AND s.status = 'Completed'
        WHERE d.company = %(company)s AND d.order_no = a.order_no
          AND d.do_no = a.do_no AND d.disp_pack_num = a.disp_pack_num
          AND COALESCE(d.normalized_rfid, '') != ''
          AND (a.color_code = '' OR COALESCE(d.color_code, '') = '' OR d.color_code = a.color_code)
          AND (a.size_code = '' OR COALESCE(d.size_code, '') = '' OR d.size_code = a.size_code)"""
    query = """
        SELECT a.market_code, a.color_code, MAX(a.color_name) AS color_name,
               a.size_code, MAX(a.size_name) AS size_name,
               __PACKED__ AS packed_qty,
               __LOADED__ AS preload_qty,
               __SHIPPED__ AS shipped_qty,
               __SCANNED__ AS rfid_qty
        FROM `tabFinished Good Pack Archive` a
        WHERE a.company = %(company)s
          AND a.product_code = %(product_code)s
          AND a.is_deleted = 0
          AND a.packed_at >= %(start_dt)s
          AND a.packed_at < %(end_dt)s
          AND (%(market_code)s IS NULL OR a.market_code = %(market_code)s)
        GROUP BY a.market_code, a.color_code, a.size_code
        ORDER BY a.market_code ASC, a.color_code ASC, a.size_code ASC
        LIMIT %(limit)s
    """
    for placeholder, expression in zip(("__PACKED__", "__LOADED__", "__SHIPPED__", "__SCANNED__"), aggregates):
        query = query.replace(placeholder, expression.replace("__SCAN_QUERY__", scan))
    rows = frappe.db.sql(query, {
        "company": resolved_company,
        "product_code": resolved_product,
        "market_code": resolved_market,
        "start_dt": start_dt,
        "end_dt": end_dt,
        "limit": DETAIL_LIMIT,
    }, as_dict=True)
    return {
        "company": resolved_company,
        "productCode": resolved_product,
        "unit": unit,
        "items": [{
            "marketCode": row.market_code or "",
            "colorCode": row.color_code or "",
            "colorName": row.color_name or "",
            "sizeCode": row.size_code or "",
            "sizeName": row.size_name or "",
            "packedQty": int(row.packed_qty or 0),
            "preloadingQty": int(row.preload_qty or 0),
            "rfidQty": int(row.rfid_qty or 0),
            "shippedQty": int(row.shipped_qty or 0),
        } for row in rows],
    }


def refresh_rollup(company, day, refreshed_at=None):
    """Rebuild one day/company carton rollup from saved archive and completed RFID scans."""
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
    # Count distinct cartons (inner_pack_num) because multi-color/size cartons span multiple rows.
    archive_rows = frappe.db.sql("""
        SELECT product_code, market_code,
               COUNT(DISTINCT inner_pack_num) AS packed_qty,
               COUNT(DISTINCT CASE WHEN loaded_at IS NOT NULL THEN inner_pack_num END) AS preload_qty,
               COUNT(DISTINCT CASE WHEN load_status = 'Shipped' THEN inner_pack_num END) AS shipped_qty,
               SUM(quantity) AS packed_pieces,
               SUM(CASE WHEN loaded_at IS NOT NULL THEN quantity ELSE 0 END) AS preload_pieces,
               SUM(CASE WHEN load_status = 'Shipped' THEN quantity ELSE 0 END) AS shipped_pieces
        FROM `tabFinished Good Pack Archive`
        WHERE company = %(company)s AND is_deleted = 0
            AND packed_at >= %(day)s AND packed_at < %(end)s
        GROUP BY product_code, market_code
    """, args, as_dict=True)
    scans = frappe.db.sql("""
        SELECT c.product_code, c.market_code,
               COUNT(DISTINCT c.inner_pack_num) AS rfid_qty,
               SUM(c.carton_pieces) AS rfid_pieces
        FROM (
            SELECT inner_pack_num, order_no, do_no, disp_pack_num, product_code, market_code,
                   SUM(quantity) AS carton_pieces
            FROM `tabFinished Good Pack Archive`
            WHERE company = %(company)s AND is_deleted = 0
                AND packed_at >= %(day)s AND packed_at < %(end)s
                AND COALESCE(order_no, '') != ''
                AND COALESCE(do_no, '') != ''
                AND COALESCE(disp_pack_num, '') != ''
            GROUP BY inner_pack_num, order_no, do_no, disp_pack_num, product_code, market_code
        ) c
        WHERE EXISTS (
            SELECT 1
            FROM `tabRFID Scan Detail` d
            JOIN `tabRFID Scan Session` s ON s.name = d.session AND s.status = 'Completed'
            WHERE d.company = %(company)s
              AND d.order_no = c.order_no
              AND d.do_no = c.do_no
              AND d.disp_pack_num = c.disp_pack_num
              AND COALESCE(d.normalized_rfid, '') != ''
        )
        GROUP BY c.product_code, c.market_code
    """, args, as_dict=True)
    scan_map = {
        (row.product_code, row.market_code): (int(row.rfid_qty or 0), int(row.rfid_pieces or 0))
        for row in scans
    }
    rows = {}
    for row in archive_rows:
        key = (row.product_code, row.market_code)
        rows[key] = {
            "packed_qty": int(row.packed_qty or 0),
            "preload_qty": int(row.preload_qty or 0),
            "shipped_qty": int(row.shipped_qty or 0),
            "rfid_qty": scan_map.get(key, (0, 0))[0],
            "packed_pieces": int(row.packed_pieces or 0),
            "preload_pieces": int(row.preload_pieces or 0),
            "shipped_pieces": int(row.shipped_pieces or 0),
            "rfid_pieces": scan_map.get(key, (0, 0))[1],
        }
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
            "packed_pieces": counts["packed_pieces"], "preload_pieces": counts["preload_pieces"],
            "rfid_pieces": counts["rfid_pieces"], "shipped_pieces": counts["shipped_pieces"],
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
