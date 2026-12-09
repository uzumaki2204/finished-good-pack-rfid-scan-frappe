import types
import unittest
from unittest.mock import patch

import test_reporting  # Initializes the local Frappe test stub.
import frappe

from finished_good_pack_rfid_scan import scan_detail_access


class ScanDetailAccessTests(unittest.TestCase):
    def setUp(self):
        for name, value in {
            "local": types.SimpleNamespace(form_dict={}),
            "parse_json": __import__("json").loads,
            "db": types.SimpleNamespace(escape=lambda value, percent=False: "'" + value.replace("'", "''") + "'"),
            "ValidationError": ValueError,
            "throw": lambda text, error: (_ for _ in ()).throw(error(text)),
        }.items():
            patcher = patch.object(frappe, name, value, create=True)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_unscoped_list_reads_no_rows(self):
        self.assertEqual(scan_detail_access.permission_query_conditions(), "1=0")
        frappe.local.form_dict = {"filters": '{"company":"C1"}'}
        self.assertEqual(scan_detail_access.permission_query_conditions(), "1=0")

    def test_session_filter_is_required_for_dict_and_desk_filters(self):
        frappe.local.form_dict = {"filters": '{"session":"S1"}', "limit_page_length": "50"}
        self.assertEqual(scan_detail_access.permission_query_conditions(), "`tabRFID Scan Detail`.`session` = 'S1'")
        frappe.local.form_dict = {"filters": '[["RFID Scan Detail","session","=","S2"]]', "limit": "20"}
        self.assertEqual(scan_detail_access.permission_query_conditions(), "`tabRFID Scan Detail`.`session` = 'S2'")

    def test_unbounded_page_is_rejected(self):
        frappe.local.form_dict = {"filters": {"session": "S1"}, "limit_page_length": "501"}
        with self.assertRaises(ValueError):
            scan_detail_access.permission_query_conditions()
        frappe.local.form_dict["limit_page_length"] = "0"
        with self.assertRaises(ValueError):
            scan_detail_access.permission_query_conditions()


if __name__ == "__main__":
    unittest.main()
