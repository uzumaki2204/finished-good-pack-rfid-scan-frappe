import types
import unittest
from datetime import date, datetime, timedelta
from unittest.mock import MagicMock, patch

from test_service import service  # loads Frappe stub when bench is unavailable
import frappe
frappe.whitelist = getattr(frappe, "whitelist", lambda **_kw: lambda func: func)
from finished_good_pack_rfid_scan import hooks, pack_archive as archive


class ArchiveTests(unittest.TestCase):
    def test_scheduler_installed(self):
        self.assertIn('finished_good_pack_rfid_scan.pack_archive.daily',
                      hooks.scheduler_events['daily_long'])

    def setUp(self):
        self.saved = {}
        self.db = MagicMock()
        self.db.exists.side_effect = lambda doctype, name: (name == archive.DOCTYPE if doctype == 'DocType' else
            any(all(value.get(k) == v for k, v in name.items()) for value in self.saved.values())
            if isinstance(name, dict) else name in self.saved)
        self.db.set_value.side_effect = self.update
        self.db.commit = MagicMock()
        self.db.get_value.return_value = None
        self.get_all = MagicMock(side_effect=self.list_rows)
        self.get_doc = MagicMock(side_effect=lambda values: types.SimpleNamespace(
            insert=lambda **kwargs: self.saved.update({values['archive_key']: values.copy()})))
        self.utils = types.SimpleNamespace(now_datetime=lambda: datetime(2026, 12, 16, 12),
                                           get_datetime=lambda value: value)
        for name, value in (("db", self.db), ("get_all", self.get_all),
                            ("get_doc", self.get_doc), ("utils", self.utils)):
            patcher = patch.object(archive.frappe, name, value, create=True)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch.object(archive.frappe, "delete_doc", create=True,
                               side_effect=lambda _doctype, key, **kwargs: self.saved.pop(key))
        patcher.start()
        self.addCleanup(patcher.stop)

    def list_rows(self, doctype, filters=None, pluck=None, fields=None):
        if doctype != archive.DOCTYPE:
            return []
        return [key for key, value in self.saved.items()
                if all(value.get(k) == v for k, v in (filters or {}).items())]

    def update(self, doctype, key, values, *args, update_modified=False):
        if doctype == archive.DOCTYPE:
            # Frappe MariaDB Int/Check columns are NOT NULL DEFAULT 0; set_value rejects None.
            for field in ('quantity', 'carton_quantity', 'detail_available', 'is_deleted',
                          'container_status_code', 'booking_status_code'):
                if field in values and values[field] is None:
                    raise RuntimeError(f"Column '{field}' cannot be null")
            self.saved[key].update(values)

    @staticmethod
    def record(pack="1498765", sample="01217H060C"):
        return dict(InnerPackNum=pack, DispPackNum="00910", OrderNo="P", DONo="D",
                    SetCode="S", SampleCode=sample, QtyPerSet=12,
                    CreateTime=datetime(2026, 12, 15, 17))

    def test_archive_preserves_code_and_name_replay_and_deletion(self):
        detail = [dict(SKUCode="SKU", ColorCode="37", Color="BROWN",
                       SizeCode="006", Size="XL", Quantity=12)]
        record = self.record()
        archive._save("COMP", record, detail, 12)
        archive._save("COMP", record, detail, 12)
        self.assertEqual(len(self.saved), 1)
        row = next(iter(self.saved.values()))
        self.assertEqual((row['market_code'], row['product_code'], row['color_code'],
                          row['color_name'], row['size_code'], row['size_name'], row['quantity']),
                         ('01', '217H060C', '37', 'BROWN', '006', 'XL', 12))
        archive._save("COMP", record, detail, 12, deleted=True, delete_id=205795,
                      deleted_at=datetime(2026, 12, 16, 9))
        self.assertEqual((row['is_deleted'], row['source_delete_id']), (1, '205795'))
        archive._save("COMP", record, detail, 12)
        self.assertEqual((row['is_deleted'], row['deleted_at']), (0, None))

    def test_missing_detail_keeps_total_and_deleted_carton(self):
        archive._save("COMP", self.record(pack="OLD", sample="25217H001B"), [], 0,
                      deleted=True, delete_id=9, deleted_at=datetime(2026, 12, 15))
        row = next(iter(self.saved.values()))
        self.assertEqual((row['market_code'], row['product_code'], row['quantity'],
                          row['detail_available'], row['is_deleted'], row['load_status']),
                         ('25', '217H001B', 12, 0, 1, 'Unknown'))
        for sample in ('', '01'):
            with self.assertRaises(ValueError):
                archive._save("COMP", self.record(sample=sample), [], 0)

    def test_replay_does_not_erase_previously_archived_color_size(self):
        detail = [dict(SKUCode='SKU', ColorCode='37', Color='BROWN',
                       SizeCode='006', Size='XL', Quantity=12)]
        archive._save('COMP', self.record(), detail, 12)
        with self.assertRaisesRegex(ValueError, 'missing'):
            archive._save('COMP', self.record(), [], 0)
        self.assertEqual(next(iter(self.saved.values()))['color_code'], '37')

    def test_grouped_count_mismatch_does_not_write(self):
        with self.assertRaises(ValueError):
            archive._save('COMP', self.record(), [dict(SKUCode='X', ColorCode='37',
                SizeCode='006', Color='BROWN', Size='XL', Quantity=13)], 12)
        self.assertEqual(self.saved, {})

    def test_deleted_before_first_sync_uses_delete_history(self):
        record = self.record(pack='REMOVED')
        record.update(ID=205795, OperateTime=datetime(2026, 12, 15, 17))
        group = [dict(SKUCode='SKU', ColorCode='69', Color='NAVY',
                      SizeCode='006', Size='XL', Quantity=12)]
        with patch.object(archive, '_rows', return_value=[]), \
             patch.object(archive, '_grouped', return_value={'REMOVED': group}), \
             patch.object(archive, '_totals', return_value={'REMOVED': 12}):
            archive._batch(object(), 'COMP', [], [record])
        row = next(iter(self.saved.values()))
        self.assertEqual((row['is_deleted'], row['source_delete_id'], row['color_code'],
                          row['color_name'], row['size_code'], row['size_name']),
                         (1, '205795', '69', 'NAVY', '006', 'XL'))

    def test_old_deletion_replay_does_not_override_newer_deletion(self):
        record = self.record(pack='REMOVED')
        record.update(ID=205795, OperateTime=datetime(2026, 12, 15, 17))
        self.db.get_value.return_value = datetime(2026, 12, 16, 9)
        with patch.object(archive, '_rows', return_value=[]), \
             patch.object(archive, '_grouped', return_value={}), \
             patch.object(archive, '_totals', return_value={}):
            archive._batch(object(), 'COMP', [], [record])
        self.assertEqual(self.saved, {})

    def test_manual_backfill_checks_dates_and_account_permission(self):
        account = types.SimpleNamespace(name='ACCOUNT', company='COMP', enabled=1,
                                        check_permission=MagicMock())
        with patch.object(archive, '_source_today', return_value=date(2026, 12, 16)), \
             patch.object(archive.frappe, 'get_doc', return_value=account), \
             patch.object(archive.frappe, 'session', types.SimpleNamespace(user='manager'), create=True), \
             patch.object(archive, '_queue', return_value='RUN-1') as queue:
            result = archive.start_backfill('ACCOUNT', '2026-12-01', '2026-12-15')
            self.assertEqual(result, {'run_id': 'RUN-1'})
            account.check_permission.assert_called_once_with('write')
            queue.assert_called_once_with(account, date(2026, 12, 1),
                                          date(2026, 12, 15), 'Manual', 'manager')
            self.assertEqual(archive.start_backfill('ACCOUNT', '2026-12-07', '2026-12-16'),
                             {'run_id': 'RUN-1'})
            queue.assert_called_with(account, date(2026, 12, 7),
                                     date(2026, 12, 16), 'Manual', 'manager')
            with patch.object(archive.frappe, 'throw', side_effect=ValueError, create=True), \
                 patch.object(archive.frappe, 'ValidationError', ValueError, create=True):
                for begin, end in [('2026-12-17', '2026-12-17'),
                                   ('2026-12-15', '2026-12-01'),
                                   ('2026-11-01', '2026-12-15'),
                                   ('bad', '2026-12-15')]:
                    with self.assertRaises(ValueError):
                        archive.start_backfill('ACCOUNT', begin, end)
            self.assertEqual(queue.call_count, 2)
            with self.assertRaises(ValueError):
                archive._range('2026-12-16', '2026-12-16')

    def test_run_records_success_metrics_and_checkpoint(self):
        run = types.SimpleNamespace(name='RUN-1', company='COMP', status='Queued',
            mode='Automatic', from_date=date(2026, 12, 14), to_date=date(2026, 12, 15),
            days_completed=0, source_cartons=0, source_deletions=0, archive_rows=0,
            archive_quantity=0, save=MagicMock())
        run.get = lambda key: getattr(run, key, None)
        run.update = lambda values: run.__dict__.update(values)
        self.db.sql.return_value = [(1,)]
        self.db.get_value.return_value = date(2026, 12, 13)
        self.db.set_value.side_effect = lambda doctype, name, *args, **kwargs: (
            run.update(args[0]) if doctype == archive.RUN_DOCTYPE else None)
        with patch.object(archive, '_source_today', return_value=date(2026, 12, 16)), \
             patch.object(archive.frappe, 'get_doc', return_value=run), \
             patch.object(archive.frappe, 'local', types.SimpleNamespace(site='site'), create=True), \
             patch.object(archive, '_company_day', return_value={
                 'source_cartons': 2, 'source_deletions': 1,
                 'archive_rows': 3, 'archive_quantity': 24}) as read:
            archive.run_sync(run.name)
        self.assertEqual((run.status, run.days_completed, run.last_completed_date,
                          run.source_cartons, run.source_deletions, run.archive_rows,
                          run.archive_quantity), ('Completed', 2, date(2026, 12, 15), 4, 2, 6, 48))
        self.assertEqual(read.call_count, 2)
        self.assertEqual(self.db.commit.call_count, 4)

    def test_run_failure_rolls_back_current_day_and_marks_failed(self):
        run = types.SimpleNamespace(name='RUN-1', company='COMP', status='Queued',
            mode='Manual', from_date=date(2026, 12, 15), to_date=date(2026, 12, 15),
            days_completed=0, save=MagicMock())
        self.db.sql.return_value = [(1,)]
        with patch.object(archive, '_source_today', return_value=date(2026, 12, 16)), \
             patch.object(archive.frappe, 'get_doc', return_value=run), \
             patch.object(archive.frappe, 'local', types.SimpleNamespace(site='site'), create=True), \
             patch.object(archive, '_company_day', side_effect=RuntimeError('password=secret')):
            archive.run_sync(run.name)
        self.assertEqual(run.status, 'Failed')
        self.assertNotIn('secret', run.error_message)
        self.assertIn('2026-12-15', run.error_message)
        self.db.rollback.assert_called_once()

    def test_integrity_reason_does_not_expose_values(self):
        error = RuntimeError("Duplicate entry 'password=secret' for key 'archive_key'")
        self.assertEqual(archive._safe_integrity_reason(error),
                         'Duplicate key; check archive record or naming series')
        self.assertEqual(archive._safe_integrity_reason(RuntimeError('other constraint')),
                         'Database constraint failed')

    def test_shipping_status_matches_container_evidence(self):
        base = dict(InnerPackNum='1498114', InnerContainerId='C1',
                    DispContainerId='BOX-1', ActShipTime=datetime(2026, 12, 15, 8),
                    ContainerShipStatus=4, ContainerIsDel=0,
                    ActEFD=date(2026, 12, 15), Links=1, Bookings=1,
                    InnerBookingId='B1', BookingShipStatus=4)
        empty_shipping = archive._shipping(None)
        self.assertEqual((empty_shipping['load_status'], empty_shipping['booking_status'],
                          empty_shipping['container_status_code'],
                          empty_shipping['booking_status_code']),
                         ('Not Loaded', 'Unknown', 0, 0))
        shipped = archive._shipping(base)
        self.assertEqual((shipped['load_status'], shipped['booking_id'], shipped['booking_status'],
                          shipped['departed_on']),
                         ('Shipped', 'B1', 'Shipped', date(2026, 12, 15)))
        loading = archive._shipping({**base, 'ContainerShipStatus': 3, 'ActEFD': None,
                                    'BookingShipStatus': 3})
        self.assertEqual((loading['load_status'], loading['booking_status_code'],
                          loading['booking_status']), ('Truck Loading', 3, 'Truck Loading'))
        self.assertEqual(archive._shipping({**base, 'Bookings': 0})['booking_status'],
                         'Unknown')
        for changed in ({'Links': 2}, {'Bookings': 2}, {'ContainerIsDel': 1},
                        {'ContainerShipStatus': 4, 'ActEFD': None},
                        {'ContainerShipStatus': 2}, {'ActShipTime': None}):
            self.assertEqual(archive._shipping({**base, **changed})['load_status'], 'Unknown')

    def test_shipping_only_refresh_keeps_archive_detail(self):
        record = self.record()
        detail = [dict(SKUCode='SKU', ColorCode='37', Color='BROWN',
                       SizeCode='006', Size='XL', Quantity=12)]
        archive._save('COMP', record, detail, 12)
        row = next(iter(self.saved.values()))
        self.get_all.side_effect = lambda doctype, filters=None, fields=None, **kwargs: [
            types.SimpleNamespace(name=key, is_deleted=value['is_deleted'])
            for key, value in self.saved.items() if all(value.get(k) == v for k, v in filters.items())]
        with patch.object(archive, '_shipping_rows', return_value={record['InnerPackNum']:
             dict(InnerPackNum=record['InnerPackNum'], InnerContainerId='C1',
                  DispContainerId='BOX', ActShipTime=datetime(2026, 12, 15, 8),
                  ContainerShipStatus=4, ContainerIsDel=0, ActEFD=date(2026, 12, 15),
                  Links=1, Bookings=0, InnerBookingId=None, BookingShipStatus=None)}):
            archive._refresh_shipping(object(), 'COMP', [record['InnerPackNum']])
        self.assertEqual((row['load_status'], row['quantity'], row['color_code']),
                         ('Shipped', 12, '37'))

    def test_container_change_refreshes_older_archived_carton(self):
        connection = MagicMock()
        objects = [{'allowed': 1} for _ in archive.SOURCE_OBJECTS]
        with patch.object(archive.sql_source, 'enabled_account', return_value=('account', 'password')), \
             patch.object(archive.sql_source, '_connect', return_value=connection), \
             patch.object(archive, '_rows', return_value=objects), \
             patch.object(archive, '_ids', side_effect=[set(), set(), set()]), \
             patch.object(archive, '_container_change_ids', return_value={'OLD'}), \
             patch.object(archive, '_deleted', return_value=[]), \
             patch.object(archive, '_batch') as batch, \
             patch.object(archive, '_refresh_shipping') as refresh:
            result = archive._company_day('COMP', date(2026, 12, 15))
        self.assertEqual(result['source_cartons'], 0)
        batch.assert_not_called()
        refresh.assert_called_once_with(connection.cursor.return_value, 'COMP', ['OLD'])
        connection.close.assert_called_once()

    def test_daily_queues_missing_days_without_overlapping_active_run(self):
        account = types.SimpleNamespace(name='ACCOUNT', company='COMP',
                                        archive_synced_through=date(2026, 12, 10))
        self.get_all.side_effect = lambda doctype, **kwargs: [account] if doctype == 'RFID SQL Account' else []
        self.db.exists.side_effect = lambda doctype, name: doctype == 'DocType'
        with patch.object(archive, '_source_today', return_value=date(2026, 12, 16)), \
             patch.object(archive, '_queue') as queue, \
             patch.object(archive, '_active_run', side_effect=[None, 'RUN-1']):
            archive.daily()
            queue.assert_called_once_with(account, date(2026, 12, 11),
                                          date(2026, 12, 15), 'Automatic')
            archive.daily()
            queue.assert_called_once()


if __name__ == '__main__':
    unittest.main()
