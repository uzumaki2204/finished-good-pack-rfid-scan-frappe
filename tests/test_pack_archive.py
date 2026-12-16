import types
import unittest
from datetime import date, datetime, timedelta
from unittest.mock import MagicMock, patch

from test_service import service  # loads Frappe stub when bench is unavailable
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
                          row['detail_available'], row['is_deleted']), ('25', '217H001B', 12, 0, 1))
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

    def test_daily_catches_up_and_checkpoints_only_success(self):
        account = types.SimpleNamespace(name='ACCOUNT', company='COMP',
                                        archive_synced_through=date(2026, 12, 10))
        self.get_all.side_effect = lambda doctype, **kwargs: [account] if doctype == 'RFID SQL Account' else []
        with patch.object(archive, '_source_today', return_value=date(2026, 12, 16)), \
             patch.object(archive, '_company_day') as run:
            run.side_effect = lambda company, day: (_ for _ in ()).throw(RuntimeError('offline')) if day == date(2026, 12, 13) else None
            with self.assertRaisesRegex(RuntimeError, 'offline'):
                archive.daily()
            self.assertEqual([call.args[1] for call in run.call_args_list],
                             [date(2026, 12, 11) + timedelta(days=i) for i in range(3)])
        self.assertEqual(self.db.commit.call_count, 2)
        self.assertEqual([call.args[2] for call in self.db.set_value.call_args_list],
                         ['archive_synced_through'] * 2)


if __name__ == '__main__':
    unittest.main()
