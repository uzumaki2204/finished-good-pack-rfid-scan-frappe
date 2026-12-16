"""Add rollup indexes, navigation links, and backfill existing daily progress."""


def execute():
    import frappe

    from finished_good_pack_rfid_scan.install import ensure_archive_navigation, ensure_indexes
    from finished_good_pack_rfid_scan.production_progress import backfill_existing_rollups

    ensure_indexes()
    ensure_archive_navigation()
    backfill_existing_rollups()
    frappe.clear_cache()
