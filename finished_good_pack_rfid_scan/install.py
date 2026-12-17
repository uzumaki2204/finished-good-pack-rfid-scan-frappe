"""Idempotent app-owned module, route and index setup."""

import json
import frappe

from finished_good_pack_rfid_scan.i18n import message


REQUIRED_DOCTYPES = ("Company", "Market", "Factory Device")
ROLES = ("RFID Scan Manager", "RFID Scan Operator", "RFID Report Manager")
WIDE_LIST_VIEWS = {
    "RFID Report Export": [
        ("status", "Status"),
        ("requested_by", "Requested By"),
        ("language", "Language"),
        ("filters_json", "Filters"),
        ("file_name", "Private File"),
        ("error_key", "Error Key"),
        ("expires_at", "Expires At"),
    ],
    "RFID Session Photo": [
        ("original_name", "Original name"),
        ("session", "Session"),
        ("company", "Company"),
        ("device", "Device"),
        ("request_key", "Request key"),
        ("image_file", "Image file"),
        ("thumbnail_file", "Thumbnail file"),
        ("width", "Width"),
        ("height", "Height"),
        ("byte_size", "Stored bytes"),
        ("deleted", "Deleted"),
    ],
}


def _roles():
    for role in ROLES:
        if not frappe.db.exists("Role", role):
            frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert(ignore_permissions=True)


def _dependencies():
    for doctype in REQUIRED_DOCTYPES:
        if not frappe.db.exists("DocType", doctype):
            frappe.throw(message("error.missing_dependency", doctype=doctype), frappe.ValidationError)


def before_install():
    _dependencies()
    _roles()
    from finished_good_pack_rfid_scan.web_page import check_route

    check_route()


def before_migrate():
    _dependencies()
    _roles()


def ensure_default_list_view_settings():
    if not frappe.db.exists("DocType", "List View Settings"):
        return
    for doctype, columns in WIDE_LIST_VIEWS.items():
        if frappe.db.exists("List View Settings", doctype):
            continue
        payload = [{"fieldname": fieldname, "label": label} for fieldname, label in columns]
        total_fields = str(min(max(len(payload), 4), 10))
        frappe.get_doc({
            "doctype": "List View Settings",
            "name": doctype,
            "total_fields": total_fields,
            "fields": json.dumps(payload),
        }).insert(ignore_permissions=True)


def after_migrate():
    from finished_good_pack_rfid_scan.web_page import ensure_page

    ensure_page()
    ensure_indexes()
    ensure_default_list_view_settings()
    ensure_archive_navigation()
    frappe.clear_cache()


def ensure_archive_navigation():
    links = ("Finished Good Pack Archive", "Finished Good Pack Sync")
    pages = (("production-progress-dashboard", "Tiến độ sản xuất và xuất hàng", "chart-no-axes-combined"),)
    name = "Finished Good Pack RFID Scan"
    if not all(frappe.db.exists("DocType", doctype) for doctype in links):
        return
    available_pages = [row for row in pages if frappe.db.exists("Page", row[0])]
    for sidebar_type in ("Sidebar", "Workspace Sidebar"):
        if not frappe.db.exists("DocType", sidebar_type) or not frappe.db.exists(sidebar_type, name):
            continue
        sidebar = frappe.get_doc(sidebar_type, name)
        if sidebar.module != name or getattr(sidebar, "app", None) not in (None, "finished_good_pack_rfid_scan"):
            continue
        existing = {(item.link_type, item.link_to) for item in sidebar.items}
        missing = [doctype for doctype in links if ("DocType", doctype) not in existing]
        missing_pages = [row for row in available_pages if ("Page", row[0]) not in existing]
        for doctype in missing:
            sidebar.append("items", {"type": "Link", "label": doctype,
                "link_type": "DocType", "link_to": doctype, "icon": "package"})
        for page_to, label, icon in missing_pages:
            sidebar.append("items", {"type": "Link", "label": label,
                "link_type": "Page", "link_to": page_to, "icon": icon})
        if missing or missing_pages:
            sidebar.save(ignore_permissions=True)
    if frappe.db.exists("DocType", "Workspace") and frappe.db.exists("Workspace", name):
        workspace = frappe.get_doc("Workspace", name)
        if workspace.module == name and workspace.public and not workspace.for_user:
            existing = {(item.link_type, item.link_to) for item in workspace.links}
            missing = [doctype for doctype in links if ("DocType", doctype) not in existing]
            missing_pages = [row for row in available_pages if ("Page", row[0]) not in existing]
            if missing or missing_pages:
                card = next((item for item in workspace.links if item.type == "Card Break"
                             and item.label == "Operations & Reports"), None)
                if card:
                    insert_at = next((i for i, row in enumerate(workspace.links)
                                      if row.type == "Card Break" and row.label != card.label),
                                     len(workspace.links))
                    added = [
                        {"type": "Link", "label": doctype, "link_type": "DocType", "link_to": doctype}
                        for doctype in missing
                    ] + [
                        {"type": "Link", "label": label, "link_type": "Page", "link_to": page_to, "icon": icon}
                        for page_to, label, icon in missing_pages
                    ]
                    for entry in added:
                        item = workspace.append("links", entry)
                        workspace.links.remove(item)
                        workspace.links.insert(insert_at, item)
                        insert_at += 1
                    card.link_count = int(card.link_count or 0) + len(added)
                    for index, item in enumerate(workspace.links, 1):
                        item.idx = index
                    workspace.save(ignore_permissions=True)


def ensure_indexes():
    indexes = (
        ("RFID Scan Session", ["session_started_at", "name"], "fg_rfid_report_date"),
        ("RFID Scan Session", ["company", "status", "session_started_at"], "fg_rfid_session_scope"),
        ("RFID Scan Session", ["company", "status", "session_completed_at"], "fg_rfid_history_scope"),
        ("RFID Booking Snapshot", ["session", "booking_id"], "fg_rfid_booking_scope"),
        ("RFID Scan Detail", ["company", "normalized_rfid"], "fg_rfid_duplicate_scope"),
        ("RFID Scan Detail", ["session", "scanned_at"], "fg_rfid_scan_session"),
        ("RFID Scan Detail", ["session", "creation"], "fg_rfid_scan_session_created"),
        ("RFID Scan Detail", ["device"], "fg_rfid_scan_device"),
        ("RFID Scan Session", ["device"], "fg_rfid_session_device"),
        ("RFID Session Photo", ["device"], "fg_rfid_photo_device"),
        ("RFID Scan Detail", ["session", "booking_id", "order_no"], "fg_rfid_options_scan"),
        ("RFID Scan Detail", ["session", "booking_id", "order_no", "do_no", "disp_pack_num"], "fg_rfid_report_boxes"),
        ("RFID Scan Detail", ["company", "order_no", "do_no", "disp_pack_num"], "fg_rfid_detail_order_carton"),
        ("Finished Good Pack Archive", ["company", "inner_pack_num"], "fg_pack_archive_carton"),
        ("Finished Good Pack Archive", ["company", "is_deleted", "packed_at"], "fg_pack_archive_company_packed"),
        ("Finished Good Pack Archive", ["company", "product_code", "is_deleted", "packed_at"], "fg_pack_archive_company_product_packed"),
        ("Finished Good Pack Archive", ["company", "order_no", "do_no", "disp_pack_num"], "fg_pack_archive_order_carton"),
        ("Finished Good Progress Daily", ["report_date", "company", "product_code", "market_code"], "fg_progress_date_company_product"),
        ("Finished Good Progress Daily", ["company", "report_date", "product_code", "market_code"], "fg_progress_company_date_product"),
    )
    for doctype, fields, index_name in indexes:
        if frappe.db.exists("DocType", doctype):
            frappe.db.add_index(doctype, fields, index_name)
