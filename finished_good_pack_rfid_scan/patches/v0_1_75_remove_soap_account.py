"""Delete the retired SOAP account DocType and its stored credentials."""

import frappe


DOCTYPE = "RFID SOAP Account"


def execute():
    doctype_exists = frappe.db.exists("DocType", DOCTYPE)
    if frappe.db.table_exists(DOCTYPE):
        if doctype_exists:
            for name in frappe.get_all(DOCTYPE, pluck="name"):
                frappe.delete_doc(
                    DOCTYPE,
                    name,
                    ignore_permissions=True,
                    force=True,
                    delete_permanently=True,
                )

        frappe.db.sql("DROP TABLE IF EXISTS `tabRFID SOAP Account`")

    # Password fields are stored separately from the DocType table.
    frappe.db.sql("DELETE FROM `__Auth` WHERE doctype = %s", (DOCTYPE,))
    frappe.db.delete("Deleted Document", {"deleted_doctype": DOCTYPE})

    for name in frappe.get_all("Custom Field", filters={"dt": DOCTYPE}, pluck="name"):
        frappe.delete_doc(
            "Custom Field", name, ignore_permissions=True, force=True, delete_permanently=True
        )
    if doctype_exists:
        frappe.delete_doc(
            "DocType",
            DOCTYPE,
            ignore_permissions=True,
            force=True,
            delete_permanently=True,
        )

    for name in frappe.get_all("Property Setter", filters={"doc_type": DOCTYPE}, pluck="name"):
        frappe.delete_doc(
            "Property Setter", name, ignore_permissions=True, force=True, delete_permanently=True
        )
    for name in frappe.get_all("Custom DocPerm", filters={"parent": DOCTYPE}, pluck="name"):
        frappe.delete_doc(
            "Custom DocPerm", name, ignore_permissions=True, force=True, delete_permanently=True
        )

    frappe.clear_cache(doctype=DOCTYPE)
