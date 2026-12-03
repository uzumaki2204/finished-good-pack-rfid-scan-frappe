"""Add device link and report options indexes to existing RFID tables."""


def execute():
    from finished_good_pack_rfid_scan.install import ensure_indexes

    ensure_indexes()
