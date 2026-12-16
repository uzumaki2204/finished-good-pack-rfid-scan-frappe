import types
import unittest
from unittest.mock import MagicMock, patch

from test_service import service  # initializes Frappe stub outside bench
from finished_good_pack_rfid_scan import install


class ArchiveNavigationTests(unittest.TestCase):
    def test_migrate_adds_missing_links_without_overwriting_existing_items(self):
        class Nav:
            def __init__(self, kind):
                self.kind = kind
                self.app = 'finished_good_pack_rfid_scan'
                self.module = 'Finished Good Pack RFID Scan'
                self.public = 1
                self.for_user = ''
                self.items = [types.SimpleNamespace(link_type='Workspace', link_to='home', type='Link')]
                self.links = [types.SimpleNamespace(type='Card Break', label='Operations & Reports',
                                                    link_count=1, link_type=None, link_to=None),
                              types.SimpleNamespace(type='Link', label='Old', link_count=None,
                                                    link_type='DocType', link_to='Old'),
                              types.SimpleNamespace(type='Card Break', label='Config', link_count=0,
                                                    link_type=None, link_to=None)]
                self.save = MagicMock()

            def append(self, field, values):
                item = types.SimpleNamespace(**values)
                getattr(self, field).append(item)
                return item

        sidebar, workspace = Nav('Sidebar'), Nav('Workspace')
        db = types.SimpleNamespace(exists=lambda doctype, name: doctype != 'Workspace Sidebar')
        with patch.object(install.frappe, 'db', db, create=True), \
             patch.object(install.frappe, 'get_doc', side_effect=lambda dt, name: {
                 'Sidebar': sidebar, 'Workspace': workspace}.get(dt), create=True):
            install.ensure_archive_navigation()
            install.ensure_archive_navigation()
        expected = {'Finished Good Pack Archive', 'Finished Good Pack Sync'}
        self.assertEqual({row.link_to for row in sidebar.items if row.link_type == 'DocType'}, expected)
        self.assertIn(('Page', 'production-progress-dashboard'),
                      {(row.link_type, row.link_to) for row in sidebar.items})
        self.assertEqual([row.link_to for row in workspace.links[1:5]],
                         ['Old', 'Finished Good Pack Archive', 'Finished Good Pack Sync',
                          'production-progress-dashboard'])
        self.assertEqual(workspace.links[0].link_count, 4)
        self.assertEqual(sidebar.save.call_count, 1)
        self.assertEqual(workspace.save.call_count, 1)


if __name__ == '__main__':
    unittest.main()
