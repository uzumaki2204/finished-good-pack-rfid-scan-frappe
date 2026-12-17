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
        self.assertIn("type: 'GET'", script)
        self.assertIn("Đã đóng thùng", script)
        self.assertIn("Pre-loading (scan barcode)", script)
        self.assertIn("Đã quét RFID", script)
        self.assertIn("Đã xuất", script)
        self.assertNotIn("['warehouseQty'", script)
        self.assertNotIn("['packedToPreloadingGap'", script)
        patches = (ROOT / "finished_good_pack_rfid_scan/patches.txt").read_text(encoding="utf-8")
        self.assertIn("v0_1_80_refresh_progress_preloading", patches)
        self.assertIn(("Page", "production-progress-dashboard"),
                      {(item.get("link_type"), item.get("link_to")) for item in sidebar["items"]})
        self.assertIn(("Page", "production-progress-dashboard"),
                      {(item.get("link_type"), item.get("link_to")) for item in workspace["links"]})

    def test_progress_returns_four_stage_quantities(self):
        row = types.SimpleNamespace(
            company="COMP-1", product_code="217H060C", market_code="01",
            packed_qty=120, preload_qty=80, rfid_qty=60, shipped_qty=40,
            incomplete_rfid_qty=20, unmapped_scan_qty=0,
            scan_coverage_through=datetime(2026, 12, 16, 10, 0, 0),
            packed_to_preload_gap=40, preload_to_rfid_gap=20,
            rfid_to_shipped_gap=20, total_unshipped_gap=80,
        )
        sql = MagicMock(side_effect=[[row], [(1,)]])
        db = types.SimpleNamespace(sql=sql)
        with patch.object(production_progress.frappe, "session", types.SimpleNamespace(user="mgr"), create=True), \
             patch.object(production_progress.frappe, "get_roles", return_value=["RFID Report Manager"], create=True), \
             patch.object(production_progress.frappe, "has_permission", return_value=True, create=True), \
             patch.object(production_progress.frappe, "db", db, create=True):
            result = production_progress.progress(from_date="2026-12-01", to_date="2026-12-16", company="COMP-1")

        self.assertEqual(result["total"], 1)
        self.assertEqual(
            [result["items"][0][key] for key in ("packedQty", "preloadingQty", "rfidQty", "shippedQty")],
            [120, 80, 60, 40],
        )
        self.assertEqual(result["items"][0]["packedToPreloadingGap"], 40)
        self.assertEqual(result["items"][0]["warehouseQty"], 40)

    def test_refresh_rollup_sums_quantity_and_maps_carton_rfid(self):
        inserted = []
        archive_row = types.SimpleNamespace(
            product_code="217H060C", market_code="01",
            packed_qty=24, preload_qty=18, shipped_qty=12,
        )
        scan_row = types.SimpleNamespace(product_code="217H060C", market_code="01", rfid_qty=15)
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
        self.assertIn("SUM(quantity)", archive_sql)
        self.assertNotIn("SUM(carton_quantity)", archive_sql)
        self.assertIn("WHEN loaded_at IS NOT NULL THEN quantity", archive_sql)
        self.assertNotIn("load_status IN", archive_sql)
        self.assertNotIn("preloaded_at IS NOT NULL", archive_sql)
        self.assertEqual(len(inserted), 2)
        self.assertEqual(inserted[0]["packed_qty"], 24)
        self.assertEqual(inserted[0]["preload_qty"], 18)
        self.assertEqual(inserted[0]["rfid_qty"], 15)
        self.assertEqual(inserted[0]["shipped_qty"], 12)
        self.assertEqual(inserted[0]["incomplete_rfid_qty"], 3)


if __name__ == "__main__":
    unittest.main()
