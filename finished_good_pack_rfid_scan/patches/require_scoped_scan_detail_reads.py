"""Remove standard report and export permissions from legacy custom role rows."""

import frappe


def execute():
    doctype = "RFID Scan Detail"
    for row in frappe.get_all("Custom DocPerm", filters={"parent": doctype}, pluck="name"):
        frappe.db.set_value("Custom DocPerm", row, {"report": 0, "export": 0})
    frappe.clear_cache(doctype=doctype)
