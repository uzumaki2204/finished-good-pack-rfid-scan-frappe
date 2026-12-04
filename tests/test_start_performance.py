"""Local large-booking regression; all SOAP and Frappe access is mocked."""

import threading
import time
import types
import unittest
import json
from concurrent.futures import Future
from unittest.mock import patch

from test_service import service  # installs the minimal Frappe test stub
from finished_good_pack_rfid_scan import soap, start_metrics


class SynchronousExecutor:
    def __init__(self, max_workers):
        self.max_workers = max_workers

    def submit(self, function, *args):
        result = Future()
        try:
            result.set_result(function(*args))
        except Exception as error:
            result.set_exception(error)
        return result

    def shutdown(self, **_kwargs):
        pass


class LargeStartTests(unittest.TestCase):
    def test_1596_cartons_18044_rfids_fresh_full_read(self):
        carton_count = 1596
        header = {"innerBookingId": "B", "dispBookingId": "B", "conPreShipPackCnt": carton_count,
                  "conActShipPackCnt": carton_count}
        sources = [{"innerContainerId": str(i), "orderNo": "PO", "doNo": "DO", "usedPackNum": str(i),
                    "sampleCode": "US", "quantity": 11} for i in range(carton_count)]
        packs = {str(i): {"innerPackNum": str(i), "dispPackNum": str(i), "orderNo": "PO", "doNo": "DO",
                          "sampleCode": "US", "itemCode": "ITEM", "qtyPerSet": 12 if i < 488 else 11}
                 for i in range(carton_count)}
        lock = threading.Lock()
        active = peak = calls = 0
        generation = "OLD"

        def read(_account, _user, pack):
            nonlocal active, peak, calls
            with lock:
                active += 1
                peak = max(peak, active)
                calls += 1
            time.sleep(0.001)
            rows = [{"rfid": f"{generation}-{pack['innerPackNum']}-{j}",
                     "dispPackNum": pack["dispPackNum"]}
                    for j in range(pack["qtyPerSet"])]
            with lock:
                active -= 1
            return rows

        cache_values = {}
        cache = types.SimpleNamespace(get_value=lambda name: cache_values.get(name),
                                      set_value=lambda name, value, **_kwargs: cache_values.update({name: value}))
        with patch.object(soap.frappe, "cache", cache, create=True), \
             patch.object(soap, "_booking_sources", return_value=(None, None, header, sources, packs)), \
             patch.object(soap, "_login", return_value="user"), \
             patch.object(soap, "_pack_details", side_effect=read), \
             patch.object(soap, "_market", return_value={}):
            with patch.object(soap, "ThreadPoolExecutor", SynchronousExecutor):
                before_at = time.perf_counter()
                before, before_info = soap.refresh_booking("C", "B", full=True)
                before_ms = (time.perf_counter() - before_at) * 1000
            self.assertEqual(peak, 1)
            self.assertEqual((calls, before_info["detailCalls"], len(before["items"])),
                             (carton_count, carton_count, 18044))
            generation = "NEW"
            active = peak = calls = 0
            metrics, token = start_metrics.begin()
            try:
                after_at = time.perf_counter()
                after, after_info = soap.refresh_booking("C", "B", full=True)
                after_ms = (time.perf_counter() - after_at) * 1000
                summary = metrics.summary()
            finally:
                start_metrics.end(token)
        self.assertEqual((calls, after_info["detailCalls"], len(after["items"])),
                         (carton_count, carton_count, 18044))
        self.assertGreater(peak, 1)
        self.assertLessEqual(peak, 4)
        self.assertTrue(all(item["rfid"].startswith("NEW-") for item in after["items"]))
        self.assertTrue(all(item["dispPackNum"] == item["rfid"].split("-")[1] for item in after["items"]))
        self.assertEqual(before["planVersion"] != after["planVersion"], True)
        self.assertEqual(summary["stages"]["cache_reused"], 0)
        old_response_bytes = len(json.dumps({"session": {"preloadedBookings": [after]},
                                             "preloadedBookings": [after]}, ensure_ascii=False).encode("utf-8"))
        new_response_bytes = len(json.dumps({"session": {"preloadedBookings": [after]}},
                                             ensure_ascii=False).encode("utf-8"))
        self.assertLess(new_response_bytes, old_response_bytes * 0.51)
        print(f"\nLOCAL SYNTHETIC start: sequential={before_ms:.0f}ms concurrent={after_ms:.0f}ms "
              f"detail_calls={carton_count}/{carton_count} peak={peak} "
              f"details_ms={summary['stages']['soap_details_ms']:.0f} "
              f"plan_ms={summary['stages']['plan_ms']:.0f} "
              f"response_bytes={old_response_bytes}/{new_response_bytes}")


if __name__ == "__main__":
    unittest.main()
