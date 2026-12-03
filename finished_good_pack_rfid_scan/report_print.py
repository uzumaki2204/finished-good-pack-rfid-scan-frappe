"""Escaped print layout based on the supplied Excel summary and detail forms."""
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path

from finished_good_pack_rfid_scan.i18n import message

VN = timezone(timedelta(hours=7))


def value(raw):
    if raw is None or raw == "":
        return "—"
    return escape(str(raw), quote=True)


def number(raw, lang=None):
    if raw is None:
        return message("report.pending", lang=lang)
    formatted = format(int(raw), ",")
    return formatted.replace(",", ".") if not (lang or "vi").startswith("en") else formatted


def timestamp(raw, lang=None):
    if not raw:
        return "—"
    pattern = "%m/%d/%Y %H:%M:%S" if (lang or "vi").startswith("en") else "%d/%m/%Y %H:%M:%S"
    return datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone(VN).strftime(pattern)


def status(raw, lang=None):
    return message("report.completed", lang=lang) if raw == "Completed" else message("report.active", lang=lang) if raw == "Active" else raw


SUMMARY = [
    ("company", "report.company", 7), ("orderNos", "report.po", 10), ("bookingIds", "report.bookings", 9),
    ("status", "report.status", 7), ("vehicle", "report.vehicle", 7), ("driver", "report.driver", 9),
    ("note", "report.note", 9), ("startedAt", "report.started", 9), ("completedAt", "report.finished", 9),
    ("scannedItems", "report.scanned_items", 5), ("plannedItems", "report.planned_items", 5),
    ("metalChecked", "report.metal", 5), ("scannedBoxes", "report.scanned_boxes", 5), ("plannedBoxes", "report.planned_boxes", 5),
]
DETAIL = [
    ("po", "report.po", 11), ("do", "report.do", 13), ("item", "report.item", 10), ("marketCode", "report.market_code", 4),
    ("marketName", "report.market_name", 6), ("colorCode", "report.color_code", 4), ("colorName", "report.color_name", 8),
    ("sizeCode", "report.size_code", 4), ("sizeName", "report.size_name", 4), ("metal", "report.checked", 4),
    ("box", "report.box", 5), ("boxCode", "report.box_code", 5), ("rfid", "RFID", 17), ("scannedAt", "report.scanned_at", 10),
]


def display(key, raw, lang=None):
    if key in ("orderNos", "bookingIds"):
        return value(", ".join(raw or []))
    if key in ("startedAt", "completedAt", "scannedAt"):
        return value(timestamp(raw, lang))
    if key in ("scannedItems", "plannedItems", "metalChecked", "scannedBoxes", "plannedBoxes"):
        return number(raw, lang)
    if key == "status":
        return value(status(raw, lang))
    return value(raw)


def render(rows, session=None, filters=None, lang=None, inline_css=False):
    detail = session is not None
    title = message("report.detail_title" if detail else "report.summary_title", lang=lang)
    columns = DETAIL if detail else SUMMARY
    # Multiple bookings stay traceable without changing the single-booking Excel form.
    if detail and len(session.get("bookingIds", [])) > 1:
        columns = [("booking", "report.booking", 9)] + columns
    body = []
    if detail:
        body.append('<h1 class="detail-title">'+title+'</h1><table class="metadata"><tbody>')
        for groups in [
            [("report.booking", "bookingIds"), ("report.planned_items", "plannedItems"), ("report.scan_started", "startedAt")],
            [("report.company", "company"), ("report.scanned_items", "scannedItems"), ("report.scan_finished", "completedAt")],
            [("report.driver_short", "driver"), ("report.planned_boxes", "plannedBoxes"), ("report.status", "status")],
            [("report.vehicle", "vehicle"), ("report.scanned_boxes", "scannedBoxes"), ("report.note", "note")],
        ]:
            body.append("<tr>"+"".join('<th>'+message(label, lang=lang)+'</th><td>'+display(key, session.get(key), lang)+'</td>' for label,key in groups)+"</tr>")
        body.append('</tbody></table>')
        if session.get("status") == "Active":
            body.append('<p class="pending">'+message("report.pending", lang=lang)+'. '+message("report.pending_note", lang=lang)+'</p>')
    else:
        body.append('<h1>'+title+'</h1>')
    widths = sum(c[2] for c in columns)
    body.append('<table class="data"><colgroup>'+''.join(f'<col width="{width / widths * 100:.3f}%">' for _,_,width in columns)+'</colgroup><thead><tr>')
    body.append(''.join('<th scope="col">'+(message(label, lang=lang) if label.startswith("report.") else label)+'</th>' for _,label,_ in columns)+'</tr></thead><tbody>')
    for row in rows:
        body.append('<tr>'+''.join('<td>'+display(key,row.get(key),lang)+'</td>' for key,_,_ in columns)+'</tr>')
    if not rows:
        body.append(f'<tr><td colspan="{len(columns)}">{message("report.no_data",lang=lang)}</td></tr>')
    body.append('</tbody></table>')
    stylesheet = ('<style>'+Path(__file__).with_name('public').joinpath('rfid','report-print.css').read_text(encoding='utf-8')+'</style>'
                  if inline_css else '<link rel="stylesheet" href="/assets/finished_good_pack_rfid_scan/rfid/report-print.css?v=0.1.70">')
    script = '' if inline_css else '<script src="/assets/finished_good_pack_rfid_scan/rfid/report-print.js?v=0.1.70" defer></script>'
    return ('<!doctype html><html lang="'+(lang or 'vi')+'"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>'+title+'</title>'+stylesheet+script+'</head><body>'
            '<nav class="print-toolbar"><button id="print-report" type="button">'+message("report.print_button",lang=lang)+'</button><button id="close-print" type="button">'+message("report.close_button",lang=lang)+'</button>'
            '<span>'+message("report.print_count",lang=lang,count=number(len(rows),lang))+'</span></nav>'
            '<main>'+''.join(body)+'</main></body></html>')
