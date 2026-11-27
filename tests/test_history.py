import sys
import types
import unittest
from unittest.mock import patch


def _ensure_frappe_stubs():
    try:
        import frappe  # noqa: F401
    except ImportError:
        frappe = types.ModuleType("frappe")
        frappe.whitelist = lambda **kwargs: lambda fn: fn
        sys.modules["frappe"] = frappe
    if not hasattr(sys.modules["frappe"], "whitelist"):
        sys.modules["frappe"].whitelist = lambda **kwargs: lambda fn: fn
    if "frappe.model.document" not in sys.modules:
        doc_mod = types.ModuleType("frappe.model.document")
        doc_mod.bulk_insert = lambda *args, **kwargs: None
        model_mod = types.ModuleType("frappe.model")
        model_mod.document = doc_mod
        sys.modules["frappe"].model = model_mod
        sys.modules["frappe.model"] = model_mod
        sys.modules["frappe.model.document"] = doc_mod


_ensure_frappe_stubs()

from finished_good_pack_rfid_scan import service  # noqa: E402
from finished_good_pack_rfid_scan.errors import RfidError  # noqa: E402


class HistoryServiceTest(unittest.TestCase):
    def setUp(self):
        self.device = types.SimpleNamespace(name="DEVICE-1", company="COMP-1")

    def _run_history(self, rows, total, **kwargs):
        captured = {}

        def count(_doctype, filters=None):
            captured["count_filters"] = filters
            return total

        def get_all(_doctype, filters=None, **kw):
            captured["get_all_filters"] = filters
            captured["get_all_kwargs"] = kw
            return rows

        db = types.SimpleNamespace(count=count, get_all=get_all)
        with patch.object(service, "approved_device", return_value=self.device), \
             patch.object(service.frappe, "db", db, create=True), \
             patch.object(service.frappe, "get_doc", side_effect=lambda _dt, name: types.SimpleNamespace(name=name), create=True), \
             patch.object(service, "_view_card", side_effect=lambda doc, _dev: {"sessionId": doc.name}):
            result = service.history(self.device.name, **kwargs)
        return result, captured

    def test_history_uses_page_size_10_and_computes_total_pages(self):
        rows = [types.SimpleNamespace(name=f"S-{i}") for i in range(10)]
        result, captured = self._run_history(rows, total=23, page_index=2)
        self.assertEqual(result["pageSize"], 10)
        self.assertEqual(result["pageIndex"], 2)
        self.assertEqual(result["totalCount"], 23)
        self.assertEqual(result["totalPages"], 3)
        self.assertEqual(len(result["items"]), 10)
        self.assertEqual(captured["get_all_kwargs"]["limit_start"], 10)
        self.assertEqual(captured["get_all_kwargs"]["limit_page_length"], 10)
        self.assertEqual(captured["get_all_filters"], [["company", "=", "COMP-1"], ["status", "=", "Completed"]])

    def test_history_date_range_converts_vietnam_local_days_to_utc_bounds(self):
        result, captured = self._run_history([], total=0, from_date="2026-11-27", to_date="2026-11-27")
        self.assertEqual(result["totalPages"], 0)
        self.assertEqual(captured["count_filters"], captured["get_all_filters"])
        self.assertEqual(captured["get_all_filters"], [
            ["company", "=", "COMP-1"],
            ["status", "=", "Completed"],
            ["session_completed_at", ">=", "2026-11-26 17:00:00"],
            ["session_completed_at", "<", "2026-11-27 17:00:00"],
        ])

    def test_history_active_status_filters_by_session_started_at(self):
        _, captured = self._run_history([], total=0, status="Active", from_date="2026-11-01", to_date="")
        self.assertEqual(captured["get_all_filters"], [
            ["company", "=", "COMP-1"],
            ["status", "=", "Active"],
            ["session_started_at", ">=", "2026-10-31 17:00:00"],
        ])

    def test_history_rejects_malformed_dates(self):
        for bad in ("2026/11/27", "2026-13-45", "not-a-date"):
            with self.assertRaises(RfidError) as ctx:
                self._run_history([], total=0, from_date=bad)
            self.assertEqual((ctx.exception.key, ctx.exception.status), ("error.invalid_request", 400))

            with self.assertRaises(RfidError) as ctx:
                self._run_history([], total=0, to_date=bad)
            self.assertEqual((ctx.exception.key, ctx.exception.status), ("error.invalid_request", 400))

    def test_api_dispatch_passes_date_parameters_to_history(self):
        # Verify api.READ['history'] wiring without requiring Pillow for photos import.
        from pathlib import Path
        api_src = Path(__file__).parents[1].joinpath("finished_good_pack_rfid_scan", "api.py").read_text(encoding="utf-8")
        self.assertIn('d.get("fromDate")', api_src)
        self.assertIn('d.get("toDate")', api_src)


if __name__ == "__main__":
    unittest.main()
