"""Native Qt layout and disk-choice regressions, using synthetic disks only."""
import importlib.util
import os
from pathlib import Path
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
SOURCE = Path(__file__).resolve().parents[1] / 'gui/orinos_installer.py'
spec = importlib.util.spec_from_file_location('wizard_design', SOURCE)
gui = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gui)
app = gui.QApplication.instance() or gui.QApplication([])


class WizardDesign(unittest.TestCase):
    def setUp(self):
        self.rows = [gui.PartitionRow('/dev/synthetic1', 512, 'vfat', '', 'EFI', 1),
                     gui.PartitionRow('/dev/synthetic2', 30000, 'ntfs', '', 'Other OS', 513),
                     gui.PartitionRow('/dev/synthetic free [2]', 32766, 'freespace', '', '', 30513)]

        def partitions(device):
            gui.free_starts.clear()
            gui.free_starts.update({row.name: row.start_mib for row in self.rows if row.is_free})
            return self.rows

        for name, result in (('network_online', False),
                             ('read_disks', [('/dev/synthetic', 'Synthetic test disk', 64000)])):
            mock = patch.object(gui, name, return_value=result)
            mock.start()
            self.addCleanup(mock.stop)
        mock = patch.object(gui, 'read_partitions', side_effect=partitions)
        mock.start()
        self.addCleanup(mock.stop)
        self.wizard = gui.Wizard()
        self.wizard._network_timer.stop()
        self.wizard.show_disk_page()
        self.wizard.show()
        app.processEvents()
        self.addCleanup(self.wizard.close)

    def test_erase_mode_has_no_manual_controls_or_expanded_advanced_fields(self):
        w = self.wizard
        self.assertFalse(w.manual_panel.isVisible())
        self.assertFalse(w.partition_table.isVisible())
        self.assertFalse(w.disk_map.isVisible())
        self.assertFalse(w.verify_btn.isVisible())
        self.assertFalse(w.advanced_panel.isVisible())
        self.assertFalse(w.enc_fields.isVisible())
        self.assertIn(w.t['erase_explanation'], w.disk_explanation.text())

    def test_manual_suggestion_and_inline_roles_keep_the_backend_json_contract(self):
        w = self.wizard
        w.rb_manual.setChecked(True)
        self.assertTrue(w.verify_layout())
        plan = w.build_plan()
        self.assertFalse(plan['wipe'])
        self.assertEqual([part['kind'] for part in plan['partitions']], ['create', 'create'])
        self.assertEqual([part['mountpoint'] for part in plan['partitions']], ['/boot', '/'])
        self.assertEqual([part['start_mib'] for part in plan['partitions']], [30513, 31025])
        self.assertEqual(sum(part['size_mib'] for part in plan['partitions']), 32766)
        index = next(i for i in range(w.partition_table.rowCount())
                     if w.partition_table.item(i, 0).data(gui.Qt.UserRole) == '/dev/synthetic1')
        holder = w.partition_table.cellWidget(index, 3)
        combo = holder.findChild(gui.QComboBox)
        self.assertEqual([combo.itemData(i) for i in range(combo.count())], [None, '/boot', '/'])
        combo.setCurrentIndex(combo.findData('/boot'))
        self.assertEqual(w.manual_assignments, {'/dev/synthetic1': '/boot'})
        plan = w.build_plan()
        self.assertTrue(any(p['kind'] == 'existing' and p['mountpoint'] == '/boot' for p in plan['partitions']))
        self.assertFalse(any(p.get('dev') == '/dev/synthetic2' for p in plan['partitions']))

    def test_free_space_dialog_defaults_to_all_space_ext4_and_automatic_boot(self):
        dialog = gui.InstallInSpaceDialog(self.wizard, self.rows[-1], self.wizard.t)
        self.assertEqual(dialog.size_spin.value(), 32766)
        self.assertEqual(dialog.fs_combo.currentData(), 'ext4')
        self.assertTrue(dialog.auto_boot.isChecked())
        dialog.accept_dialog()
        self.assertEqual(dialog.result, (32766, 'ext4', True))

    def test_small_gap_explains_required_space_in_persian(self):
        self.rows[-1].size_mib = 1024
        w = self.wizard
        w.pick_language('fa')
        w.rb_manual.setChecked(True)
        self.assertFalse(w.created_partitions)
        self.assertIn(gui.size_str(gui.MIN_INSTALL_MIB + 512), w.disk_status.text())
        self.assertIn('فضای خالی', w.disk_status.text())
        dialog = gui.InstallInSpaceDialog(w, self.rows[-1], w.t)
        self.assertFalse(dialog.accept_button.isEnabled())

    def test_language_rebuild_preserves_layout_and_workflow_position(self):
        w = self.wizard
        w.rb_manual.setChecked(True)
        before = w.build_plan()['partitions']
        w.advanced_toggle.setChecked(True)
        w.pick_language('fa')
        w.show_disk_page()
        self.assertEqual(w.build_plan()['partitions'], before)
        self.assertTrue(w.advanced_panel.isVisible())
        self.assertTrue(w.rail_steps[3].property('current'))
        self.assertEqual(w.layoutDirection(), gui.Qt.RightToLeft)
        w.rb_auto.setChecked(True)
        self.assertFalse(w.manual_panel.isVisible())

    def test_persian_names_keep_zwnj_while_technical_inputs_remain_ltr(self):
        w = self.wizard
        w.fullname_edit.setText('نام آزمایشی می‌روم')
        w.pick_language('fa')
        self.assertEqual(w.fullname_edit.text(), 'نام آزمایشی می‌روم')
        self.assertEqual(w.fullname_edit.layoutDirection(), gui.Qt.RightToLeft)
        for field in (w.username_edit, w.hostname_edit, w.device_combo, w.log_view):
            self.assertEqual(field.layoutDirection(), gui.Qt.LeftToRight)
            self.assertTrue(field.accessibleName())

    def test_clipboard_and_saved_frontend_logs_redact_known_secrets(self):
        w = self.wizard
        w._log_secrets = ('fixture-secret-password',)
        w._report_identities = ('private-fixture-user', 'private-fixture-host')
        w._append_log('fixture-secret-password /home/private-fixture-user private-fixture-host')
        self.assertNotIn('fixture-secret-password', w.log_view.toPlainText())
        w.copy_log()
        copied = app.clipboard().text()
        for value in (*w._log_secrets, *w._report_identities):
            self.assertNotIn(value, copied)


if __name__ == '__main__':
    unittest.main(verbosity=2)
