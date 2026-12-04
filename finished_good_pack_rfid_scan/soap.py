"""Compatibility import path for the former SOAP booking reader.

All booking lookup, preload and refresh operations now read from SQL Server.
This module intentionally contains no SOAP client or network calls.
"""

from finished_good_pack_rfid_scan.sql_source import preload_booking, refresh_booking

__all__ = ["preload_booking", "refresh_booking"]
