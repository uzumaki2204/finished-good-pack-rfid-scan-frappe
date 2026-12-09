"""Private, asynchronous PDF exports for the RFID Desk report."""

import json
import shutil
import subprocess
from hashlib import sha256
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

import frappe

from finished_good_pack_rfid_scan import reporting, service
from finished_good_pack_rfid_scan.i18n import message

DOCTYPE = "RFID Report Export"
LIFETIME = timedelta(hours=24)


def _record(export_id):
    reporting.authorize()
    if not export_id or not frappe.db.exists(DOCTYPE, export_id):
        frappe.throw(message("report.export_missing"), frappe.DoesNotExistError)
    record = frappe.get_doc(DOCTYPE, export_id)
    if record.requested_by != frappe.session.user:
        frappe.throw(message("report.export_forbidden"), frappe.PermissionError)
    deadline = datetime.fromisoformat(str(record.expires_at))
    if deadline.tzinfo is not None:
        deadline = deadline.astimezone(timezone.utc).replace(tzinfo=None)
    if deadline <= datetime.now(timezone.utc).replace(tzinfo=None):
        frappe.throw(message("report.export_missing"), frappe.DoesNotExistError)
    return record


@frappe.whitelist(methods=["POST"])
def start_export(session_id=None, from_date=None, to_date=None, company=None, device=None,
                 status=None, booking=None, po=None, box=None, item=None, market=None,
                 color=None, size=None, metal=None):
    reporting.authorize()
    reporting.require_export_scope(session_id, from_date=from_date, to_date=to_date, booking=booking, po=po)
    if frappe.db.exists(DOCTYPE, {"status": ["in", ["Queued", "Running"]],
                                 "creation": [">", datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=2)]}):
        frappe.throw(message("report.export_busy"), frappe.ValidationError)
    filters = {key: value for key, value in locals().copy().items() if value not in (None, "")}
    if session_id:
        reporting.session_record(session_id)
        reporting.detail_where(session_id, filters)
    else:
        reporting.where_clause(filters)
        filters = {key: value for key, value in filters.items()
                   if key in ("from_date", "to_date", "company", "device", "status", "booking", "po")}
    language = str(getattr(frappe.local, "lang", "vi") or "vi").split("-")[0]
    if language not in ("vi", "en"):
        language = "vi"
    record = frappe.get_doc({"doctype": DOCTYPE, "requested_by": frappe.session.user,
        "language": language,
        "status": "Queued", "filters_json": json.dumps(filters, ensure_ascii=False),
        "expires_at": (datetime.now(timezone.utc) + LIFETIME).replace(tzinfo=None)})
    record.insert(ignore_permissions=True)
    frappe.enqueue("finished_good_pack_rfid_scan.report_export.run_export", queue="long",
                   timeout=3600, enqueue_after_commit=True, export_id=record.name)
    return {"exportId": record.name, "status": record.status}


@frappe.whitelist(methods=["GET"])
def export_status(export_id):
    record = _record(export_id)
    return {"exportId": record.name, "status": record.status,
            "error": message(record.error_key) if record.status == "Failed" and record.error_key else None,
            "downloadUrl": "/api/method/finished_good_pack_rfid_scan.report_export.download_export?export_id=" + record.name
                           if record.status == "Ready" else None}


@frappe.whitelist(methods=["GET"])
def download_export(export_id):
    record = _record(export_id)
    if record.status != "Ready" or not record.file_name:
        frappe.throw(message("report.export_not_ready"), frappe.ValidationError)
    file = frappe.get_doc("File", record.file_name)
    if not file.is_private or file.attached_to_doctype != DOCTYPE or file.attached_to_name != record.name:
        frappe.throw(message("report.export_missing"), frappe.DoesNotExistError)
    from werkzeug.wrappers import Response

    return Response(file.get_content(), mimetype="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="rfid-report-{record.name}.pdf"',
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


def _pdf_batches(filters, language="vi"):
    from finished_good_pack_rfid_scan.report_print import render

    reporting.require_export_scope(filters.get("session_id"), **{key: value for key, value in filters.items()
                                                                   if key != "session_id"})

    if filters.get("session_id"):
        record = frappe.get_doc(service.SESSION, filters["session_id"])
        if record.status not in ("Active", "Completed"):
            raise ValueError(message("report.session_missing", lang=language))
        summary = reporting.summaries([record])[0]
        detail_filters = {key: filters.get(key) for key in reporting.DETAIL_FILTERS}
        offset = 0
        while True:
            rows = reporting.scan_items(record.name, offset, 500, detail_filters)
            if not rows and offset:
                break
            yield render(rows, session=summary, lang=language, inline_css=True)
            if len(rows) < 500:
                break
            offset += 500
    else:
        where, args = reporting.where_clause(filters)
        offset = 0
        while True:
            params = {**args, "limit": 50, "offset": offset}
            records = frappe.db.sql(f"SELECT s.* FROM `tabRFID Scan Session` s WHERE {where} "
                                    "ORDER BY s.session_started_at DESC, s.name DESC LIMIT %(limit)s OFFSET %(offset)s",
                                    params, as_dict=True)
            if not records and offset:
                break
            yield render(reporting.summaries(records), filters=filters, lang=language, inline_css=True)
            if len(records) < 50:
                break
            offset += 50


def _render_pdf(html, language="vi"):
    configured = frappe.conf.get("rfid_pdf_chromium")
    bench_binary = Path(frappe.get_site_path()).resolve().parents[1] / "chromium" / "chrome-linux" / "headless_shell"
    binary = next((str(path) for path in (
        configured, shutil.which("chrome-headless-shell"), shutil.which("chromium"), bench_binary
    ) if path and Path(path).is_file()), None)
    if not binary:
        raise RuntimeError(message("report.pdf_engine_missing", lang=language))
    with TemporaryDirectory(prefix="rfid-report-") as directory:
        source = Path(directory) / "report.html"
        target = Path(directory) / "report.pdf"
        source.write_text(html, encoding="utf-8")
        subprocess.run([binary, "--no-sandbox", "--disable-gpu", "--disable-javascript",
                        "--disable-background-networking", "--no-pdf-header-footer",
                        "--user-data-dir=" + str(Path(directory) / "profile"),
                        "--print-to-pdf=" + str(target), source.as_uri()],
                       check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180)
        return target.read_bytes()


def run_export(export_id):
    record = frappe.get_doc(DOCTYPE, export_id)
    if record.status != "Queued":
        return
    site = str(getattr(frappe.local, "site", "") or "default")
    lock_name = "rfid-export-" + sha256(site.encode("utf-8")).hexdigest()[:32]
    if not frappe.db.sql("SELECT GET_LOCK(%s, 0)", (lock_name,))[0][0]:
        record.status = "Failed"
        record.error_key = "report.export_busy"
        record.save(ignore_permissions=True)
        return
    try:
        record.status = "Running"
        record.save(ignore_permissions=True)
        frappe.db.commit()
        try:
            from pypdf import PdfReader, PdfWriter
        except ImportError:
            from PyPDF2 import PdfReader, PdfWriter
        from frappe.utils.file_manager import save_file

        writer = PdfWriter()
        for html in _pdf_batches(json.loads(record.filters_json), record.language or "vi"):
            for page in PdfReader(BytesIO(_render_pdf(html, record.language or "vi"))).pages:
                writer.add_page(page)
        output = BytesIO()
        writer.write(output)
        file = save_file(f"rfid-report-{record.name}.pdf", output.getvalue(), DOCTYPE, record.name,
                         is_private=1)
        record.file_name = file.name
        record.status = "Ready"
        record.save(ignore_permissions=True)
    except Exception:
        record.status = "Failed"
        record.error_key = "report.export_failed"
        record.save(ignore_permissions=True)
        frappe.log_error(frappe.get_traceback(), title=message("report.export_failed"))
    finally:
        frappe.db.sql("SELECT RELEASE_LOCK(%s)", (lock_name,))


def cleanup_expired():
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    stale = now - timedelta(hours=2)
    for row in frappe.get_all(DOCTYPE, filters={"status": ["in", ["Queued", "Running"]],
                                                  "creation": ["<", stale]},
                              fields=["name"], limit_page_length=0):
        frappe.db.set_value(DOCTYPE, row.name, {"status": "Failed", "error_key": "report.export_failed"})
    for row in frappe.get_all(DOCTYPE, filters={"expires_at": ["<", now]},
                              fields=["name", "file_name"], limit_page_length=0):
        if row.file_name:
            frappe.delete_doc("File", row.file_name, ignore_permissions=True, force=True)
        frappe.delete_doc(DOCTYPE, row.name, ignore_permissions=True, force=True)
