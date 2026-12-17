"""Add product archive index and rebuild daily progress as carton counts."""


def execute():
    import frappe

    from finished_good_pack_rfid_scan.install import ensure_indexes
    from finished_good_pack_rfid_scan.production_progress import backfill_existing_rollups

    ensure_indexes()
    backfill_existing_rollups()
    frappe.clear_cache()
