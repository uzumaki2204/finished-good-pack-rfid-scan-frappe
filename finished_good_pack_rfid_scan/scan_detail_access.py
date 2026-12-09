"""Keep standard RFID Scan Detail list reads scoped to one session."""

import frappe

from finished_good_pack_rfid_scan.i18n import message


DOCTYPE = "RFID Scan Detail"
MAX_PAGE_SIZE = 500


def _session_filter(raw_filters):
    try:
        filters = frappe.parse_json(raw_filters) if isinstance(raw_filters, str) else raw_filters
    except (TypeError, ValueError):
        return None
    if isinstance(filters, dict):
        value = filters.get("session")
        if isinstance(value, str) and value.strip():
            return value.strip()
    elif isinstance(filters, (list, tuple)):
        for item in filters:
            if not isinstance(item, (list, tuple)):
                continue
            if len(item) == 4:
                doctype, field, operator, value = item
                if doctype != DOCTYPE:
                    continue
            elif len(item) == 3:
                field, operator, value = item
            else:
                continue
            if field == "session" and operator in ("=", "==") and isinstance(value, str) and value.strip():
                return value.strip()
    return None


def permission_query_conditions(user=None, doctype=None):
    """Apply to Desk reportview and REST get_list, including saved list filters."""
    form = getattr(frappe.local, "form_dict", None) or {}
    session = _session_filter(form.get("filters"))
    if not session or len(session) > 140:
        return "1=0"
    command = str(form.get("cmd") or getattr(getattr(frappe.local, "request", None), "path", ""))
    page_size = next((form[key] for key in ("limit_page_length", "page_length", "limit")
                      if form.get(key) is not None), None)
    if page_size is not None and not command.endswith("get_count"):
        try:
            if int(page_size) < 1 or int(page_size) > MAX_PAGE_SIZE:
                raise ValueError
        except (TypeError, ValueError):
            frappe.throw(message("report.page_size_invalid"), frappe.ValidationError)
    return f"`tab{DOCTYPE}`.`session` = {frappe.db.escape(session, percent=False)}"
