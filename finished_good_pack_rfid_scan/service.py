"""Frappe-owned RFID sessions and frozen ERP booking plans."""

import hashlib
import json
import time as monotonic_time
import uuid
from collections import defaultdict
from datetime import datetime, time, timedelta, timezone

import frappe
from frappe.model.document import bulk_insert as frappe_bulk_insert

from finished_good_pack_rfid_scan.access import approved_device, device_data
from finished_good_pack_rfid_scan.errors import RfidError
from finished_good_pack_rfid_scan.i18n import message
from finished_good_pack_rfid_scan.plan import (
    booking_delta,
    key,
    rfid_key,
    snapshot_version,
    text,
    validate_scans,
)
from finished_good_pack_rfid_scan.sql_source import preload_booking
from finished_good_pack_rfid_scan import scan_storage
from finished_good_pack_rfid_scan import start_metrics


SESSION = "RFID Scan Session"
SNAPSHOT = "RFID Booking Snapshot"
SCAN = "RFID Scan Detail"
VN = timezone(timedelta(hours=7))


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def _utc_db():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")


def _iso(value):
    if not value:
        return None
    if isinstance(value, datetime):
        return value.isoformat() + ("Z" if value.tzinfo is None else "")
    return str(value).replace(" ", "T") + ("Z" if "+" not in str(value) and not str(value).endswith("Z") else "")


def _hash(*parts):
    return hashlib.sha256("\x1f".join(map(text, parts)).encode("utf-8")).hexdigest()


def _booking_ids(values):
    if not isinstance(values, list) or len(values) > 100:
        raise RfidError("error.bookings_required")
    seen = set()
    output = []
    for value in values:
        if not isinstance(value, str) or len(value) > 100:
            raise RfidError("error.invalid_request")
        booking_id = text(value)
        if booking_id and booking_id.casefold() not in seen:
            seen.add(booking_id.casefold())
            output.append(booking_id)
    if not output:
        raise RfidError("error.bookings_required")
    return output


def _session(session_id, device, lock=False, read_only=False, owner_only=False):
    if not isinstance(session_id, str) or not session_id:
        raise RfidError("error.session_missing", 404)
    if lock:
        frappe.db.sql("SELECT name FROM `tabRFID Scan Session` WHERE name=%s FOR UPDATE", (session_id,))
    if not frappe.db.exists(SESSION, session_id):
        raise RfidError("error.session_missing", 404)
    record = frappe.get_doc(SESSION, session_id)
    if record.company != device.company or record.status == "Deleted":
        raise RfidError("error.session_missing", 404)
    if owner_only and record.device != device.name:
        raise RfidError("error.device_session", 403)
    if not read_only and record.status != "Active" and record.device != device.name:
        raise RfidError("error.device_session", 403)
    return record


def _is_read_only(session, device):
    return session.status != "Active" and session.device != device.name


def _load_bookings(session_id):
    rows = frappe.db.get_all(SNAPSHOT, filters={"session": session_id}, fields=["payload"], order_by="creation asc")
    return [json.loads(row.payload) for row in rows]


def _load_scans(session_id):
    rows = frappe.db.get_all(SCAN, filters={"session": session_id}, fields=scan_storage.READ_FIELDS, order_by="scanned_at asc")
    return [scan_storage.decode_scan(row) for row in rows]


def _save_snapshot(session, booking, backfill_only=False):
    if booking.get("companyId") != session.company or not booking.get("bookingId"):
        raise RfidError("error.plan_invalid")
    identity = _hash(session.name, key(booking["bookingId"]))
    existing = frappe.db.exists(SNAPSHOT, identity)
    if existing and backfill_only:
        return
    payload = dict(booking)
    payload["planVersion"] = payload.get("planVersion") or snapshot_version(payload)
    if existing:
        record = frappe.get_doc(SNAPSHOT, identity)
        record.payload = _json(payload)
        record.plan_version = payload["planVersion"]
        record.captured_at = _utc_db()
        record.save(ignore_permissions=True)
    else:
        frappe.get_doc({
            "doctype": SNAPSHOT,
            "snapshot_key": identity,
            "session": session.name,
            "company": session.company,
            "booking_id": payload["bookingId"],
            "plan_version": payload["planVersion"],
            "captured_at": _utc_db(),
            "payload": _json(payload),
        }).insert(ignore_permissions=True)


def _update_counts(session, bookings):
    session.booking_ids_json = _json([booking["bookingId"] for booking in bookings])
    session.planned_item_count = len({
        (booking["bookingId"], item["finishedGoodPackDetailId"])
        for booking in bookings for item in booking.get("items", [])
        if item.get("finishedGoodPackDetailId")
    })
    session.planned_box_count = sum(int(booking.get("plannedBoxCount") or 0) for booking in bookings)
    session.save(ignore_permissions=True)


def _card(session, bookings=None, scans=None):
    bookings = bookings if bookings is not None else _load_bookings(session.name)
    planned_boxes = sum(int(booking.get("plannedBoxCount") or 0) for booking in bookings) if bookings else int(session.planned_box_count or 0)
    history_orders = {order for booking in bookings for order in booking.get("orderNos", [])}
    if scans is None:
        # Cards need counts only; decoding every saved RFID makes the home screen slow.
        scanned_boxes = frappe.db.sql("""SELECT COUNT(*) FROM (
            SELECT 1 FROM `tabRFID Scan Detail` WHERE session=%s
              AND disp_pack_num IS NOT NULL AND disp_pack_num != ''
            GROUP BY booking_id, order_no, do_no, disp_pack_num
        ) AS scanned_boxes""", (session.name,))[0][0]
        if not history_orders:
            history_orders = {row.order_no for row in frappe.db.sql(
                "SELECT DISTINCT order_no FROM `tabRFID Scan Detail` WHERE session=%s AND order_no IS NOT NULL AND order_no != ''",
                (session.name,), as_dict=True)}
    else:
        history_orders = history_orders or {scan.get("orderNo") for scan in scans if scan.get("orderNo")}
        scanned_boxes = len({
            (scan.get("bookingId"), scan.get("orderNo"), scan.get("doNo"), scan.get("dispPackNum"))
            for scan in scans if scan.get("dispPackNum")
        })
    warnings = [warning for booking in bookings for warning in booking.get("planningWarnings", [])]
    return {
        "sessionId": session.name,
        "sessionStatus": session.status,
        "companyId": session.company,
        "companyName": frappe.db.get_value("Company", session.company, "company_name") or session.company,
        "deviceActivationId": session.device,
        "deviceId": session.device,
        "deviceName": frappe.db.get_value("Factory Device", session.device, "device_name") or session.device,
        "vehiclePlateNumber": session.vehicle_plate_number or "",
        "driverFullName": session.driver_full_name or "",
        "note": session.note or "",
        "sessionStartedAtUtc": _iso(session.session_started_at),
        "sessionCompletedAtUtc": _iso(session.session_completed_at),
        "totalScannedCount": int(session.total_scanned_count or 0),
        "metalCheckedCount": int(session.metal_checked_count or 0),
        "crossSessionDuplicateCount": int(session.cross_session_duplicate_count or 0),
        "plannedItemCount": len({
            (booking["bookingId"], item["finishedGoodPackDetailId"])
            for booking in bookings for item in booking.get("items", [])
            if item.get("finishedGoodPackDetailId")
        }) if bookings else int(session.planned_item_count or 0),
        "plannedBoxCount": planned_boxes,
        "mappedPlannedBoxCount": sum(int(booking.get("mappedBoxCount") or 0) for booking in bookings),
        "unmappedPlannedBoxCount": sum(int(booking.get("unmappedBoxCount") or 0) for booking in bookings),
        "boxScannedCount": scanned_boxes,
        "boxTotalCount": planned_boxes,
        "hasPlanningMismatch": bool(warnings),
        "planningWarnings": warnings,
        "bookingIds": [booking["bookingId"] for booking in bookings] or json.loads(session.booking_ids_json or "[]"),
        "orderNos": sorted(history_orders),
        "purchaseOrderCount": len(history_orders),
        "requiresOnlineCompletion": session.status == "Active",
        "completionWarnings": [],
    }


def _details(session, bookings=None, scans=None):
    bookings = bookings if bookings is not None else _load_bookings(session.name)
    scans = scans if scans is not None else _load_scans(session.name)
    result = _card(session, bookings, scans)
    scan_ids = {(scan["bookingId"], scan["finishedGoodPackDetailId"]) for scan in scans}
    purchase_orders = defaultdict(lambda: {"plannedItemCount": 0, "scannedItemCount": 0, "boxes": set()})
    items = defaultdict(lambda: {"plannedItemCount": 0, "scannedItemCount": 0})
    boxes = defaultdict(lambda: {"plannedItemCount": 0, "scannedItemCount": 0, "metalCheckedCount": 0, "detailIds": []})
    for booking in bookings:
        for item in booking.get("items", []):
            item_id = item["finishedGoodPackDetailId"]
            found = (booking["bookingId"], item_id) in scan_ids
            order_key = (booking["bookingId"], item.get("orderNo", ""))
            po = purchase_orders[order_key]
            po["plannedItemCount"] += 1
            po["scannedItemCount"] += int(found)
            po["boxes"].add((item.get("doNo", ""), item.get("dispPackNum", "")))
            item_key = (booking["bookingId"], item.get("orderNo", ""), item.get("itemCode", ""), item.get("colorCode", ""), item.get("sizeCode", ""))
            item_row = items[item_key]
            item_row["plannedItemCount"] += 1
            item_row["scannedItemCount"] += int(found)
            box_key = (booking["bookingId"], item.get("orderNo", ""), item.get("doNo", ""), item.get("dispPackNum", ""))
            box = boxes[box_key]
            box["plannedItemCount"] += 1
            box["scannedItemCount"] += int(found)
            box["metalCheckedCount"] += int(found and _metal(item.get("isMetalCheck")))
            box["detailIds"].append(item_id)
    result["purchaseOrders"] = [
        {"bookingId": booking_id, "orderNo": order_no,
         "plannedItemCount": row["plannedItemCount"], "scannedItemCount": row["scannedItemCount"],
         "boxCount": len(row["boxes"])}
        for (booking_id, order_no), row in sorted(purchase_orders.items())
    ]
    result["items"] = [
        {"bookingId": booking_id, "orderNo": order_no, "itemCode": item_code,
         "colorCode": color_code, "sizeCode": size_code, **row}
        for (booking_id, order_no, item_code, color_code, size_code), row in sorted(items.items())
    ]
    result["boxes"] = [
        {"bookingId": booking_id, "orderNo": order_no, "doNo": do_no, "dispPackNum": box_no,
         "plannedItemCount": row["plannedItemCount"], "scannedItemCount": row["scannedItemCount"],
         "metalCheckedCount": row["metalCheckedCount"],
         "isCompleted": row["plannedItemCount"] == row["scannedItemCount"],
         "hasMissingMetalCheck": row["metalCheckedCount"] < row["scannedItemCount"],
         "finishedGoodPackDetailIds": row["detailIds"]}
        for (booking_id, order_no, do_no, box_no), row in sorted(boxes.items())
    ]
    result["scannedItems"] = scans
    result["preloadedBookings"] = bookings
    return result


def _metal(value):
    return key(value) in ("1", "TRUE", "YES", "Y", "PASS", "ĐÃ RÀ KIM")


def device_check(device_id):
    return device_data(approved_device(device_id))


def preview_conflicts(device_id, booking_ids):
    device = approved_device(device_id)
    requested = _booking_ids(booking_ids)
    wanted = {key(value) for value in requested}
    sessions = frappe.db.get_all(SESSION, filters={"company": device.company, "status": "Active"}, fields=["name"], order_by="session_started_at desc")
    conflicts = []
    for row in sessions:
        session = frappe.get_doc(SESSION, row.name)
        matching = [value for value in json.loads(session.booking_ids_json or "[]") if key(value) in wanted]
        if matching:
            conflicts.append({
                "session": _card(session), "matchingBookingIds": matching,
                "canResumeOnCurrentDevice": True,
                "resumeBlockedReason": "",
            })
    return {"requestedBookingIds": requested, "sessions": conflicts}


def start_session(device_id, booking_ids, vehicle="", driver="", confirm_conflicts=False):
    metrics = start_metrics.current()
    started = monotonic_time.perf_counter()
    device = approved_device(device_id)
    requested = _booking_ids(booking_ids)
    if metrics:
        metrics.add("authorize_ms", start_metrics.elapsed(started))
    preloaded = []
    seen = set()
    started = monotonic_time.perf_counter()
    for booking_id in requested:
        booking = preload_booking(device.company, booking_id)
        if key(booking["bookingId"]) not in seen:
            seen.add(key(booking["bookingId"]))
            preloaded.append(booking)
    if metrics:
        metrics.add("preload_ms", start_metrics.elapsed(started))
        metrics.count("bookings", len(preloaded))
        metrics.count("rfids", sum(len(row.get("items", [])) for row in preloaded))
    started = monotonic_time.perf_counter()
    frappe.db.sql("SELECT name FROM `tabCompany` WHERE name=%s FOR UPDATE", (device.company,))
    conflicts = preview_conflicts(device_id, [row["bookingId"] for row in preloaded])["sessions"]
    if conflicts and not confirm_conflicts:
        raise RfidError("error.session_conflict", 409)
    if metrics:
        metrics.add("conflict_ms", start_metrics.elapsed(started))
    started = monotonic_time.perf_counter()
    session_id = str(uuid.uuid4())
    session = frappe.get_doc({
        "doctype": SESSION, "session_id": session_id,
        "company": device.company, "device": device.name, "status": "Active",
        "vehicle_plate_number": text(vehicle)[:100], "driver_full_name": text(driver)[:140],
        "session_started_at": _utc_db(), "booking_ids_json": _json([row["bookingId"] for row in preloaded]),
        "planned_item_count": 0, "planned_box_count": 0,
    }).insert(ignore_permissions=True)
    if metrics:
        metrics.add("session_insert_ms", start_metrics.elapsed(started))
    started = monotonic_time.perf_counter()
    for booking in preloaded:
        _save_snapshot(session, booking)
    if metrics:
        metrics.add("snapshot_save_ms", start_metrics.elapsed(started))
    started = monotonic_time.perf_counter()
    _update_counts(session, preloaded)
    if metrics:
        metrics.add("session_counts_ms", start_metrics.elapsed(started))
    started = monotonic_time.perf_counter()
    result = {"session": _details(session, bookings=preloaded, scans=[])}
    if metrics:
        metrics.add("response_build_ms", start_metrics.elapsed(started))
    return result


def create_session(device_id, vehicle="", driver=""):
    device = approved_device(device_id)
    session_id = str(uuid.uuid4())
    session = frappe.get_doc({
        "doctype": SESSION, "session_id": session_id,
        "company": device.company, "device": device.name, "status": "Active",
        "vehicle_plate_number": text(vehicle)[:100], "driver_full_name": text(driver)[:140],
        "session_started_at": _utc_db(), "booking_ids_json": "[]",
    }).insert(ignore_permissions=True)
    return _details(session)


def _view_card(session, device):
    return {**_card(session), "readOnly": _is_read_only(session, device), "canDelete": session.device == device.name}


def active_sessions(device_id):
    device = approved_device(device_id)
    rows = frappe.db.get_all(SESSION, filters={"company": device.company, "status": "Active"}, fields=["name"], order_by="session_started_at desc")
    return [_view_card(frappe.get_doc(SESSION, row.name), device) for row in rows]


def _history_date_bound(value, end_of_day=False):
    if value is None or value == "":
        return None
    try:
        day = datetime.strptime(str(value).strip(), "%Y-%m-%d").date()
    except (ValueError, TypeError) as error:
        raise RfidError("error.invalid_request", 400) from error
    if end_of_day:
        day += timedelta(days=1)
    # Match reporting's Vietnam local calendar day against UTC DB timestamps.
    return datetime.combine(day, time.min, VN).astimezone(timezone.utc).replace(tzinfo=None).strftime("%Y-%m-%d %H:%M:%S")


def history(device_id, status="Completed", page_index=1, from_date=None, to_date=None):
    device = approved_device(device_id)
    page_size = 10
    page_index = max(1, int(page_index or 1))
    resolved_status = status if status in ("Active", "Completed") else "Completed"
    date_field = "session_started_at" if resolved_status == "Active" else "session_completed_at"
    filter_list = [
        ["company", "=", device.company],
        ["status", "=", resolved_status],
    ]
    start_utc = _history_date_bound(from_date)
    if start_utc:
        filter_list.append([date_field, ">=", start_utc])
    end_utc = _history_date_bound(to_date, end_of_day=True)
    if end_utc:
        filter_list.append([date_field, "<", end_utc])
    total = frappe.db.count(SESSION, filters=filter_list)
    rows = frappe.db.get_all(SESSION, filters=filter_list, fields=["name"],
                             order_by="session_completed_at desc, session_started_at desc",
                             limit_start=(page_index - 1) * page_size, limit_page_length=page_size)
    return {"items": [_view_card(frappe.get_doc(SESSION, row.name), device) for row in rows],
            "totalCount": total, "pageIndex": page_index, "pageSize": page_size,
            "totalPages": (total + page_size - 1) // page_size}


def get_session(device_id, session_id, known_plan_version=None):
    device = approved_device(device_id)
    session = _session(session_id, device, read_only=True)
    read_only = _is_read_only(session, device)
    if known_plan_version is None:
        return {**_details(session), "readOnly": read_only}
    if known_plan_version:
        versions = frappe.db.get_all(SNAPSHOT, filters={"session": session.name},
                                     fields=["booking_id", "plan_version"], order_by="creation asc")
        version = _hash(_json(sorted((row.booking_id, row.plan_version or "") for row in versions)))
        if version == known_plan_version:
            scans = _load_scans(session.name)
            return {
                "sessionId": session.name, "sessionStatus": session.status,
                "readOnly": read_only, "planVersion": version,
                "planUnchanged": True,
                "scannedItems": [{field: scan.get(field) for field in (
                    "bookingId", "finishedGoodPackDetailId", "rfid", "scannedAtUtc", "isMetalCheck"
                )} for scan in scans],
                "totalScannedCount": int(session.total_scanned_count or 0),
                "metalCheckedCount": int(session.metal_checked_count or 0),
                "vehiclePlateNumber": session.vehicle_plate_number or "",
                "driverFullName": session.driver_full_name or "",
                "note": session.note or "",
                "sessionCompletedAtUtc": _iso(session.session_completed_at),
            }
    bookings = _load_bookings(session.name)
    scans = _load_scans(session.name)
    result = {**_card(session, bookings, scans), "readOnly": read_only}
    version = _hash(_json(sorted(
        (booking["bookingId"], booking.get("planVersion", ""))
        for booking in bookings
    )))
    unchanged = bool(known_plan_version) and known_plan_version == version
    result["planVersion"] = version
    result["planUnchanged"] = unchanged
    result["scannedItems"] = [{field: scan.get(field) for field in (
        "bookingId", "finishedGoodPackDetailId", "rfid", "scannedAtUtc", "isMetalCheck"
    )} for scan in scans]
    if not unchanged:
        result["preloadedBookings"] = bookings
    return result


def preload(device_id, booking_id, session_id=None):
    device = approved_device(device_id)
    session = _session(session_id, device, lock=True) if session_id else None
    if session and session.status != "Active":
        raise RfidError("error.session_inactive")
    booking = preload_booking(device.company, booking_id)
    if session:
        _save_snapshot(session, booking)
        _update_counts(session, _load_bookings(session.name))
    return booking


def refresh_delta(device_id, session_id, booking_id):
    device = approved_device(device_id)
    session = _session(session_id, device, lock=True)
    if session.status != "Active":
        raise RfidError("error.session_inactive")
    current = _load_bookings(session_id)
    old = next((row for row in current if key(row["bookingId"]) == key(booking_id)
                or key(row.get("displayBookingId")) == key(booking_id)), None)
    if not old:
        raise RfidError("error.booking_not_in_session")
    booking = preload_booking(device.company, old["bookingId"])
    delta = booking_delta(old, booking)
    _save_snapshot(session, booking)
    bookings = _load_bookings(session.name)
    _update_counts(session, bookings)
    _prune_stale_scans(session, bookings)
    return {"sessionId": session_id, "bookingId": booking["bookingId"],
            "displayBookingId": booking["displayBookingId"], **delta,
            "booking": booking, "session": _details(session)}


def refresh_optimized(device_id, session_id, booking_id, mode="light", client_version=None):
    from finished_good_pack_rfid_scan.sql_source import refresh_booking

    if mode not in ("light", "full"):
        raise RfidError("error.invalid_request")
    device = approved_device(device_id)
    session = _session(session_id, device)
    if session.status != "Active":
        raise RfidError("error.session_inactive")
    old = next((b for b in _load_bookings(session_id) if key(b["bookingId"]) == key(booking_id)), None)
    if not old:
        raise RfidError("error.booking_not_in_session")
    old_version = snapshot_version(old)
    # Slow network reads must not hold the session row lock.
    booking, check = refresh_booking(device.company, old["bookingId"], full=mode == "full", previous=old)
    device = approved_device(device_id)
    rows = frappe.db.sql("SELECT * FROM `tabRFID Scan Session` WHERE name=%s FOR UPDATE", (session_id,), as_dict=True)
    if not rows or rows[0].company != device.company:
        raise RfidError("error.device_session", 403)
    if rows[0].status != "Active":
        raise RfidError("error.session_inactive")
    snapshots = frappe.db.sql("SELECT payload FROM `tabRFID Booking Snapshot` WHERE session=%s ORDER BY name FOR UPDATE", (session_id,), as_dict=True)
    current = [json.loads(row.payload) for row in snapshots]
    latest = next((b for b in current if b["bookingId"] == old["bookingId"]), None)
    if not latest or snapshot_version(latest) != old_version:
        return {"stale": True, "hasChanges": False}
    version = snapshot_version(booking)
    changed = version != old_version
    booking["planVersion"] = version
    if changed:
        session = frappe.get_doc({"doctype": SESSION, **dict(rows[0])})
        _save_snapshot(session, booking)
        current = [booking if b["bookingId"] == booking["bookingId"] else b for b in current]
        _update_counts(session, current)
        pruned = _prune_stale_scans(session, current)
    else:
        pruned = None
    result = {"bookingId": booking["bookingId"], "baseVersion": client_version,
              "planVersion": version, "hasChanges": changed, **check}
    if pruned and pruned["removedCount"]:
        result["prunedCount"] = pruned["removedCount"]
        result["totalScannedCount"] = pruned["totalScannedCount"]
        result["metalCheckedCount"] = pruned["metalCheckedCount"]
    if client_version not in (old.get("planVersion"), old_version):
        result["booking"] = booking
    elif changed:
        before = {i["finishedGoodPackDetailId"]: i for i in old.get("items", [])}
        after = {i["finishedGoodPackDetailId"]: i for i in booking.get("items", [])}
        result["patch"] = {
            "metadata": {k: v for k, v in booking.items() if k != "items"},
            "upsert": [v for k, v in after.items() if k not in before or before[k] != v],
            "remove": sorted(set(before) - set(after)),
        }
    return result


def rehydrate(device_id, session_id):
    device = approved_device(device_id)
    session = _session(session_id, device, lock=True)
    if session.status != "Active":
        raise RfidError("error.session_inactive")
    bookings = _load_bookings(session_id)
    if not bookings:
        ids = json.loads(session.booking_ids_json or "[]")
        if not ids:
            raise RfidError("error.rehydrate_invalid")
        bookings = [preload_booking(device.company, booking_id) for booking_id in ids]
        for booking in bookings:
            _save_snapshot(session, booking)
        _update_counts(session, bookings)
    return {"sessionId": session_id, "session": _details(session), "bookingCount": len(bookings),
            "plannedItemCount": sum(len(row.get("items", [])) for row in bookings),
            "plannedBoxCount": sum(int(row.get("plannedBoxCount") or 0) for row in bookings)}


def _scan_record(device, session_id, scan):
    record = {
        "doctype": SCAN, "scan_key": _hash(session_id, scan["bookingId"], scan["finishedGoodPackDetailId"]),
        "session": session_id, "company": device.company, "device": device.name,
        "detail_id": scan["finishedGoodPackDetailId"], "rfid": scan["rfid"],
        "normalized_rfid": rfid_key(scan["rfid"]),
        "scanned_at": datetime.fromisoformat(scan["scannedAtUtc"]).strftime("%Y-%m-%d %H:%M:%S.%f"),
        "booking_id": scan["bookingId"], "order_no": scan.get("orderNo", ""),
        "do_no": scan.get("doNo", ""), "item_code": scan.get("itemCode", ""),
        "disp_pack_num": scan.get("dispPackNum", ""),
        "is_metal_check": int(_metal(scan.get("isMetalCheck"))),
    }
    try:
        record.update(scan_storage.new_scan_fields(scan, record))
    except (ValueError, TypeError, OverflowError) as error:
        raise RfidError("error.scan_storage", reason=str(error)) from error
    return record


def _insert_scans(device, session_id, scans):
    saved = {}
    documents = []
    for scan in scans:
        record = _scan_record(device, session_id, scan)
        record["name"] = record["scan_key"]
        name = record["name"]
        documents.append(frappe.get_doc(record))
        if record.get("storage_version") == 1:
            saved[name] = scan
    if documents:
        # API inputs have passed plan, ownership, and duplicate validation.
        # Frappe's bulk helper writes these prepared documents without per-row hooks.
        frappe_bulk_insert(SCAN, documents, chunk_size=500)
    if saved:
        rows = frappe.db.get_all(SCAN, filters={"name": ["in", list(saved)]},
                                 fields=["name", *scan_storage.READ_FIELDS], limit_page_length=0)
        if len(rows) != len(saved):
            raise RfidError("error.scan_storage", reason="Persisted row count mismatch")
        for row in rows:
            try:
                if scan_storage.dump(scan_storage.decode_scan(row)) != scan_storage.dump(saved[row.name]):
                    raise ValueError("Persisted value mismatch")
            except (ValueError, TypeError, KeyError) as error:
                raise RfidError("error.scan_storage", reason=str(error)) from error


def _sync_batch(device, session, scans, bookings):
    resolved = validate_scans(scans, bookings)
    names = [_hash(session.name, scan["bookingId"], scan["finishedGoodPackDetailId"]) for scan in resolved]
    stored_rows = frappe.db.get_all(SCAN, filters={"name": ["in", names]},
                                    fields=["name", "rfid"], limit_page_length=0)
    stored = {row.name: row for row in stored_rows}
    for scan, name in zip(resolved, names):
        if name in stored and rfid_key(stored[name].rfid) != rfid_key(scan["rfid"]):
            raise RfidError("error.scan_duplicate")
    new = [scan for scan, name in zip(resolved, names) if name not in stored]
    if new:
        rfids = [rfid_key(scan["rfid"]) for scan in new]
        rows = frappe.db.get_all(SCAN, filters={"session": session.name,
            "normalized_rfid": ["in", rfids]}, fields=["name", "normalized_rfid"], limit_page_length=0)
        if any(row.name not in names for row in rows):
            raise RfidError("error.scan_duplicate")
        _insert_scans(device, session.name, new)
        session.total_scanned_count = int(session.total_scanned_count or 0) + len(new)
        session.metal_checked_count = int(session.metal_checked_count or 0) + sum(
            _metal(scan.get("isMetalCheck")) for scan in new)
        session.save(ignore_permissions=True)
    return {"sessionId": session.name, "syncedCount": int(session.total_scanned_count or 0)}


def _compact_completed(session):
    return {"sessionId": session.name, "sessionStatus": "Completed",
            "sessionCompletedAtUtc": _iso(session.session_completed_at),
            "vehiclePlateNumber": session.vehicle_plate_number or "",
            "driverFullName": session.driver_full_name or "", "note": session.note or "",
            "totalScannedCount": int(session.total_scanned_count or 0),
            "metalCheckedCount": int(session.metal_checked_count or 0),
            "crossSessionDuplicateCount": int(session.cross_session_duplicate_count or 0)}


def complete(device_id, session_id, vehicle, driver, note, scans, _finalize=True, compact=False):
    device = approved_device(device_id)
    session = _session(session_id, device, lock=True)
    if session.status == "Completed":
        if not _finalize:
            raise RfidError("error.session_inactive")
        return _compact_completed(session) if compact else _details(session)
    if session.status != "Active":
        raise RfidError("error.session_inactive")
    if _finalize and (not text(vehicle) or not text(driver)):
        raise RfidError("error.session_header")
    bookings = _load_bookings(session_id)
    if not bookings:
        raise RfidError("error.plan_missing")
    if not isinstance(scans, list):
        raise RfidError("error.scan_invalid")
    if not _finalize:
        return _sync_batch(device, session, scans, bookings)
    stored = _load_scans(session_id)
    merged = {(x["bookingId"], x["finishedGoodPackDetailId"]): x for x in stored}
    submitted_ids = set()
    for scan in scans:
        if not isinstance(scan,dict):
            raise RfidError("error.scan_invalid")
        identity = (scan.get("bookingId"), scan.get("finishedGoodPackDetailId"))
        if identity in submitted_ids:
            raise RfidError("error.scan_duplicate")
        submitted_ids.add(identity)
        if identity in merged and rfid_key(merged[identity]["rfid"]) != rfid_key(scan.get("rfid")):
            raise RfidError("error.scan_duplicate")
        if identity not in merged:
            merged[identity] = scan
    resolved = validate_scans(list(merged.values()), bookings)
    frozen = {(x["bookingId"],x["finishedGoodPackDetailId"]):x for x in stored}
    resolved = [frozen.get((x["bookingId"],x["finishedGoodPackDetailId"]),x) for x in resolved]
    stored_ids = {(x["bookingId"],x["finishedGoodPackDetailId"]) for x in stored}
    new = [scan for scan in resolved if (scan["bookingId"], scan["finishedGoodPackDetailId"]) not in stored_ids]
    _insert_scans(device, session_id, new)
    if _finalize:
        session.vehicle_plate_number = text(vehicle)[:100]
        session.driver_full_name = text(driver)[:140]
        session.note = text(note)
        session.status = "Completed"
        session.session_completed_at = _utc_db()
    session.total_scanned_count = len(resolved)
    session.metal_checked_count = sum(_metal(scan.get("isMetalCheck")) for scan in resolved)
    session.completion_hash = _hash(_json(sorted(resolved, key=lambda row: row["finishedGoodPackDetailId"])))
    session.save(ignore_permissions=True)
    if callable(getattr(frappe, "enqueue", None)):
        frappe.enqueue(
            "finished_good_pack_rfid_scan.production_progress.refresh_session_rollups",
            queue="short", enqueue_after_commit=True,
            company=device.company, session_id=session.name,
        )
    return _compact_completed(session) if compact else _details(session)


def sync_scans(device_id, session_id, scans):
    if not isinstance(scans,list) or not 1 <= len(scans) <= 500:
        raise RfidError("error.invalid_request")
    return complete(device_id, session_id, "", "", "", scans, _finalize=False)


def _prune_stale_scans(session, bookings=None):
    if session.status != "Active":
        return {"removedCount": 0, "totalScannedCount": int(session.total_scanned_count or 0),
                "metalCheckedCount": int(session.metal_checked_count or 0)}
    bookings = bookings if bookings is not None else _load_bookings(session.name)
    valid = {
        (key(booking["bookingId"]), text(item.get("finishedGoodPackDetailId"))): rfid_key(item.get("rfid"))
        for booking in bookings for item in booking.get("items", [])
        if item.get("finishedGoodPackDetailId")
    }
    rows = frappe.db.get_all(
        SCAN, filters={"session": session.name},
        fields=["name", "booking_id", "detail_id", "rfid", "is_metal_check"],
        limit_page_length=0,
    )
    stale = [
        row.name for row in rows
        if valid.get((key(row.booking_id), text(row.detail_id))) != rfid_key(row.rfid)
    ]
    if not stale:
        return {"removedCount": 0, "totalScannedCount": int(session.total_scanned_count or 0),
                "metalCheckedCount": int(session.metal_checked_count or 0)}
    stale_set = set(stale)
    for i in range(0, len(stale), 500):
        frappe.db.delete(SCAN, {"session": session.name, "name": ["in", stale[i:i + 500]]})
    kept = [row for row in rows if row.name not in stale_set]
    session.total_scanned_count = len(kept)
    session.metal_checked_count = sum(int(bool(row.is_metal_check)) for row in kept)
    session.save(ignore_permissions=True)
    return {"removedCount": len(stale), "totalScannedCount": session.total_scanned_count,
            "metalCheckedCount": session.metal_checked_count}


def prune_invalid_scans(device_id, session_id):
    device = approved_device(device_id)
    session = _session(session_id, device, lock=True)
    if session.status != "Active":
        raise RfidError("error.session_inactive")
    return _prune_stale_scans(session)


def delete_session(device_id, session_id):
    device = approved_device(device_id)
    session = _session(session_id, device, lock=True, owner_only=True)
    session.status = "Deleted"
    session.deleted_at = _utc_db()
    session.save(ignore_permissions=True)
    return {"sessionId": session_id, "companyId": device.company, "sessionStatus": "Deleted",
            "deletedAtUtc": _iso(session.deleted_at)}
