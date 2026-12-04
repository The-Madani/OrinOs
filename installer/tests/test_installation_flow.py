"""Exercise failures at the disk-write boundary, with no real target disk."""
from contextlib import ExitStack, redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from backend_fixture import load_backend

backend = load_backend()


class InstallationFlow(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.plan = {
            'disk': '/dev/test-a', 'wipe': True, 'user': 'orinos_audit_qa',
            'password': 'synthetic-test-password', 'hostname': 'orinos-test',
            'repo_url': 'https://example.test/repo',
            'partitions': [
                {'kind': 'create', 'start_mib': 1, 'size_mib': 512,
                 'fs': 'fat32', 'mountpoint': '/boot'},
                {'kind': 'create', 'start_mib': 513, 'size_mib': 0,
                 'fs': 'ext4', 'mountpoint': '/'}],
        }

    def load_plan(self, **changes):
        path = self.root / 'plan.json'
        path.write_text(json.dumps(dict(self.plan, **changes)))
        return backend.load_plan(path)

    def main_context(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(backend.os, 'geteuid', return_value=0))
        stack.enter_context(patch.object(backend.signal, 'signal'))
        stack.enter_context(patch.object(backend.sys, 'argv',
                                        ['install.py', 'synthetic-plan.json']))
        stack.enter_context(patch.object(backend, 'INSTALL_LOCK_PATH',
                                        self.root / 'installer.lock', create=True))
        state = {}
        for name, result in (
                ('load_plan', self.load_plan()), ('preflight', 'uefi'),
                ('load_installation_library', None),
                ('check_not_busy', None),
                ('build_disk_layout', object()), ('FilesystemHandler', MagicMock()),
                ('MirrorListHandler', object()), ('create_mirror_config', object()),
                ('_install', None), ('unmount_all', None)):
            state[name] = stack.enter_context(
                patch.object(backend, name, return_value=result))
        stack.enter_context(redirect_stdout(io.StringIO()))
        stack.enter_context(redirect_stderr(io.StringIO()))
        return state

    def test_bad_plan_is_a_refusal_before_disk_work(self):
        state = self.main_context()
        state['load_plan'].side_effect = ValueError('invalid plan')
        with self.assertRaises(SystemExit) as result:
            backend.main()
        self.assertEqual(result.exception.code, 2)
        state['FilesystemHandler'].assert_not_called()

    def test_bad_layout_is_a_refusal_before_disk_work(self):
        state = self.main_context()
        state['build_disk_layout'].side_effect = ValueError('overlapping partitions')
        with self.assertRaises(SystemExit) as result:
            backend.main()
        self.assertEqual(result.exception.code, 2)
        state['FilesystemHandler'].assert_not_called()

    def test_mirror_failure_happens_before_formatting(self):
        state = self.main_context()
        state['MirrorListHandler'].side_effect = ValueError('mirror configuration')
        with self.assertRaises(SystemExit) as result:
            backend.main()
        self.assertEqual(result.exception.code, 2)
        state['FilesystemHandler'].return_value.perform_filesystem_operations.assert_not_called()
        state['_install'].assert_not_called()

    def test_repository_configuration_failure_happens_before_formatting(self):
        state = self.main_context()
        state['create_mirror_config'].side_effect = ValueError('repository configuration')
        with self.assertRaises(SystemExit) as result:
            backend.main()
        self.assertEqual(result.exception.code, 2)
        state['FilesystemHandler'].return_value.perform_filesystem_operations.assert_not_called()

    def test_success_also_unmounts_the_target(self):
        state = self.main_context()
        backend.main()
        state['_install'].assert_called_once()
        state['unmount_all'].assert_called_once_with(Path('/mnt'), strict=True)

    def test_local_repository_variables_match_preflight_and_target_copy(self):
        state = self.main_context()
        state['load_plan'].return_value['repo_url'] = 'file:///$repo-repo/$arch'
        backend.main()
        state['create_mirror_config'].assert_called_once_with(
            'file:///orinos-repo/x86_64')
        self.assertEqual(state['_install'].call_args.args[4],
                         'file:///orinos-repo/x86_64')

    def test_offline_target_config_preserves_arch_repositories(self):
        original = ('[options]\nArchitecture = auto\n'
                    '[core]\nInclude = /etc/pacman.d/mirrorlist\n'
                    '[orinos]\nServer = https://old.example\n'
                    '[extra]\nInclude = /etc/pacman.d/mirrorlist\n')
        configured = backend.target_pacman_config(
            original, 'file:///opt/orinos-offline/x86_64')
        self.assertIn('[core]\nInclude = /etc/pacman.d/mirrorlist', configured)
        self.assertIn('[extra]\nInclude = /etc/pacman.d/mirrorlist', configured)
        self.assertEqual(configured.count('[orinos]'), 1)
        self.assertIn('Server = file:///opt/orinos-offline/x86_64', configured)
        self.assertNotIn('old.example', configured)

    def test_temporary_offline_pacman_config_is_restored_even_on_error(self):
        config = self.root / 'pacman.conf'
        original = '[options]\nArchitecture = auto\n[core]\nInclude = mirrors\n'
        config.write_text(original)
        with self.assertRaisesRegex(RuntimeError, 'fixture'):
            with backend.preserve_live_pacman_config(True, config) as saved:
                self.assertEqual(saved, original)
                config.write_text('[orinos]\nServer = file:///offline\n')
                raise RuntimeError('fixture')
        self.assertEqual(config.read_text(), original)

    def test_offline_archives_are_copied_to_the_mounted_target(self):
        class StopAfterRepositoryCopy(Exception):
            pass

        repository = self.root / 'live/opt/orinos-offline/x86_64'
        repository.mkdir(parents=True)
        (repository / 'orinos-offline.db').write_bytes(b'synthetic database')
        (repository / 'orinos.db').symlink_to('orinos-offline.db')
        (repository / 'fixture.pkg.tar.zst').write_bytes(b'synthetic archive')
        live_config = self.root / 'live-pacman.conf'
        target = self.root / 'target'
        plan = self.load_plan(install_mode='offline', repo_url=repository.as_uri())
        installation = MagicMock(target=target)
        installation.mount_ordered_layout.side_effect = target.mkdir
        installation.minimal_installation.side_effect = StopAfterRepositoryCopy
        factory = MagicMock()
        factory.return_value.__enter__.return_value = installation
        factory.return_value.__exit__.return_value = False

        def local_path(value):
            return live_config if value == '/etc/pacman.conf' else Path(value)

        with patch.object(backend, 'Installer', factory), \
                patch.object(backend, 'Path', side_effect=local_path), \
                self.assertRaises(StopAfterRepositoryCopy):
            backend._install(plan, object(), object(), object(),
                             plan['repo_url'], target, 'uefi')

        configured = backend.target_pacman_config('[options]\n', plan['repo_url'])
        server = configured.split('Server = file://', 1)[1].strip()
        installed = target / Path(server).relative_to('/')
        self.assertEqual((installed / 'orinos.db').read_bytes(), b'synthetic database')
        self.assertEqual((installed / 'fixture.pkg.tar.zst').read_bytes(),
                         b'synthetic archive')
        self.assertIn(f'Server = {repository.as_uri()}\n', live_config.read_text())
        self.assertFalse((target / 'orinos-offline').exists())

    def test_cleanup_failure_cannot_report_success(self):
        state = self.main_context()
        state['unmount_all'].side_effect = RuntimeError('target still mounted')
        with patch.object(backend, 'stage') as stage, self.assertRaises(RuntimeError):
            backend.main()
        self.assertNotIn(('done',), [call.args for call in stage.call_args_list])

    def test_grub_identity_and_dual_boot_keep_other_settings(self):
        config = self.root / 'etc/default/grub'
        config.parent.mkdir(parents=True)
        config.write_text('GRUB_DISTRIBUTOR="Arch"\nGRUB_TIMEOUT=7\n'
                          'GRUB_CMDLINE_LINUX="quiet"\nGRUB_DISABLE_OS_PROBER=true\n')
        backend.configure_grub_identity(self.root, dual_boot=True)
        first = config.read_text()
        backend.configure_grub_identity(self.root, dual_boot=True)
        self.assertEqual(config.read_text(), first)
        self.assertIn('GRUB_DISABLE_OS_PROBER=false\n', first)
        self.assertIn('GRUB_TIMEOUT=7\n', first)
        self.assertIn('GRUB_CMDLINE_LINUX="quiet"\n', first)
        self.assertIn('GRUB_DISTRIBUTOR="OrinOs"\n', first)
        self.assertIn('orinos-grub.png', first)
        self.assertIn('os-prober', backend.BASE_PACKAGES)

    def test_failed_installation_unmounts_the_target(self):
        state = self.main_context()
        state['_install'].side_effect = RuntimeError('synthetic package failure')
        with self.assertRaises(RuntimeError):
            backend.main()
        state['unmount_all'].assert_called_once_with(Path('/mnt'))

    def test_preflight_refusal_does_not_unmount_other_work(self):
        state = self.main_context()
        state['preflight'].side_effect = backend.PreflightError('busy target')
        with self.assertRaises(SystemExit) as result:
            backend.main()
        self.assertEqual(result.exception.code, 2)
        state['unmount_all'].assert_not_called()

    def test_format_failure_and_interruption_also_clean_up(self):
        for error in (OSError('format failed'), KeyboardInterrupt()):
            with self.subTest(error=type(error).__name__):
                state = self.main_context()
                state['FilesystemHandler'].return_value.perform_filesystem_operations.side_effect = error
                with self.assertRaises(type(error)):
                    backend.main()
                state['unmount_all'].assert_called_once_with(Path('/mnt'))
                state['_install'].assert_not_called()

    def test_a_second_main_never_runs_preflight_or_cleanup(self):
        state = self.main_context()
        with backend.installation_lock(), self.assertRaises(SystemExit) as result:
            backend.main()
        self.assertEqual(result.exception.code, 2)
        state['preflight'].assert_not_called()
        state['load_installation_library'].assert_not_called()
        state['unmount_all'].assert_not_called()

    def test_library_scanning_starts_only_after_preflight_under_lock(self):
        state = self.main_context()

        def load_library():
            state['preflight'].assert_called_once()
            with self.assertRaises(backend.PreflightError):
                with backend.installation_lock():
                    self.fail('library imports must be serialized too')

        state['load_installation_library'].side_effect = load_library
        backend.main()
        state['load_installation_library'].assert_called_once()

    def test_disk_that_becomes_busy_during_preparation_is_not_formatted(self):
        state = self.main_context()
        state['check_not_busy'].side_effect = backend.PreflightError('automounted')
        with self.assertRaises(SystemExit) as result:
            backend.main()
        self.assertEqual(result.exception.code, 2)
        state['FilesystemHandler'].return_value.perform_filesystem_operations.assert_not_called()
        state['unmount_all'].assert_not_called()

    def test_importing_backend_does_not_scan_disks(self):
        command = ('import importlib.util, sys; '
                   's=importlib.util.spec_from_file_location("backend", sys.argv[1]); '
                   'm=importlib.util.module_from_spec(s); s.loader.exec_module(m); '
                   'assert not any(n.startswith("archinstall") for n in sys.modules)')
        result = subprocess.run([sys.executable, '-c', command, backend.__file__],
                                capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_lock_covers_cleanup_and_releases_after_failure(self):
        state = self.main_context()

        def cleanup(*args, **kwargs):
            with self.assertRaises(backend.PreflightError):
                with backend.installation_lock():
                    self.fail('cleanup must still own the installer lock')

        state['unmount_all'].side_effect = cleanup
        state['_install'].side_effect = RuntimeError('synthetic failure')
        with self.assertRaises(RuntimeError):
            backend.main()
        with backend.installation_lock():
            pass

    def test_installer_lock_is_exclusive_and_released(self):
        with patch.object(backend, 'INSTALL_LOCK_PATH', self.root / 'installer.lock',
                          create=True):
            with backend.installation_lock():
                with self.assertRaises(backend.PreflightError):
                    with backend.installation_lock():
                        self.fail('a second installer acquired the lock')
            with backend.installation_lock():
                pass

    def test_lock_blocks_an_independent_process(self):
        lock = self.root / 'installer.lock'
        command = [sys.executable, '-c',
                   'import fcntl,sys; f=open(sys.argv[1], "r+"); '
                   'fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)', str(lock)]
        with patch.object(backend, 'INSTALL_LOCK_PATH', lock):
            with backend.installation_lock():
                result = subprocess.run(command, capture_output=True, timeout=5)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(b'BlockingIOError', result.stderr)
            self.assertEqual(subprocess.run(
                command, capture_output=True, timeout=5).returncode, 0)

    def test_installer_lock_rejects_a_symlink(self):
        destination = self.root / 'unrelated-file'
        destination.write_text('leave this intact')
        lock = self.root / 'installer.lock'
        lock.symlink_to(destination)
        with patch.object(backend, 'INSTALL_LOCK_PATH', lock, create=True):
            with self.assertRaises(backend.PreflightError):
                with backend.installation_lock():
                    self.fail('the lock followed a symlink')
        self.assertEqual(destination.read_text(), 'leave this intact')

    def test_lock_rejects_a_fifo_without_blocking(self):
        lock = self.root / 'installer.lock'
        os.mkfifo(lock)
        with patch.object(backend, 'INSTALL_LOCK_PATH', lock):
            with self.assertRaises(backend.PreflightError):
                with backend.installation_lock():
                    self.fail('a FIFO cannot be a process lock')

    def test_invalid_repository_urls_are_rejected(self):
        for url in ('https://', 'http://example.test:bad/repo',
                    'https://user:password@example.test/repo',
                    'https://example.test/repo\nSigLevel = Never',
                    'https://example.test/repo?query',
                    'https://example.test/repo#fragment',
                    'file:///', 'file:///repo/../../mnt', 'file:///repo/%00',
                    'file://remote-host/repo'):
            with self.subTest(url=url), self.assertRaises(ValueError):
                self.load_plan(repo_url=url)

    def test_invalid_values_do_not_reach_installation(self):
        for changes in ({'password': 'test\x00password'},
                        {'root_password': 'test\x00password'},
                        {'encryption': {'password': 'test\x00password'}},
                        {'encryption': {'password': 'test\npassword'}},
                        {'disk': '/dev/test-a\n'},
                        {'disk': '/dev/../ordinary-file'},
                        {'disk_label': {'unexpected': 'object'}},
                        {'disk_label': 'label\nnext-line'},
                        {'desktop': []},
                        {'full_name': 'Name\x00Surname'},
                        {'timezone': 'Nowhere/Unknown'}):
            with self.subTest(changes=list(changes)), self.assertRaises(ValueError):
                self.load_plan(**changes)

    def test_regular_files_are_not_installation_disks(self):
        file = self.root / 'ordinary-file'
        file.write_text('not a disk')
        with self.assertRaises(backend.PreflightError):
            backend.check_target_disk(str(file))

    def test_partitions_and_read_only_disks_are_rejected(self):
        for output in ('part 0\n', 'disk 1\n', '', 'disk\n', 'disk 0\ndisk 0\n'):
            with self.subTest(output=output), \
                    patch.object(Path, 'is_block_device', return_value=True), \
                    patch.object(backend, 'run', return_value=SimpleNamespace(
                        returncode=0, stdout=output, stderr='')):
                with self.assertRaises(backend.PreflightError):
                    backend.check_target_disk('/dev/test-a')

    def test_writable_whole_disk_is_accepted(self):
        with patch.object(Path, 'is_block_device', return_value=True), \
                patch.object(backend, 'run', return_value=SimpleNamespace(
                    returncode=0, stdout='disk 0\n', stderr='')):
            backend.check_target_disk('/dev/test-a')

    def test_mounted_or_symlinked_target_is_rejected(self):
        with patch.object(Path, 'is_mount', return_value=True):
            with self.assertRaises(backend.PreflightError):
                backend.check_target_empty(self.root)
        link = self.root / 'mnt'
        link.symlink_to(self.root / 'absent')
        with self.assertRaises(backend.PreflightError):
            backend.check_target_empty(link)

    def test_failed_unmount_is_fatal_only_on_success_path(self):
        with patch.object(backend, 'run', return_value=SimpleNamespace(returncode=0)), \
                patch.object(backend.subprocess, 'run', return_value=SimpleNamespace(
                    returncode=32, stderr='device busy')):
            with self.assertRaisesRegex(RuntimeError, 'device busy'):
                backend.unmount_all(self.root, strict=True)
            with redirect_stderr(io.StringIO()) as errors:
                backend.unmount_all(self.root)
            self.assertIn('device busy', errors.getvalue())

    def test_cleanup_skips_a_target_that_was_never_mounted(self):
        with patch.object(backend, 'run', return_value=SimpleNamespace(returncode=1)), \
                patch.object(backend.subprocess, 'run') as unmount:
            backend.unmount_all(self.root, strict=True)
            unmount.assert_not_called()

    def test_an_empty_busy_check_does_not_pass(self):
        with patch.object(backend, 'run', return_value=SimpleNamespace(
                returncode=0, stdout='', stderr='')):
            with self.assertRaises(backend.PreflightError):
                backend.check_not_busy('/dev/test-a')

    def test_verification_rejects_empty_or_directory_boot_files(self):
        for directory in ('boot/EFI/GRUB', 'boot/grub/x86_64-efi', 'etc',
                          'home/orinos_audit_qa'):
            (self.root / directory).mkdir(parents=True, exist_ok=True)
        (self.root / 'etc/fstab').write_text(
            'UUID=root / ext4 defaults 0 1\nUUID=boot /boot vfat defaults 0 2\n')
        files = ('boot/vmlinuz-linux', 'boot/initramfs-linux.img',
                 'boot/grub/grub.cfg', 'boot/EFI/GRUB/grubx64.efi')
        for filename in files:
            (self.root / filename).write_bytes(b'synthetic-artifact')
        plan = self.load_plan()
        for filename in files:
            path = self.root / filename
            for directory in (False, True):
                with self.subTest(filename=filename, directory=directory):
                    path.unlink()
                    if directory:
                        path.mkdir()
                    else:
                        path.touch()
                    with self.assertRaisesRegex(RuntimeError, 'missing or empty'):
                        backend.verify_install(plan, self.root, 'uefi')
                    if directory:
                        path.rmdir()
                    path.write_bytes(b'synthetic-artifact')

    def test_selected_console_keymap_is_set_before_initramfs_generation(self):
        class StopBeforeBaseInstall(Exception):
            pass

        plan = self.load_plan(keyboard='de', locale='de_DE.UTF-8')
        installation = MagicMock(target=self.root)
        installation.minimal_installation.side_effect = StopBeforeBaseInstall
        factory = MagicMock()
        factory.return_value.__enter__.return_value = installation
        factory.return_value.__exit__.return_value = False
        with patch.object(backend, 'Installer', factory), \
                self.assertRaises(StopBeforeBaseInstall):
            backend._install(plan, object(), object(), object(),
                             plan['repo_url'], self.root, 'uefi')
        locale = installation.minimal_installation.call_args.kwargs.get('locale_config')
        self.assertIsNotNone(locale, 'the library otherwise builds with its default keymap')
        self.assertEqual(locale.kb_layout, 'de')
        self.assertEqual(locale.sys_lang, 'de_DE.UTF-8')


if __name__ == '__main__':
    unittest.main(verbosity=2)
