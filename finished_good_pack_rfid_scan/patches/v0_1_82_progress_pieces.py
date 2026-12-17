"""Populate piece counts in daily progress snapshots after DocType sync."""


def execute():
    from finished_good_pack_rfid_scan.production_progress import backfill_existing_rollups

    backfill_existing_rollups()
