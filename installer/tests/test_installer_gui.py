"""Headless checks for the installer frontend.

Run with:  QT_QPA_PLATFORM=offscreen python3 installer/tests/test_installer_gui.py

Covers the behaviours that regressed before: the language switch rebuilding
every page, the Back button contract, and the recommended-option defaults.
"""
import importlib.util
import os
import re
import sys
import threading
import time
import tempfile
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

GUI = Path(__file__).resolve().parent.parent / 'gui' / 'orinos_installer.py'
spec = importlib.util.spec_from_file_location('orinos_gui', GUI)
oi = importlib.util.module_from_spec(spec)
spec.loader.exec_module(oi)

from PySide6.QtWidgets import (QApplication, QLabel, QPushButton,  # noqa: E402
                               QRadioButton, QCheckBox)
from PySide6.QtTest import QTest

# Install fixtures before constructing any wizard: rebuilding a language page
# also probes connectivity and refreshes the disk list.
oi.network_online = lambda: False
oi.read_disks = lambda: [('/dev/test-a', 'Test A', 32768),
                        ('/dev/test-b', 'Test B', 32768)]


def fake_partitions(device):
    slot = f'{device} free [0]'
    oi.free_starts.clear()
    oi.free_starts[slot] = 1
    return [oi.PartitionRow(slot, 32766, 'freespace', '', '', 1)]


oi.read_partitions = fake_partitions

app = QApplication([])
failures = []


def check(label, condition, detail=''):
    print(f'{"PASS" if condition else "FAIL"}  {label}'
          + (f'   {detail}' if detail and not condition else ''))
    if not condition:
        failures.append(label)


def wait_for_probe(wizard):
    deadline = time.monotonic() + 3
    while wizard._network_pending and time.monotonic() < deadline:
        QTest.qWait(10)
    check('network worker returns its result to Qt', not wizard._network_pending)


def page_texts(page):
    out = []
    for cls in (QLabel, QPushButton, QRadioButton, QCheckBox):
        out += [w.text() for w in page.findChildren(cls) if w.text()]
    return out


# --- translation parity -----------------------------------------------------
en, fa = set(oi.LANGUAGES['en']), set(oi.LANGUAGES['fa'])
check('EN/FA key parity', en == fa,
      f'en-only={sorted(en - fa)} fa-only={sorted(fa - en)}')
print(f'      ({len(en)} keys)')

# --- Persian really is Persian ---------------------------------------------
wizard = oi.Wizard()
wizard.pick_language('fa')
pages = ['welcome', 'location', 'keyboard', 'disk', 'user',
         'summary', 'progress', 'done']
labels = [t for key in pages for t in page_texts(wizard.pages[key])]
allowed = {'OrinOs', 'ext4', 'btrfs', 'xfs', 'f2fs', 'fat32', 'GRUB',
           'systemd-boot', 'rEFInd', '/boot', '/', '/home', 'MiB', 'UTC'}
untranslated = [t for t in labels
                if t.strip() and t not in allowed and not re.search(r'[؀-ۿ]', t)]
check('no English text after switching to Persian', not untranslated,
      f'{len(untranslated)} untranslated: {untranslated[:5]}')
print(f'      ({len(labels)} labels checked)')

# Progress copy follows the actual package source: offline installs must not
# promise downloads, in either language.
wizard._set_progress_mode('offline')
check('offline progress copy does not say it is downloading',
      wizard.progress_text.text() == wizard.t['progress_text_offline']
      and 'دانلود' not in wizard.progress_text.text())
wizard.pick_language('en')
wizard._set_progress_mode('offline')
check('English offline progress copy describes the local repository',
      wizard.progress_text.text() == wizard.t['progress_text_offline']
      and 'local repository' in wizard.progress_text.text().lower()
      and 'download' not in wizard.progress_text.text().lower())

# The destructive confirmation names both available actions instead of
# reusing the install button label for the affirmative action.
class FakeMessageBox:
    AcceptRole, RejectRole = 1, 2
    instances = []

    def __init__(self, _parent):
        self.buttons = []
        self._clicked = None
        type(self).instances.append(self)

    def setWindowTitle(self, _title):
        pass

    def setTextFormat(self, _format):
        pass

    def setText(self, _message):
        pass

    def setDefaultButton(self, button):
        self.default_button = button

    def setEscapeButton(self, button):
        self.escape_button = button

    def addButton(self, label, role):
        token = object()
        self.buttons.append((label, role, token))
        return token

    def exec(self):
        self._clicked = self.buttons[0][2]

    def clickedButton(self):
        return self._clicked


with patch.object(oi, 'QMessageBox', FakeMessageBox):
    accepted = wizard._confirm(
        wizard.t['cancel_install_confirm'],
        accept_text=wizard.t['cancel_install_yes'],
        reject_text=wizard.t['cancel_install_no'])
dialog = FakeMessageBox.instances[-1]
check('cancel confirmation offers cancel-install and keep-installing actions',
      accepted and [button[:2] for button in dialog.buttons] == [
          (wizard.t['cancel_install_yes'], FakeMessageBox.AcceptRole),
           (wizard.t['cancel_install_no'], FakeMessageBox.RejectRole)])
check('Enter and Escape default to keeping installation running',
      dialog.default_button is dialog.buttons[1][2]
      and dialog.escape_button is dialog.buttons[1][2])
with patch.object(wizard, '_confirm', return_value=False) as confirm:
    wizard.cancel_install()
confirm.assert_called_once_with(
    wizard.t['cancel_install_confirm'],
    accept_text=wizard.t['cancel_install_yes'],
    reject_text=wizard.t['cancel_install_no'])

# --- Back button contract ---------------------------------------------------
wizard.show()
app.processEvents()
wizard.pick_language('fa')
app.processEvents()


def visible_back():
    return [k for k, b in wizard._back_buttons.items() if b.isVisible()]


wizard.show_location()
app.processEvents()
check('location page shows its own Back', visible_back() == ['location'],
      str(visible_back()))
wizard.show_disk_page()
app.processEvents()
check('disk page shows its own Back', visible_back() == ['disk'],
      str(visible_back()))
for _ in range(5):
    wizard.go_back()
    app.processEvents()
check('Back walks all the way to the language page',
      wizard.stack.currentIndex() == 0, f'stopped at {wizard.stack.currentIndex()}')
check('welcome page has no Back button', visible_back() == [],
      str(visible_back()))

# --- recommended defaults survive a language switch -------------------------
wizard2 = oi.Wizard()

# The install mode follows connectivity, not the language switch, and a test
# host usually has no network — so it is excluded from the comparison and
# checked separately below.
DEFAULTS = ('fs', 'boot', 'swap', 'label', 'hostname',
            'auto_disk', 'no_enc', 'swapfile')


def defaults(w):
    return {
        'fs': w.fs_combo.currentData(),
        'boot': w.bootloader_combo.currentData(),
        'swap': w.swap_spin.value(),
        'label': w.label_edit.text(),
        'hostname': w.hostname_edit.text(),
        'auto_disk': w.rb_auto.isChecked(),
        'no_enc': w.rb_enc_none.isChecked(),
        'swapfile': w.rb_swap_file.isChecked(),
    }


before = defaults(wizard2)
wizard2.pick_language('fa')
after = defaults(wizard2)
check('recommended defaults survive a language switch', before == after,
      f'{before} != {after}')
check('root filesystem default is ext4', after['fs'] == 'ext4', str(after['fs']))
check('bootloader default is GRUB', after['boot'] == 'grub', str(after['boot']))

# --- connectivity gates the install -----------------------------------------
# Packages are downloaded during the install, so there is nothing to install
# without a network. Rather than letting the user walk into a failure on the
# disk page, the Next button is blocked and the reason is shown.
oi.network_online = lambda: False
wizard3 = oi.Wizard()
wizard3._probe_network()
wait_for_probe(wizard3)
check('no internet blocks the install',
      not wizard3._next_welcome.isEnabled(),
      'Next must be disabled when the probe fails')
check('no internet explains why',
      wizard3.net_label.text() == wizard3.t['net_missing_blocked'],
      repr(wizard3.net_label.text()))
check('the internet check is reported as failed',
      wizard3.req_table.item(1, 1).text() == wizard3.t['req_fail'],
      'the requirements table must show the internet check failing')

oi.network_online = lambda: True
wizard4 = oi.Wizard()
wizard4._probe_network()
wait_for_probe(wizard4)
check('with internet the install is allowed',
      wizard4._next_welcome.isEnabled(),
      'Next must be enabled when the probe succeeds')
check('with internet the check passes',
      wizard4.req_table.item(1, 1).text() == wizard4.t['req_ok'],
      'the requirements table must show the internet check passing')

with patch.object(oi, 'offline_repository_present', return_value=True), \
        patch.object(oi, 'network_online', return_value=False):
    wizard5 = oi.Wizard()
    wizard5._probe_network()
    wait_for_probe(wizard5)
    plan = wizard5.build_plan()
    check('local offline repository enables the welcome page without internet',
          wizard5._next_welcome.isEnabled()
          and wizard5.req_table.item(1, 1).text() == wizard5.t['req_ok'])
    check('offline selection is serialized into the plan',
          plan['install_mode'] == 'offline'
          and plan['repo_url'] == f'file://{oi.OFFLINE_REPO_DIR}')

check('repository fallback is not tied to a libvirt host address',
      '192.168.122.1' not in Path(oi.__file__).read_text())

# Both desktop variants stay selectable: there is no offline mode to
# constrain them any more.
check('the full desktop is selectable',
      wizard4.rb_desktop_full.isEnabled(),
      'the full desktop must not be restricted')
check('the full desktop is the default',
      wizard4.rb_desktop_full.isChecked(),
      'full desktop should be preselected as the recommended option')

# A blocked HTTPS/DNS call must not stop Qt timers or spawn duplicate probes.
entered, release = threading.Event(), threading.Event()
def slow_network():
    entered.set()
    release.wait(timeout=3)
    return True

with patch.object(oi, 'network_online', side_effect=slow_network) as probe:
    slow = oi.Wizard()
    started = time.monotonic()
    slow._probe_network()
    returned_quickly = time.monotonic() - started < 0.5
    try:
        check('slow network runs outside the UI thread',
              returned_quickly and entered.wait(timeout=1))
        check('pending network check blocks Next and retry with an explanation',
              not slow._next_welcome.isEnabled()
              and not slow.network_retry.isEnabled()
              and slow.net_label.text() == slow.t['net_checking'])
        ticked = []
        oi.QTimer.singleShot(0, lambda: ticked.append(True))
        app.processEvents()
        check('Qt remains responsive while network is blocked', bool(ticked))
        slow._probe_network()
        slow.pick_language('fa')
        app.processEvents()
        check('retry and language rebuild share one pending check',
              probe.call_count == 1 and slow._network_pending
              and slow.net_label.text() == slow.t['net_checking'])
    finally:
        release.set()
    wait_for_probe(slow)
    check('result updates rebuilt Persian controls and enables retry',
          slow._next_welcome.isEnabled() and slow.network_retry.isEnabled()
          and slow.net_label.text() == slow.t['net_ok'])

with patch.object(oi, 'network_online', side_effect=RuntimeError('probe failed')):
    slow._probe_network()
    wait_for_probe(slow)
    check('unexpected probe failure permits retry and stays offline',
          not slow.net_online and slow.network_retry.isEnabled())

# --- the plan must not carry a display string ------------------------------
wizard2._confirm = lambda msg: True
for key, label in (('welcome', 'بعدی'), ('location', 'بعدی'),
                   ('keyboard', 'بعدی'), ('disk', 'بعدی')):
    for b in wizard2.pages[key].findChildren(QPushButton):
        if b.text() == label:
            b.click()
            break
wizard2.username_edit.setText('amir')
wizard2.password_edit.setText('orinos123')
wizard2.password2_edit.setText('orinos123')
for b in wizard2.pages['user'].findChildren(QPushButton):
    if b.text() == 'بعدی':
        b.click()
        break
plan = wizard2.build_plan()
check('plan root_fs is a bare filesystem name',
      plan['root_fs'] in ('ext4', 'btrfs', 'xfs'), repr(plan['root_fs']))
check('plan bootloader is a bare id',
      plan['bootloader'] in ('grub', 'systemd-boot', 'refind', 'none'),
      repr(plan['bootloader']))

# Synthetic disks only: exercise the plans without launching the backend.
w = oi.Wizard()
w.rb_enc_luks.setChecked(True)
w.enc_pass.setText('secret123')
w.enc_pass2.setText('different')
w.swap_spin.setValue(4096)
w.kb_combo.setCurrentIndex(w.kb_combo.findData('ir'))
w.rb_clock_12.setChecked(True)
w.pick_language('fa')
check('language switch preserves uncommitted encryption and confirmation',
      w.rb_enc_luks.isChecked() and w.enc_pass.text() == 'secret123'
      and w.enc_pass2.text() == 'different')
check('language switch preserves swap, keyboard and clock choices',
      w.swap_spin.value() == 4096 and w.kb_combo.currentData() == 'ir'
      and w.rb_clock_12.isChecked())
w.rb_enc_none.setChecked(True)
w.fs_combo.setCurrentIndex(w.fs_combo.findData('btrfs'))
w.bootloader_combo.setCurrentIndex(w.bootloader_combo.findData('systemd-boot'))
w.pick_language('fa')
check('language switch preserves chosen filesystem and bootloader',
      w.fs_combo.currentData() == 'btrfs' and
      w.bootloader_combo.currentData() == 'systemd-boot')
w.selected_device = None
check('verify without a disk returns false', not w.verify_layout())
w.refresh_disk_page()
w.rb_manual.setChecked(True)
check('manual mode proposes a complete layout in available space',
      len(w.created_partitions) == 2 and w.verify_layout())
# Preserve the low-level creation regression independently of the new proposal.
w.created_partitions.clear()
w.partition_table.setCurrentCell(0, 0)

class PartitionDialog:
    result = (512, 'fat32', '/boot')
    def __init__(self, *args):
        pass
    def exec(self):
        return oi.QDialog.Accepted

with patch.object(oi, 'NewPartitionDialog', PartitionDialog):
    w.create_partition()
check('create button accepts an actual free-space row',
      len(w.created_partitions) == 1)
w.created_partitions.append({
    'free_slot': '/dev/test-a free [0]', 'size_mib': 10000,
    'fstype': 'ext4', 'mountpoint': '/'})
check('new boot and root partitions satisfy manual validation',
      w.verify_layout())
plan = w.build_plan()
check('partitions in one gap get successive offsets',
      [p['start_mib'] for p in plan['partitions']] == [1, 513])
w.created_partitions[1]['size_mib'] = 32766
check('overfull gap is rejected', not w.verify_layout())
w.undo_partition()
check('last new partition can be removed', len(w.created_partitions) == 1)
w.device_combo.setCurrentIndex(1)
check('changing disk clears pending partitions',
      all(p['free_slot'].startswith('/dev/test-b ') for p in w.created_partitions)
      and not w.manual_assignments)
w.manual_assignments = {'/dev/test-b1': '/'}
w.manual_assignments.clear()
w._sync_assignment_column(clear=True)
check('clearing final assignment does not crash', True)
w.rb_auto.setChecked(True)
w.swap_mode = 'partition'
w.swap_size_mib = 8192
parts = w.build_plan()['partitions']
check('swap follows root without overlapping',
      parts[2]['start_mib'] == parts[1]['start_mib'] + parts[1]['size_mib']
      and parts[2]['start_mib'] + parts[2]['size_mib'] == 32767)
check('swap uses the archinstall filesystem identifier',
      parts[2]['fs'] == 'linux-swap')
w._confirm = lambda *args: True
w.rb_enc_luks.setChecked(True)
w.rb_swap_part.setChecked(True)
w.validate_disk()
check('GUI rejects encryption with a swap partition',
      w.disk_status.text() == w.t['encrypt_swap'])
w.encrypt = True
try:
    w.build_plan()
    check('plan builder rejects encrypted swap partitions', False)
except ValueError:
    check('plan builder rejects encrypted swap partitions', True)
w.encrypt = False
w.rb_enc_none.setChecked(True)
w.rb_swap_file.setChecked(True)
w.username_edit.setText('testuser')
w.password_edit.setText('abcdef')
w.password2_edit.setText('abcdef')
w.hostname_edit.setText('bad hostname')
w.validate_user()
check('invalid hostname is rejected before review',
      w.user_status.text() == w.t['hostname_invalid'])
w.hostname_edit.setText('orinos-test')
for name in ('Name, Surname', 'Name:Surname', 'Name=Surname'):
    w.fullname_edit.setText(name)
    w.validate_user()
    check(f'GUI rejects invalid full name {name!r}',
          w.user_status.text() == w.t['fullname_invalid'])
w.fullname_edit.setText('علی رضایی')
w.validate_user()
check('GUI accepts Persian full name', w.stack.currentIndex() == 6)
for field, confirmation in ((w.password_edit, w.password2_edit),
                            (w.rootpass_edit, w.rootpass2_edit)):
    field.setText('test\x00password')
    confirmation.setText('test\x00password')
    w.validate_user()
    check('GUI rejects NUL in account passwords',
          w.user_status.text() == w.t['password_invalid'])
    field.setText('abcdef')
    confirmation.setText('abcdef')
w.fullname_edit.setText('<b>Example</b> & name')
w.build_summary()
check('review treats user input as text',
      '&lt;b&gt;Example&lt;/b&gt; &amp; name' in w.summary_label.text())
w.fullname_edit.clear()
with patch.object(oi, 'read_partitions', return_value=[
        oi.PartitionRow('/dev/test-b1', 512, 'vfat', '', '', 1),
        oi.PartitionRow('/dev/test-b2', 10000, 'ext4', '', '', 513)]):
    w.rb_manual.setChecked(True)
    w.created_partitions.clear()
    w.manual_assignments = {'/dev/test-b1': '/boot', '/dev/test-b2': '/'}
    w.rb_enc_luks.setChecked(True)
    w.enc_pass.setText('secret123')
    w.enc_pass2.setText('secret123')
    w.validate_disk()
    check('existing root encryption is rejected in the disk page',
          w.disk_status.text() == w.t['encrypt_existing'])
w.rb_auto.setChecked(True)
w.enc_pass.setText('test\x00password')
w.enc_pass2.setText('test\x00password')
w.validate_disk()
check('GUI rejects NUL in encryption passwords',
      w.disk_status.text() == w.t['password_invalid'])
w.rb_enc_none.setChecked(True)

check('Brazilian and Canadian layouts use XKB identifiers',
      ('br', 'Brazilian Portuguese') in oi.KEYBOARD_LAYOUTS and
      ('ca', 'Canadian French') in oi.KEYBOARD_LAYOUTS and
      not {'brai', 'canda'} & {code for code, _ in oi.KEYBOARD_LAYOUTS})
with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ):
    os.environ.pop('ORINOS_UPDATE_REPO_URL', None)
    w.net_online = True
    setting = Path(tmp) / 'update-repo-url'
    with patch.object(oi, 'UPDATE_REPO_CONFIG', setting), \
            patch.object(oi, 'repo_url_setting',
                         return_value='https://repo.example.test/orinos'):
        check('no hosted repository is enabled by default',
              'target_repo_url' not in w.build_plan())
        w.build_summary()
        check('summary explains snapshot when no repository is configured',
              w.t['repo_snapshot'] in w.summary_label.text())
        setting.write_text('https://example.test/orinos/$arch\n')
        check('baked repository setting survives a cleared environment',
              w.build_plan()['target_repo_url'] ==
               'https://example.test/orinos/$arch')
        w.net_online = False
        check('offline installation retains the pinned future update setting',
              w.build_plan()['target_repo_url'] == 'https://example.test/orinos/$arch')
        w.net_online = True
        w.build_summary()
        check('summary uses the same baked setting as the plan',
              w.t['repo_snapshot'] not in w.summary_label.text())
        os.environ['ORINOS_UPDATE_REPO_URL'] = 'https://override.test/repo'
        check('explicit direct-launch override takes precedence',
              w.build_plan()['target_repo_url'] == 'https://override.test/repo')
w.net_online = False
with patch.object(w, '_save_log'):
    w._on_finished(1)
    check('failed install displays failure on final page',
          w.done_text.text() == w.t['install_failed'])
    w._on_finished(-15)
    check('cancelled install displays cancellation',
          w.done_text.text() == w.t['cancelled'])
    w._on_finished(0)
    check('successful install displays success',
          w.done_text.text() == w.t['done_text'])

import tempfile
import json
with tempfile.TemporaryDirectory() as tmp:
    class WorkerStub:
        def __init__(self, *args):
            from unittest.mock import Mock
            self.log = Mock()
            self.stage = Mock()
            self.finished = Mock()
        def start(self):
            pass
    original_dump = json.dump
    modes = []
    def observe_dump(plan, fh):
        modes.append(os.fstat(fh.fileno()).st_mode & 0o777)
        original_dump(plan, fh)
    with patch.object(oi, 'InstallWorker', WorkerStub), \
            patch.object(oi.tempfile, 'tempdir', tmp), \
            patch.object(oi.json, 'dump', observe_dump):
        w.start_install()
        path = w._plan_file
        check('plan is private before writing secrets', modes == [0o600])
        w.start_install()
        check('repeated Install preserves the running plan and starts once',
              modes == [0o600] and w._plan_file == path)
        with patch.object(w, '_save_log'):
            w._on_finished(1)
        check('plan removed after failure', not os.path.exists(path))

# Plan creation must be transactional: no partial secret files, backend or
# progress page if creation, wrapping, writing or buffered close fails.
from contextlib import ExitStack
with tempfile.TemporaryDirectory() as tmp:
    original_fdopen = os.fdopen
    raw_fds = []

    def fail_fdopen(fd, *args, **kwargs):
        raw_fds.append(fd)
        raise OSError('simulated fdopen failure')

    def partial_dump(plan, fh):
        fh.write('{"password":"fixture-secret"')
        fh.flush()
        raise OSError('simulated disk full')

    class CloseFailure:
        def __init__(self, fd, *args, **kwargs):
            self.file = original_fdopen(fd, *args, **kwargs)
        def __enter__(self):
            return self.file
        def __exit__(self, *args):
            self.file.close()
            raise OSError('simulated buffered close failure')

    for failure in ('create', 'fdopen', 'write', 'close'):
        w.stack.setCurrentIndex(6)
        with ExitStack() as patches:
            patches.enter_context(patch.object(oi.tempfile, 'tempdir', tmp))
            worker = patches.enter_context(patch.object(oi, 'InstallWorker'))
            warning = patches.enter_context(
                patch.object(oi.QMessageBox, 'warning'))
            if failure == 'create':
                patches.enter_context(patch.object(
                    oi.tempfile, 'mkstemp', side_effect=OSError('no space')))
            elif failure == 'fdopen':
                patches.enter_context(patch.object(
                    oi.os, 'fdopen', side_effect=fail_fdopen))
            elif failure == 'write':
                patches.enter_context(patch.object(
                    oi.json, 'dump', side_effect=partial_dump))
            else:
                patches.enter_context(patch.object(
                    oi.os, 'fdopen', side_effect=CloseFailure))
            w.start_install()
            check(f'{failure} failure removes all partial plan files',
                  not list(Path(tmp).glob('orinos-plan-*'))
                  and w._plan_file is None)
            check(f'{failure} failure stays on review without a backend',
                  w.stack.currentIndex() == 6 and not w.install_running
                  and not worker.called)
            check(f'{failure} failure explains that installation has not started',
                  warning.call_args.args[2] == w.t['plan_write_failed'])
    for fd in raw_fds:
        try:
            os.fstat(fd)
            check('fdopen failure closes its raw descriptor', False)
        except OSError:
            check('fdopen failure closes its raw descriptor', True)
    with patch.object(oi.tempfile, 'tempdir', tmp), \
            patch.object(oi, 'InstallWorker', WorkerStub):
        w.start_install()
        check('installation can be retried after a plan write failure',
              w.install_running and w.stack.currentIndex() == 7)
        with patch.object(w, '_save_log'):
            w._on_finished(1)

# Cancellation must reach children as well as the backend.
import subprocess
import signal
child = (
    'import signal,sys; '
    'signal.signal(signal.SIGTERM, lambda *a: '
    '(print("child stopped", flush=True), sys.exit(0))); '
    'print("child ready", flush=True); signal.pause()')
parent = (
    'import subprocess,sys,signal; '
    f'subprocess.Popen([sys.executable, "-c", {child!r}]); signal.pause()')
worker = oi.InstallWorker([])
worker.proc = subprocess.Popen(
    [sys.executable, '-c', parent], stdout=subprocess.PIPE,
    text=True, start_new_session=True)
try:
    check('cancellation fixture ready',
          worker.proc.stdout.readline().strip() == 'child ready')
    worker.cancel()
    output, _ = worker.proc.communicate(timeout=5)
    check('cancel terminates the subprocess group', 'child stopped' in output)
finally:
    try:
        os.killpg(worker.proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass

print()
if failures:
    print(f'{len(failures)} FAILED: {failures}')
    sys.exit(1)
print('ALL GUI CHECKS PASS')
