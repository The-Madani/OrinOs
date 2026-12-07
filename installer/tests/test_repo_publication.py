"""Repository transactions must survive concurrency and failed rollback."""
import importlib.util
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location(
    'repository_support', Path(__file__).resolve().parents[2] / 'packages/repo_support.py')
support = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(support)


class RepositoryPublication(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.output = self.root / 'published'
        self.output.mkdir()
        (self.output / 'old').write_text('previous snapshot')
        self.stage = self.root / 'new'
        self.stage.mkdir()
        (self.stage / 'new').write_text('new snapshot')

    def test_readers_share_a_lock_and_block_replacement(self):
        lock = support.lock_path(self.output)
        with support.repository_lock(lock, shared=True):
            with support.repository_lock(lock, shared=True):
                with self.assertRaisesRegex(ValueError, 'in use'):
                    with support.repository_lock(lock):
                        self.fail('a publisher acquired an active reader lock')
        with support.repository_lock(lock):
            with self.assertRaisesRegex(ValueError, 'in use'):
                with support.repository_lock(lock, shared=True):
                    self.fail('a reader acquired an active publisher lock')

    def test_lock_never_follows_a_symlink(self):
        lock = self.root / 'lock'
        lock.symlink_to(self.output / 'old')
        with self.assertRaises(OSError):
            with support.repository_lock(lock):
                self.fail('lock followed a symlink')
        self.assertEqual((self.output / 'old').read_text(), 'previous snapshot')

    def test_success_replaces_the_snapshot_and_removes_only_its_backup(self):
        unrelated = self.root / 'user-file'
        unrelated.write_text('keep')
        support.publish_repository(self.stage, self.output)
        self.assertEqual((self.output / 'new').read_text(), 'new snapshot')
        self.assertFalse((self.output / 'old').exists())
        self.assertFalse(list(self.root.glob('.published-previous-*')))
        self.assertEqual(unrelated.read_text(), 'keep')

    def test_failed_publish_restores_the_previous_snapshot(self):
        rename = Path.rename

        def fail_publication(path, destination):
            if path == self.stage:
                raise OSError('fixture publication failure')
            return rename(path, destination)

        with patch.object(Path, 'rename', fail_publication):
            with self.assertRaisesRegex(OSError, 'publication failure'):
                support.publish_repository(self.stage, self.output)
        self.assertEqual((self.output / 'old').read_text(), 'previous snapshot')
        self.assertFalse(list(self.root.glob('.published-previous-*')))

    def test_failed_rollback_survives_temporary_build_cleanup(self):
        rename = Path.rename
        with tempfile.TemporaryDirectory(dir=self.root) as temporary:
            disposable = Path(temporary) / 'repository'
            disposable.mkdir()

            def fail_both(path, destination):
                if path == disposable or path.name.startswith('.published-previous-'):
                    raise OSError('fixture rename failure')
                return rename(path, destination)

            with patch.object(Path, 'rename', fail_both):
                with self.assertRaisesRegex(OSError, 'is preserved at'):
                    support.publish_repository(disposable, self.output)
        backups = list(self.root.glob('.published-previous-*'))
        self.assertEqual(len(backups), 1)
        self.assertEqual((backups[0] / 'old').read_text(), 'previous snapshot')

    def test_output_cannot_replace_its_inputs_or_follow_a_link(self):
        for output, source in ((self.root, self.stage), (self.stage / 'nested', self.stage)):
            with self.subTest(output=output), self.assertRaisesRegex(ValueError, 'overlaps'):
                support.validate_output(output, [source])
        link = self.root / 'output-link'
        link.symlink_to(self.output)
        with self.assertRaisesRegex(ValueError, 'symlink'):
            support.validate_output(link, [])

    def test_a_nested_mount_blocks_publication(self):
        mounts = f'1 0 0:1 / {self.output}/nested rw - tmpfs tmpfs rw\n'
        with patch.object(Path, 'read_text', return_value=mounts):
            with self.assertRaisesRegex(ValueError, 'mounted filesystem'):
                support.validate_output(self.output, [])
        self.assertTrue((self.output / 'old').is_file())

    def test_disk_space_is_checked_before_staging_archives(self):
        with patch.object(support.shutil, 'disk_usage', return_value=SimpleNamespace(free=1)):
            with self.assertRaisesRegex(ValueError, 'Not enough free space'):
                support.require_space(self.root, 1024)


if __name__ == '__main__':
    unittest.main(verbosity=2)
