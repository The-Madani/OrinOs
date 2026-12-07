"""Update, diagnostic privacy and read-only recovery checks with synthetic state."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'installer'), str(ROOT / 'packages/orinos-system')]
import system_tools as tools
from repository_trust import RepositoryTrust


class SystemTools(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def test_diagnostics_are_allowlisted_and_never_collect_journal_or_network_identity(self):
        calls = []
        def command(args):
            calls.append(args)
            if args[0] == 'pacman':
                return subprocess.CompletedProcess(args, 0, args[-1] + ' 1-1\n')
            return subprocess.CompletedProcess(args, 0, 'active\n')
        with patch.object(tools, 'command', side_effect=command), \
                patch.object(tools, 'read_text', return_value='MemTotal: 4096000 kB\nMemAvailable: 2048000 kB\n'):
            report = tools.diagnostics('synthetic-4g')
        self.assertEqual(set(report), {'format', 'profile', 'recorded_at', 'architecture', 'kernel',
                                      'cpu_threads', 'memory_kib', 'packages', 'services',
                                      'pressure', 'boot_monotonic_usec'})
        self.assertTrue(all(args[0] in ('pacman', 'systemctl') for args in calls))
        self.assertTrue(all(args[1] == '-Q' and args[2] in tools.PACKAGES
                            for args in calls if args[0] == 'pacman'))
        self.assertNotIn('journal', json.dumps(report))

    def test_report_creation_cannot_overwrite_an_existing_file_or_symlink(self):
        output = self.root / 'report'
        tools.write_private(output, '{}\n')
        self.assertEqual(output.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(FileExistsError):
            tools.write_private(output, 'replace')
        alias = self.root / 'alias'
        alias.symlink_to(output)
        with self.assertRaises(FileExistsError):
            tools.write_private(alias, 'replace')
        self.assertEqual(output.read_text(), '{}\n')

    def test_cpu_counters_do_not_double_count_guest_time(self):
        self.assertEqual(tools.cpu_counters('cpu  10 2 3 40 5 1 2 3 7 1\n'), (66, 45))

    def test_comparison_requires_matching_hardware_profile(self):
        report = {'format': 1, 'profile': 'fixture', 'architecture': 'x86_64', 'cpu_threads': 2,
                  'memory_kib': {'MemTotal': 4096, 'MemAvailable': 2048},
                  'boot_monotonic_usec': {}}
        with self.assertRaises(ValueError):
            tools.compare_reports(report, dict(report, cpu_threads=4))
        previous = dict(report, memory_kib={'MemTotal': 4096, 'MemAvailable': 1024})
        self.assertEqual(tools.compare_reports(report, previous)['MemAvailable_delta_kib'], 1024)

    def test_unsigned_or_http_remote_updates_are_refused(self):
        config = self.root / 'pacman.conf'
        for url, policy in (('https://example.invalid', 'Optional TrustedOnly'),
                            ('http://example.invalid', 'Required TrustedOnly')):
            config.write_text(f'[options]\n[orinos]\nSigLevel = {policy}\nServer = {url}\n')
            with self.assertRaises(ValueError), patch.object(tools, 'load_trust') as load:
                tools.validate_update_configuration(config)
            load.assert_not_called()

    def test_full_upgrade_keeps_pacman_interactive_and_never_refreshes_separately(self):
        args = SimpleNamespace(check=False, configure_repository=None)
        with patch.object(tools.os, 'geteuid', return_value=0), \
                patch.object(tools.Path, 'is_mount', return_value=False), \
                patch.object(tools, 'validate_update_configuration', return_value=None), \
                patch.object(tools.subprocess, 'run', return_value=SimpleNamespace(returncode=0)) as run:
            self.assertEqual(tools.update(args), 0)
        run.assert_called_once_with(['pacman', '-Syu'])

    def test_checkupdates_uses_a_separate_temporary_sync_database(self):
        args = SimpleNamespace(check=True, configure_repository=None)
        with patch.object(tools.Path, 'is_mount', return_value=False), \
                patch.object(tools, 'validate_update_configuration', return_value=None), \
                patch.object(tools.subprocess, 'run', return_value=SimpleNamespace(returncode=2)) as run:
            self.assertEqual(tools.update(args), 0)
        self.assertEqual(run.call_args.args[0], ['checkupdates'])
        self.assertNotEqual(run.call_args.kwargs['env']['CHECKUPDATES_DB'], '/var/lib/pacman')

    def test_wrong_enrollment_pin_leaves_configuration_and_keyring_alone(self):
        config = self.root / 'pacman.conf'
        config.write_text('[options]\n[orinos]\nServer = file:///snapshot\n')
        original = config.read_bytes()
        with patch.object(tools, 'load_trust', return_value=RepositoryTrust('A' * 40, b'fixture')), \
                patch.object(tools, 'install_pacman_trust') as install, \
                patch.object(tools, 'verify_remote_database') as verify:
            with self.assertRaisesRegex(ValueError, 'independently supplied'):
                tools.configure_repository('https://example.invalid', self.root, 'B' * 40, config)
        install.assert_not_called()
        verify.assert_not_called()
        self.assertEqual(config.read_bytes(), original)

    def test_recovery_inspection_has_no_repair_side_effects(self):
        (self.root / 'etc').mkdir()
        config = self.root / 'etc/fstab'
        config.write_text('UUID=fixture / ext4 defaults 0 1\n')
        with patch.object(tools, 'command', return_value=SimpleNamespace(returncode=1)) as run:
            report = tools.recovery_inspect(self.root)
        self.assertTrue(report['problems'])
        self.assertFalse(report['automatic_repairs_performed'])
        self.assertEqual(config.read_text(), 'UUID=fixture / ext4 defaults 0 1\n')
        self.assertEqual(run.call_args.args[0][0], 'findmnt')


if __name__ == '__main__':
    unittest.main(verbosity=2)
