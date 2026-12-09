"""Index session-scoped Frappe list reads with the default creation sort."""

import frappe


def execute():
    frappe.db.add_index("RFID Scan Detail", ["session", "creation"], "fg_rfid_scan_session_created")
