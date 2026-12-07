#!/usr/bin/env python3
"""Regression tests for the local-only ISO package repository builder."""
import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch


REPO = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    'iso_build_repo', REPO / 'packages/build-iso-build-repo.py')
builder = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(builder)


class IsoBuildRepository(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / 'profiles/common').mkdir(parents=True)
        (self.root / 'profiles/desktop').mkdir(parents=True)
        (self.root / 'profiles/common/packages.x86_64').write_text(
            'base\norinos-installer\n')
        (self.root / 'profiles/desktop/packages.x86_64').write_text(
            'plasma\nbase\n')
        self.sync = self.root / 'sync'
        self.sync.mkdir()
        (self.sync / 'core.db').write_bytes(b'core db')
        (self.sync / 'extra.db').write_bytes(b'extra db')
        self.orinos = self.root / 'orinos'
        self.orinos.mkdir()
        (self.orinos / 'orinos.db').write_bytes(b'orinos db')
        self.cache = self.root / 'cache'
        self.cache.mkdir()
        self.output = self.root / 'published'

    def tearDown(self):
        self.temp.cleanup()

    def test_profile_packages_merge_layers_and_deduplicate(self):
        with patch.object(builder, 'ROOT', self.root):
            self.assertEqual(builder.profile_packages('desktop'),
                             ['base', 'orinos-installer', 'plasma'])

    def test_config_uses_local_databases_without_network_servers(self):
        config = builder.pacman_config(self.sync, self.orinos)
        self.assertIn('[orinos]\nSigLevel = Optional\n'
                      f'Server = file://{self.orinos.resolve()}', config)
        self.assertIn('[core]\nSigLevel = Optional\n'
                      'Server = file:///unused/core/os/$arch', config)
        self.assertNotIn('https://', config)

    def test_publishes_only_resolved_archives_and_prefers_orinos_package(self):
        rows = [
            ['base', '3-3', 'base-3-3-any.pkg.tar.zst'],
            ['orinos-installer', '0.1.0-26',
             'orinos-installer-0.1.0-26-any.pkg.tar.zst'],
        ]
        base = self.cache / rows[0][2]
        base.write_bytes(b'base archive')
        custom = self.orinos / rows[1][2]
        custom.write_bytes(b'current OrinOs archive')
        (self.cache / rows[1][2]).write_bytes(b'stale cached copy')
        (self.cache / (rows[0][2] + '.sig')).write_bytes(b'not a package')
        (self.cache / 'unselected-1-any.pkg.tar.zst').write_bytes(b'extra')

        self.output.mkdir()
        (self.output / 'old-snapshot').write_text('keep until publish succeeds')

        def repo_add(command, **kwargs):
            Path(command[1]).write_bytes(b'generated database')
            return subprocess.CompletedProcess(command, 0)

        with patch.object(builder, 'ROOT', self.root), \
                patch.object(builder, 'resolve_packages', return_value=rows), \
                patch.object(builder.subprocess, 'run', side_effect=repo_add):
            builder.build(self.output, 'desktop', [self.cache], self.sync,
                          self.orinos)

        self.assertFalse((self.output / 'old-snapshot').exists())
        self.assertEqual((self.output / rows[0][2]).resolve(), base.resolve())
        self.assertEqual((self.output / rows[1][2]).resolve(), custom.resolve())
        self.assertEqual((self.output / rows[1][2]).read_bytes(),
                         b'current OrinOs archive')
        self.assertFalse((self.output / (rows[0][2] + '.sig')).exists())
        self.assertFalse((self.output / 'unselected-1-any.pkg.tar.zst').exists())
        self.assertTrue((self.output / 'orinos-build.db').is_symlink())

    def test_missing_archive_does_not_replace_published_repository(self):
        rows = [['base', '3-3', 'base-3-3-any.pkg.tar.zst']]
        self.output.mkdir()
        marker = self.output / 'old-snapshot'
        marker.write_text('preserve')
        with patch.object(builder, 'ROOT', self.root), \
                patch.object(builder, 'resolve_packages', return_value=rows):
            with self.assertRaisesRegex(ValueError, 'no downloads were attempted'):
                builder.build(self.output, 'desktop', [self.cache], self.sync,
                              self.orinos)
        self.assertEqual(marker.read_text(), 'preserve')

    def test_an_active_iso_reader_stops_repository_replacement(self):
        with builder.repository_lock(builder.lock_path(self.output), shared=True), \
                patch.object(builder, 'ROOT', self.root), \
                patch.object(builder, 'resolve_packages') as resolve:
            with self.assertRaisesRegex(ValueError, 'in use'):
                builder.build(self.output, 'desktop', [self.cache], self.sync, self.orinos)
            resolve.assert_not_called()

    def test_resolver_is_read_only_and_never_syncs(self):
        result = subprocess.CompletedProcess(
            ['pacman'], 0, 'base\t3-3\tbase-3-3-any.pkg.tar.zst\n', '')
        with patch.object(builder.subprocess, 'run', return_value=result) as run:
            rows = builder.resolve_packages('pacman.conf', 'db', ['base'])
        self.assertEqual(rows, [['base', '3-3', 'base-3-3-any.pkg.tar.zst']])
        command = run.call_args.args[0]
        self.assertIn('-Sp', command)
        self.assertNotIn('-Sy', command)
        self.assertNotIn('-Syy', command)


if __name__ == '__main__':
    unittest.main(verbosity=2)
