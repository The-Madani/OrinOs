"""Release staging failure and download-integrity checks with tiny fixture files."""
from contextlib import ExitStack, redirect_stdout
import fcntl
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location(
    'release_assets', Path(__file__).resolve().parents[2] / 'scripts/prepare-release.py')
release = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(release)


class ReleaseAssets(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / 'docs').mkdir()
        (self.root / 'docs/RELEASE-NOTES.md').write_text('Fixture release notes\n')
        self.iso = self.root / 'orinos-desktop-fixture-x86_64.iso'
        self.data = b'\x00OrinOs fixture image\xff'
        self.iso.write_bytes(self.data)
        self.packages = self.root / 'packages.txt'
        self.packages.write_text('base 1-1\n')
        self.output = self.root / 'release'
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(release, 'ROOT', self.root))
        stack.enter_context(patch.object(release, 'PART_BYTES', 8))
        stack.enter_context(patch.object(release.subprocess, 'run', return_value=
                                        subprocess.CompletedProcess(['git'], 0, 'a' * 40 + '\n')))
        stack.enter_context(redirect_stdout(io.StringIO()))

    def prepare(self):
        release.prepare(self.iso, '2026.12-rc1', 'a' * 40, self.output, self.packages)

    def test_parts_reconstruct_the_input_and_all_download_checksums_match(self):
        self.prepare()
        manifest = json.loads((self.output / 'release.json').read_text())
        parts = [self.output / asset['name'] for asset in manifest['assets']]
        self.assertEqual(b''.join(path.read_bytes() for path in parts), self.data)
        self.assertTrue(all(path.stat().st_size <= 8 for path in parts))
        self.assertEqual(manifest['iso']['sha256'], hashlib.sha256(self.data).hexdigest())
        self.assertEqual(manifest['iso']['bytes'], len(self.data))
        for line in (self.output / 'SHA256SUMS').read_text().splitlines():
            checksum, filename = line.split('  ', 1)
            self.assertEqual(checksum, hashlib.sha256((self.output / filename).read_bytes()).hexdigest())
        self.assertEqual(self.iso.read_bytes(), self.data)

    def test_insufficient_space_fails_before_staging_or_copying(self):
        with patch.object(release.shutil, 'disk_usage', return_value=SimpleNamespace(free=0)), \
                patch.object(release.tempfile, 'mkdtemp') as create_stage:
            with self.assertRaisesRegex(ValueError, 'Not enough free space'):
                self.prepare()
            create_stage.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_failed_publication_preserves_completed_assets(self):
        with patch.object(Path, 'rename', side_effect=OSError('fixture rename failure')):
            with self.assertRaisesRegex(OSError, 'Completed assets are preserved'):
                self.prepare()
        self.assertFalse(self.output.exists())
        stages = list(self.root.glob('.release-*'))
        self.assertEqual(len(stages), 1)
        self.assertTrue((stages[0] / 'SHA256SUMS').is_file())
        manifest = json.loads((stages[0] / 'release.json').read_text())
        self.assertEqual(b''.join((stages[0] / part['name']).read_bytes()
                                  for part in manifest['assets']), self.data)

    def test_failed_preparation_leaves_no_partial_output(self):
        with patch.object(release.shutil, 'copyfile', side_effect=OSError('fixture copy failure')):
            with self.assertRaisesRegex(OSError, 'fixture copy failure'):
                self.prepare()
        self.assertFalse(self.output.exists())
        self.assertFalse(list(self.root.glob('.release-*')))

    def test_existing_output_or_broken_symlink_is_preserved(self):
        self.output.mkdir()
        marker = self.output / 'user-file'
        marker.write_text('keep')
        with self.assertRaisesRegex(ValueError, 'Output already exists'):
            self.prepare()
        self.assertEqual(marker.read_text(), 'keep')
        marker.unlink()
        self.output.rmdir()
        self.output.symlink_to(self.root / 'absent')
        with self.assertRaisesRegex(ValueError, 'Output already exists'):
            self.prepare()
        self.assertTrue(self.output.is_symlink())

    def test_a_concurrent_preparation_cannot_publish_the_same_output(self):
        with (self.root / '.orinos-release.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaisesRegex(ValueError, 'Another release preparation'):
                self.prepare()
        self.assertFalse(self.output.exists())


if __name__ == '__main__':
    unittest.main(verbosity=2)
