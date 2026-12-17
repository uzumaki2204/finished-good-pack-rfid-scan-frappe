import json
import sys
import types
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "tests") not in sys.path:
    sys.path.insert(0, str(ROOT / "tests"))

from test_service import service  # noqa: F401 - initializes Frappe stub outside bench
import frappe

frappe.whitelist = getattr(frappe, "whitelist", lambda **_kw: lambda func: func)
from finished_good_pack_rfid_scan import production_progress


class TestProgressDashboard(unittest.TestCase):
    def test_page_and_navigation_register_progress_dashboard(self):
        pkg = ROOT / "finished_good_pack_rfid_scan/finished_good_pack_rfid_scan"
        page = pkg / "page/production_progress_dashboard/production_progress_dashboard.json"
        config = json.loads(page.read_text(encoding="utf-8"))
        script = page.with_suffix(".js").read_text(encoding="utf-8")
        sidebar = json.loads((pkg / "sidebar/finished_good_pack_rfid_scan/finished_good_pack_rfid_scan.json").read_text(encoding="utf-8"))
        workspace = json.loads((pkg / "workspace/finished_good_pack_rfid_scan/finished_good_pack_rfid_scan.json").read_text(encoding="utf-8"))

        self.assertEqual(config["page_name"], "production-progress-dashboard")
        self.assertIn("production_progress.progress", script)
        self.assertIn("production_progress.product_details", script)
        self.assertIn("type: 'GET'", script)
        self.assertIn("frappe.ui.form.make_control({", script)
        self.assertIn(".fg-date-filters > label {", script)
        self.assertIn("const datesReady = Promise.all([", script)
        self.assertIn("datesReady.then(() => load(1))", script)
        self.assertIn("df: { fieldtype: 'Date', fieldname, label, reqd: 1 }", script)
        self.assertIn("from_date: dates.from_date.get_value()", script)
        self.assertIn("to_date: dates.to_date.get_value()", script)
        self.assertNotIn('type="date"', script)
        self.assertIn("days < 0 || days > 365", script)
        self.assertNotIn("add_inner_button(__('Làm mới')", script)
        self.assertIn('<option value="carton">', script)
        self.assertIn('<option value="piece">', script)
        self.assertIn('unit: result.unit', script)
        self.assertNotIn('Tỷ lệ tại mỗi trạm so với số lượng thùng đã đóng', script)
        self.assertIn("Đã đóng thùng", script)
        self.assertIn("Pre-loading", script)
        self.assertIn("Đã quét RFID", script)
        self.assertIn("Đã xuất", script)
        self.assertIn("Chi tiết theo công ty", script)
        self.assertIn(("Page", "production-progress-dashboard"),
                      {(item.get("link_type"), item.get("link_to")) for item in sidebar["items"]})
        self.assertIn(("Page", "production-progress-dashboard"),
                      {(item.get("link_type"), item.get("link_to")) for item in workspace["links"]})
        patches = (ROOT / "finished_good_pack_rfid_scan/patches.txt").read_text(encoding="utf-8")
        self.assertIn("v0_1_81_progress_carton_counts", patches)

    def test_progress_groups_by_company_name_and_product(self):
        row = types.SimpleNamespace(
            company="COMP-1", company_name="Công ty A", product_code="217H060C",
            packed_qty=12, preload_qty=8, rfid_qty=6, shipped_qty=4,
            scan_coverage_through=datetime(2026, 12, 16, 10, 0, 0),
        )
        summary = types.SimpleNamespace(total=1, packed_qty=12, preload_qty=8, rfid_qty=6, shipped_qty=4)
        sql = MagicMock(side_effect=[[row], [summary]])
        db = types.SimpleNamespace(sql=sql)
        with patch.object(production_progress.frappe, "session", types.SimpleNamespace(user="mgr"), create=True), \
             patch.object(production_progress.frappe, "get_roles", return_value=["RFID Report Manager"], create=True), \
             patch.object(production_progress.frappe, "has_permission", return_value=True, create=True), \
             patch.object(production_progress.frappe, "db", db, create=True):
            result = production_progress.progress(from_date="2026-12-01", to_date="2026-12-16", company="COMP-1")

        self.assertEqual(result["total"], 1)
        self.assertEqual(result["unit"], "carton")
        self.assertEqual(result["items"][0]["companyName"], "Công ty A")
        self.assertEqual(
            [result["items"][0][key] for key in ("packedQty", "preloadingQty", "rfidQty", "shippedQty")],
            [12, 8, 6, 4],
        )
        self.assertEqual(result["summary"]["packedQty"], 12)
        self.assertIn("SUM(r.packed_qty) AS packed_qty", sql.call_args_list[0].args[0])
        self.assertIn("ORDER BY company_name ASC, r.product_code ASC", sql.call_args_list[0].args[0])

        sql.side_effect = [[types.SimpleNamespace(
            company="COMP-1", company_name="Công ty A", product_code="217H060C",
            packed_qty=120, preload_qty=80, rfid_qty=60, shipped_qty=40,
            scan_coverage_through=None,
        )], [types.SimpleNamespace(
            total=1, packed_qty=120, preload_qty=80, rfid_qty=60, shipped_qty=40,
        )]]
        with patch.object(production_progress.frappe, "session", types.SimpleNamespace(user="mgr"), create=True), \
             patch.object(production_progress.frappe, "get_roles", return_value=["RFID Report Manager"], create=True), \
             patch.object(production_progress.frappe, "has_permission", return_value=True, create=True), \
             patch.object(production_progress.frappe, "db", db, create=True):
            pieces = production_progress.progress(
                from_date="2026-12-01", to_date="2026-12-16", company="COMP-1", unit="piece"
            )
        self.assertEqual(pieces["unit"], "piece")
        self.assertEqual(pieces["items"][0]["packedQty"], 120)
        self.assertIn("SUM(r.packed_pieces) AS packed_qty", sql.call_args_list[2].args[0])
        self.assertIn("SUM(r.packed_pieces) AS packed_qty", sql.call_args_list[3].args[0])
        self.assertNotIn("__STAGE_FIELDS__", sql.call_args_list[3].args[0])

    def test_product_details_returns_market_color_size_carton_counts(self):
        detail_row = types.SimpleNamespace(
            market_code="01", color_code="37", color_name="BROWN",
            size_code="006", size_name="XL",
            packed_qty=5, preload_qty=4, rfid_qty=2, shipped_qty=1,
        )
        sql = MagicMock(return_value=[detail_row])
        db = types.SimpleNamespace(sql=sql)
        with patch.object(production_progress.frappe, "session", types.SimpleNamespace(user="mgr"), create=True), \
             patch.object(production_progress.frappe, "get_roles", return_value=["RFID Report Manager"], create=True), \
             patch.object(production_progress.frappe, "has_permission", return_value=True, create=True), \
             patch.object(production_progress.frappe, "db", db, create=True):
            result = production_progress.product_details(
                company="COMP-1", product_code="217H060C", from_date="2026-12-01", to_date="2026-12-16"
            )

        self.assertEqual(len(result["items"]), 1)
        self.assertEqual(result["items"][0]["colorName"], "BROWN")
        self.assertEqual(result["items"][0]["sizeName"], "XL")
        self.assertEqual(result["items"][0]["packedQty"], 5)
        self.assertIn("COUNT(DISTINCT a.inner_pack_num)", sql.call_args_list[0].args[0])
        with patch.object(production_progress.frappe, "session", types.SimpleNamespace(user="mgr"), create=True), \
             patch.object(production_progress.frappe, "get_roles", return_value=["RFID Report Manager"], create=True), \
             patch.object(production_progress.frappe, "has_permission", return_value=True, create=True), \
             patch.object(production_progress.frappe, "db", db, create=True):
            pieces = production_progress.product_details(
                company="COMP-1", product_code="217H060C", unit="piece"
            )
        self.assertEqual(pieces["unit"], "piece")
        self.assertIn("SUM(a.quantity)", sql.call_args_list[1].args[0])
        self.assertIn("SUM(CASE WHEN EXISTS", sql.call_args_list[1].args[0])

    def test_refresh_rollup_counts_distinct_cartons_and_maps_rfid(self):
        inserted = []
        archive_row = types.SimpleNamespace(
            product_code="217H060C", market_code="01",
            packed_qty=3, preload_qty=2, shipped_qty=1,
            packed_pieces=28, preload_pieces=18, shipped_pieces=8,
        )
        scan_row = types.SimpleNamespace(
            product_code="217H060C", market_code="01", rfid_qty=2, rfid_pieces=16,
        )
        sql = MagicMock(side_effect=[[archive_row], [scan_row]])
        db = types.SimpleNamespace(
            table_exists=lambda _dt: True,
            get_value=MagicMock(side_effect=[datetime(2026, 12, 16, 12), None]),
            sql=sql,
            delete=MagicMock(),
        )
        utils = types.SimpleNamespace(now_datetime=lambda: datetime(2026, 12, 16, 12, 5, 0))
        with patch.object(production_progress.frappe, "db", db, create=True), \
             patch.object(production_progress.frappe, "utils", utils, create=True), \
             patch.object(production_progress.frappe, "get_doc",
                          side_effect=lambda doc: types.SimpleNamespace(
                              insert=lambda **_kw: inserted.append(doc)), create=True):
            production_progress.refresh_rollup("COMP-1", date(2026, 12, 10))
            db.get_value.assert_called_once_with(
                "RFID Scan Session", {"company": "COMP-1", "status": "Completed"},
                "session_completed_at", order_by="session_completed_at desc",
            )
            self.assertEqual(inserted[0]["scan_coverage_through"], datetime(2026, 12, 16, 12))
            sql.side_effect = [[archive_row], []]
            production_progress.refresh_rollup("COMP-2", date(2026, 12, 10))
            self.assertIsNone(inserted[1]["scan_coverage_through"])
            self.assertEqual(inserted[1]["rfid_qty"], 0)

        archive_sql = sql.call_args_list[0].args[0]
        self.assertIn("COUNT(DISTINCT inner_pack_num)", archive_sql)
        self.assertIn("WHEN loaded_at IS NOT NULL THEN inner_pack_num", archive_sql)
        self.assertIn("SUM(quantity) AS packed_pieces", archive_sql)
        self.assertEqual(len(inserted), 2)
        self.assertEqual(inserted[0]["packed_qty"], 3)
        self.assertEqual(inserted[0]["preload_qty"], 2)
        self.assertEqual(inserted[0]["rfid_qty"], 2)
        self.assertEqual(inserted[0]["shipped_qty"], 1)
        self.assertEqual(inserted[0]["incomplete_rfid_qty"], 0)
        self.assertEqual(
            [inserted[0][field] for field in
             ("packed_pieces", "preload_pieces", "rfid_pieces", "shipped_pieces")],
            [28, 18, 16, 8],
        )
        self.assertIn("SUM(quantity) AS carton_pieces", sql.call_args_list[1].args[0])

    def test_invalid_unit_rejected_before_query(self):
        with patch.object(production_progress.frappe, "session", types.SimpleNamespace(user="mgr"), create=True), \
             patch.object(production_progress.frappe, "get_roles", return_value=["RFID Report Manager"], create=True), \
             patch.object(production_progress.frappe, "throw", side_effect=ValueError, create=True), \
             patch.object(production_progress.frappe, "ValidationError", ValueError, create=True), \
             patch.object(production_progress.frappe, "db", MagicMock(), create=True):
            for invalid in ("pieces", "Piece", "", ["piece"]):
                with self.assertRaises(ValueError):
                    production_progress.progress(unit=invalid)


if __name__ == "__main__":
    unittest.main()
