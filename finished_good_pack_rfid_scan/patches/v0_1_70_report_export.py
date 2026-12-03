"""Create the report export tracker and the report aggregation index on Pilot."""

import frappe

from finished_good_pack_rfid_scan.install import ensure_indexes


def execute():
    frappe.reload_doc("finished_good_pack_rfid_scan", "doctype", "rfid_report_export")
    ensure_indexes()
