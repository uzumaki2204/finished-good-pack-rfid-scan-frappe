import sys
import types
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import test_reporting  # Initializes the local Frappe test stub.
import frappe

from finished_good_pack_rfid_scan import report_export


class ReportExportTests(unittest.TestCase):
    def setUp(self):
        self.db = types.SimpleNamespace(exists=lambda _doctype, key: not isinstance(key, dict))
        self.user = "reporter@example.com"
        for name, value in dict(db=self.db, session=types.SimpleNamespace(user=self.user),
                                local=types.SimpleNamespace(lang="vi"), get_roles=lambda: ["RFID Report Manager"],
                                PermissionError=PermissionError, DoesNotExistError=LookupError,
                                ValidationError=ValueError).items():
            patcher = patch.object(frappe, name, value, create=True)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_export_request_is_private_and_enqueued_after_commit(self):
        record = types.SimpleNamespace(name="RFID-REPORT-1", status="Queued", insert=MagicMock())
        with patch.object(frappe, "get_doc", return_value=record, create=True) as get_doc, \
             patch.object(frappe, "enqueue", create=True) as enqueue:
            result = report_export.start_export(from_date="2026-12-01", to_date="2026-12-03", company="C1")
        self.assertEqual(result, {"exportId": record.name, "status": "Queued"})
        self.assertEqual(get_doc.call_args.args[0]["requested_by"], self.user)
        self.assertIn('"company": "C1"', get_doc.call_args.args[0]["filters_json"])
        self.assertEqual(enqueue.call_args.kwargs["queue"], "long")
        self.assertTrue(enqueue.call_args.kwargs["enqueue_after_commit"])

    def test_export_requires_scope_and_rejects_another_active_export(self):
        with patch.object(frappe, "throw", side_effect=lambda text, error: (_ for _ in ()).throw(error(text)), create=True):
            with self.assertRaises(ValueError):
                report_export.start_export()
            self.db.exists = lambda *_: True
            with self.assertRaises(ValueError):
                report_export.start_export(from_date="2026-12-01", to_date="2026-12-03")

    def test_busy_worker_marks_second_export_failed(self):
        record = types.SimpleNamespace(status="Queued", error_key="", save=MagicMock())
        with patch.object(frappe, "get_doc", return_value=record, create=True), \
             patch.object(frappe, "db", types.SimpleNamespace(sql=MagicMock(return_value=[[0]])), create=True):
            report_export.run_export("RFID-REPORT-2")
        self.assertEqual((record.status, record.error_key), ("Failed", "report.export_busy"))

    def test_only_requester_can_read_export_status_or_pdf(self):
        deadline = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=1)
        record = types.SimpleNamespace(name="RFID-REPORT-1", requested_by="other@example.com",
                                       expires_at=deadline, status="Ready", file_name="FILE-1")
        with patch.object(frappe, "get_doc", return_value=record, create=True), \
             patch.object(frappe, "throw", side_effect=lambda message, error: (_ for _ in ()).throw(error(message)), create=True):
            with self.assertRaises(PermissionError):
                report_export.export_status(record.name)
            with self.assertRaises(PermissionError):
                report_export.download_export(record.name)

    def test_expired_export_cannot_be_downloaded(self):
        record = types.SimpleNamespace(name="RFID-REPORT-1", requested_by=self.user,
            expires_at=datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=1),
            status="Ready", file_name="FILE-1")
        with patch.object(frappe, "get_doc", return_value=record, create=True), \
             patch.object(frappe, "throw", side_effect=lambda message, error: (_ for _ in ()).throw(error(message)), create=True):
            with self.assertRaises(LookupError):
                report_export.download_export(record.name)

    def test_worker_saves_private_pdf_and_marks_export_ready(self):
        record = types.SimpleNamespace(name="RFID-REPORT-1", status="Queued", filters_json="{}",
            language="vi", file_name="", save=MagicMock())
        writer = types.SimpleNamespace(add_page=MagicMock(), write=lambda output: output.write(b"%PDF-test"))
        pdf_module = types.ModuleType("pypdf")
        pdf_module.PdfWriter = lambda: writer
        pdf_module.PdfReader = lambda _: types.SimpleNamespace(pages=[object()])
        file_manager = types.ModuleType("frappe.utils.file_manager")
        file_manager.save_file = MagicMock(return_value=types.SimpleNamespace(name="FILE-1"))
        utils = types.ModuleType("frappe.utils")
        utils.__path__ = []
        with patch.dict(sys.modules, {"pypdf": pdf_module, "frappe.utils": utils,
                                      "frappe.utils.file_manager": file_manager}), \
             patch.object(frappe, "get_doc", return_value=record, create=True), \
             patch.object(frappe, "db", types.SimpleNamespace(commit=MagicMock(), sql=MagicMock(return_value=[[1]])), create=True), \
             patch.object(report_export, "_pdf_batches", return_value=["<html></html>"]), \
             patch.object(report_export, "_render_pdf", return_value=b"%PDF-chunk"):
            report_export.run_export(record.name)
        self.assertEqual(record.status, "Ready")
        self.assertEqual(record.file_name, "FILE-1")
        self.assertEqual(file_manager.save_file.call_args.kwargs["is_private"], 1)
        self.assertEqual(file_manager.save_file.call_args.args[1], b"%PDF-test")


if __name__ == "__main__":
    unittest.main()
