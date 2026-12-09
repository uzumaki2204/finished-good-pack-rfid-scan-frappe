"""Refresh Company Link fields after the contract-only Company flag is added."""

import frappe


def execute():
    frappe.reload_doc('finished_good_pack_rfid_scan', "doctype", 'rfid_booking_snapshot')
    frappe.clear_cache(doctype='RFID Booking Snapshot')
    frappe.reload_doc('finished_good_pack_rfid_scan', "doctype", 'rfid_scan_detail')
    frappe.clear_cache(doctype='RFID Scan Detail')
    frappe.reload_doc('finished_good_pack_rfid_scan', "doctype", 'rfid_scan_session')
    frappe.clear_cache(doctype='RFID Scan Session')
    frappe.reload_doc('finished_good_pack_rfid_scan', "doctype", 'rfid_session_photo')
    frappe.clear_cache(doctype='RFID Session Photo')
    frappe.reload_doc('finished_good_pack_rfid_scan', "doctype", 'rfid_sql_account')
    frappe.clear_cache(doctype='RFID SQL Account')
