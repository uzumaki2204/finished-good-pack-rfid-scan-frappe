import sys
import types
import unittest
from datetime import datetime, timezone
from unittest.mock import patch


try:
    import frappe  # noqa: F401
except ImportError:
    frappe_stub = types.ModuleType("frappe")
    frappe_stub.__path__ = []
    sys.modules["frappe"] = frappe_stub
    sys.modules["frappe.model"] = types.ModuleType("frappe.model")
    document_stub = types.ModuleType("frappe.model.document")
    document_stub.bulk_insert = lambda *_args, **_kwargs: None
    sys.modules["frappe.model.document"] = document_stub

from finished_good_pack_rfid_scan import service
from finished_good_pack_rfid_scan.errors import RfidError
from test_plan import fixture


class ServicePolicyTest(unittest.TestCase):
    def setUp(self):
        self.device = types.SimpleNamespace(name="DEVICE-1", company="COMP-1")

    def test_session_plan_version_omits_unchanged_plan_for_new_client(self):
        record = types.SimpleNamespace(name="SESSION-1", device=self.device.name, status="Active",
            total_scanned_count=1, metal_checked_count=0, vehicle_plate_number="", driver_full_name="",
            note="", session_completed_at=None)
        booking = fixture()
        scan = {"bookingId": "B", "finishedGoodPackDetailId": "I",
                "rfid": "TAG", "scannedAtUtc": "2026-12-03T00:00:00Z",
                "isMetalCheck": "Y", "itemCode": "NOT_NEEDED"}
        legacy = {"sessionId": record.name, "purchaseOrders": []}
        with patch.object(service, "approved_device", return_value=self.device), \
             patch.object(service, "_session", return_value=record), \
             patch.object(service, "_load_bookings", return_value=[booking]) as load_bookings, \
             patch.object(service, "_load_scans", return_value=[scan]), \
             patch.object(service, "_card", return_value={"sessionId": record.name}) as card, \
             patch.object(service, "_details", return_value=legacy) as details, \
             patch.object(service.frappe, "db", types.SimpleNamespace(get_all=lambda *_args, **_kwargs: [
                 types.SimpleNamespace(booking_id=booking["bookingId"],
                                       plan_version=booking.get("planVersion", ""))]), create=True):
            first = service.get_session(self.device.name, record.name, "")
            self.assertFalse(first["planUnchanged"])
            self.assertIn("preloadedBookings", first)
            self.assertNotIn("itemCode", first["scannedItems"][0])
            second = service.get_session(self.device.name, record.name, first["planVersion"])
            self.assertTrue(second["planUnchanged"])
            self.assertNotIn("preloadedBookings", second)
            self.assertEqual(second["scannedItems"][0]["rfid"], "TAG")
            load_bookings.assert_called_once()
            card.assert_called_once()
            details.assert_not_called()
            legacy = service.get_session(self.device.name, record.name)
            self.assertIn("purchaseOrders", legacy)

    def test_company_view_allows_active_resume_but_restricts_delete_and_completed(self):
        record = types.SimpleNamespace(name="SESSION-1", company="COMP-1", device="OWNER", status="Active")
        fake_db = types.SimpleNamespace(exists=lambda *_: True, sql=lambda *_: None)
        with patch.object(service, "approved_device", return_value=self.device), \
             patch.object(service.frappe, "db", fake_db, create=True), \
             patch.object(service.frappe, "get_doc", return_value=record, create=True), \
             patch.object(service, "_details", return_value={"sessionId": record.name}), \
             patch.object(service, "_card", return_value={"sessionId": record.name}):
            self.assertFalse(service.get_session(self.device.name, record.name)["readOnly"])
            card = service._view_card(record, self.device)
            self.assertFalse(card["readOnly"])
            self.assertFalse(card["canDelete"])
            with self.assertRaises(RfidError) as error:
                service.delete_session(self.device.name, record.name)
            self.assertEqual(error.exception.status, 403)
            record.status = "Completed"
            self.assertTrue(service.get_session(self.device.name, record.name)["readOnly"])
            actions = [lambda: service.complete(self.device.name, record.name, "", "", "", []),
                lambda: service.sync_scans(self.device.name, record.name, [{}]),
                lambda: service.delete_session(self.device.name, record.name),
                lambda: service.refresh_delta(self.device.name, record.name, "B"),
                lambda: service.rehydrate(self.device.name, record.name)]
            for action in actions:
                with self.assertRaises(RfidError) as error: action()
                self.assertEqual(error.exception.status, 403)
            record.status = "Deleted"
            with self.assertRaises(RfidError): service.get_session(self.device.name, record.name)
            record.status = "Active"; record.company = "OTHER"
            with self.assertRaises(RfidError): service.get_session(self.device.name, record.name)

    def test_start_requires_conflict_confirmation_after_company_lock(self):
        booking = fixture()
        fake_db = types.SimpleNamespace(sql=lambda *_: None)
        with patch.object(service, "approved_device", return_value=self.device), \
             patch.object(service, "preload_booking", return_value=booking), \
             patch.object(service, "preview_conflicts", return_value={"sessions": [{"sessionId": "OTHER"}]}), \
             patch.object(service.frappe, "db", fake_db, create=True):
            with self.assertRaises(RfidError) as error:
                service.start_session(self.device.name, ["B-1"])
        self.assertEqual((error.exception.key, error.exception.status), ("error.session_conflict", 409))

    def test_start_returns_one_offline_plan_after_snapshot_save(self):
        booking = fixture()
        session = types.SimpleNamespace(name="SESSION-1", insert=lambda **_kwargs: None)
        session.insert = lambda **_kwargs: session
        events = []
        with patch.object(service, "approved_device", return_value=self.device), \
             patch.object(service, "preload_booking", return_value=booking), \
             patch.object(service, "preview_conflicts", return_value={"sessions": []}), \
             patch.object(service.frappe, "db", types.SimpleNamespace(sql=lambda *_args: None), create=True), \
             patch.object(service.frappe, "get_doc", return_value=session, create=True), \
             patch.object(service, "_save_snapshot", side_effect=lambda *_args: events.append("saved")), \
             patch.object(service, "_update_counts", side_effect=lambda *_args: events.append("counts")), \
             patch.object(service, "_details", side_effect=lambda *_args, **kwargs: (
                 events.append("response") or {"sessionId": session.name, "preloadedBookings": kwargs["bookings"]})):
            result = service.start_session(self.device.name, ["B-1"])
        self.assertEqual(events, ["saved", "counts", "response"])
        self.assertNotIn("preloadedBookings", result)
        self.assertEqual(result["session"]["preloadedBookings"], [booking])

    def test_session_rejects_other_company(self):
        record = types.SimpleNamespace(name="SESSION-1", company="OTHER-COMPANY", device="DEVICE-1", status="Active")
        fake_db = types.SimpleNamespace(exists=lambda *_: True)
        with patch.object(service.frappe, "db", fake_db, create=True), \
             patch.object(service.frappe, "get_doc", return_value=record, create=True):
            with self.assertRaises(RfidError) as error:
                service._session(record.name, self.device)
        self.assertEqual(error.exception.status, 404)

    def test_completion_rejects_scan_outside_server_snapshot(self):
        record = types.SimpleNamespace(name="SESSION-1", company="COMP-1", device="DEVICE-1", status="Active")
        with patch.object(service, "approved_device", return_value=self.device), \
             patch.object(service, "_session", return_value=record), \
             patch.object(service, "_load_bookings", return_value=[fixture()]), \
             patch.object(service, "_load_scans", return_value=[]):
            with self.assertRaises(RfidError) as error:
                service.complete(self.device.name, record.name, "51A-12345", "Driver", "", [
                    {"bookingId": "B-1", "finishedGoodPackDetailId": "FORGED", "rfid": "RFID-1", "scannedAtUtc": "2026-01-01T00:00:00Z"}
                ])
        self.assertEqual(error.exception.key, "error.scan_not_in_plan")

    def test_background_sync_only_checks_new_batch_and_is_idempotent(self):
        plan = fixture()
        item = plan["items"][0]
        scan = {"bookingId": plan["bookingId"], "finishedGoodPackDetailId": item["finishedGoodPackDetailId"],
                "rfid": item["rfid"], "scannedAtUtc": datetime.now(timezone.utc).isoformat()}
        saved = []
        session = types.SimpleNamespace(name="SESSION-1", status="Active", total_scanned_count=0,
                                        metal_checked_count=0, save=lambda **_: saved.append(True))
        name = service._hash(session.name, scan["bookingId"], scan["finishedGoodPackDetailId"])
        rows = []
        db = types.SimpleNamespace(sql=lambda *_: None, get_all=lambda *_args, **kwargs:
                                   rows if "name" in kwargs["filters"] else [])
        with patch.object(service.frappe, "db", db, create=True), \
             patch.object(service, "_insert_scans") as insert, \
             patch.object(service, "_load_scans", side_effect=AssertionError("Full scan read")):
            first = service._sync_batch(self.device, session, [scan], [plan])
            self.assertEqual(first["syncedCount"], 1)
            self.assertEqual(insert.call_count, 1)
            rows.append(types.SimpleNamespace(name=name, rfid=scan["rfid"]))
            second = service._sync_batch(self.device, session, [scan], [plan])
            self.assertEqual(second["syncedCount"], 1)
            self.assertEqual(insert.call_count, 1)
            self.assertEqual(len(saved), 1)

    def test_background_sync_rejects_existing_rfid_for_another_detail(self):
        plan = fixture()
        item = plan["items"][0]
        scan = {"bookingId": plan["bookingId"], "finishedGoodPackDetailId": item["finishedGoodPackDetailId"],
                "rfid": item["rfid"], "scannedAtUtc": datetime.now(timezone.utc).isoformat()}
        session = types.SimpleNamespace(name="SESSION-1", status="Active", total_scanned_count=0,
                                        metal_checked_count=0)
        db = types.SimpleNamespace(sql=lambda *_: None, get_all=lambda *_args, **kwargs: [] if "name" in kwargs["filters"] else
                                   [types.SimpleNamespace(name="OTHER", normalized_rfid=service.rfid_key(scan["rfid"]))])
        with patch.object(service.frappe, "db", db, create=True), \
             patch.object(service, "_insert_scans") as insert:
            with self.assertRaises(RfidError) as error:
                service._sync_batch(self.device, session, [scan], [plan])
            self.assertEqual(error.exception.key, "error.scan_duplicate")
            insert.assert_not_called()

    def test_compact_completion_uses_stored_scans_without_full_response(self):
        plan = fixture()
        item = plan["items"][0]
        scan = {"bookingId": plan["bookingId"], "finishedGoodPackDetailId": item["finishedGoodPackDetailId"],
                "rfid": item["rfid"], "scannedAtUtc": datetime.now(timezone.utc).isoformat()}
        stored = service.validate_scans([scan], [plan])
        session = types.SimpleNamespace(name="SESSION-1", status="Active", company=self.device.company,
            vehicle_plate_number="", driver_full_name="", note="", session_completed_at=None,
            total_scanned_count=1, metal_checked_count=0, cross_session_duplicate_count=0,
            save=lambda **_: None)
        with patch.object(service, "approved_device", return_value=self.device), \
             patch.object(service, "_session", return_value=session), \
             patch.object(service, "_load_bookings", return_value=[plan]), \
             patch.object(service, "_load_scans", return_value=stored), \
             patch.object(service, "_insert_scans") as insert, \
             patch.object(service, "_details", side_effect=AssertionError("Full response")), \
             patch.object(service.frappe, "db", types.SimpleNamespace(sql=lambda *_: None), create=True):
            result = service.complete(self.device.name, session.name, "51A-12345", "Driver", "", [], compact=True)
            self.assertEqual(result["sessionStatus"], "Completed")
            self.assertEqual(result["totalScannedCount"], 1)
            insert.assert_called_once_with(self.device, session.name, [])

    def test_planned_count_uses_booking_and_detail_identity(self):
        first = fixture()
        second = {**first, "bookingId": "B-SECOND"}
        session = types.SimpleNamespace(save=lambda **_: None)
        service._update_counts(session, [first, second])
        self.assertEqual(session.planned_item_count, 2)

    def test_home_card_counts_boxes_without_loading_rfid_rows(self):
        session = types.SimpleNamespace(name="SESSION-1", status="Completed", company=self.device.company,
            device=self.device.name, vehicle_plate_number="", driver_full_name="", note="",
            session_started_at=None, session_completed_at=None, total_scanned_count=4500,
            metal_checked_count=4500, cross_session_duplicate_count=0, planned_item_count=5000,
            planned_box_count=600)
        calls = []
        def sql(query, params, **_):
            calls.append((query, params))
            return [(540,)]
        db = types.SimpleNamespace(sql=sql, get_value=lambda *_: None)
        with patch.object(service.frappe, "db", db, create=True), \
             patch.object(service, "_load_scans", side_effect=AssertionError("Full RFID read")):
            card = service._card(session, [fixture()])
        self.assertEqual(card["boxScannedCount"], 540)
        self.assertEqual(card["totalScannedCount"], 4500)
        self.assertEqual(len(calls), 1)

    def test_prune_invalid_scans_removes_only_stale_rows_and_updates_counts(self):
        plan = fixture()
        valid_item = plan["items"][0]
        rows = [
            types.SimpleNamespace(name="KEEP", booking_id=plan["bookingId"],
                                  detail_id=valid_item["finishedGoodPackDetailId"],
                                  rfid=valid_item["rfid"], is_metal_check=1),
            types.SimpleNamespace(name="STALE-1", booking_id=plan["bookingId"],
                                  detail_id="OLD-DETAIL", rfid="OLD-RFID", is_metal_check=1),
        ]
        deleted = []
        saved = []
        session = types.SimpleNamespace(name="SESSION-1", status="Active",
                                        total_scanned_count=2, metal_checked_count=2,
                                        save=lambda **_: saved.append(True))
        db = types.SimpleNamespace(
            get_all=lambda *_args, **_kwargs: rows,
            delete=lambda doctype, filters: deleted.append((doctype, filters)),
        )
        with patch.object(service, "approved_device", return_value=self.device), \
             patch.object(service, "_session", return_value=session), \
             patch.object(service, "_load_bookings", return_value=[plan]), \
             patch.object(service.frappe, "db", db, create=True):
            result = service.prune_invalid_scans(self.device.name, session.name)
        self.assertEqual(result, {"removedCount": 1, "totalScannedCount": 1, "metalCheckedCount": 1})
        self.assertEqual(deleted, [(service.SCAN, {"session": "SESSION-1", "name": ["in", ["STALE-1"]]})])
        self.assertEqual(len(saved), 1)


if __name__ == "__main__":
    unittest.main()
