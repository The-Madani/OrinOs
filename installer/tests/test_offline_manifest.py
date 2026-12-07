"""Reject damaged offline metadata before any package resolver can run."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import offline_repo


class OfflineManifest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.repo = Path(temporary.name)
        database = self.repo / 'orinos-offline.db'
        database.write_bytes(b'fixture database')
        (self.repo / 'orinos.db').symlink_to(database.name)
        self.filename = 'base-1-1-any.pkg.tar.zst'
        archive = self.repo / self.filename
        archive.write_bytes(b'fixture package')
        self.manifest = dict(
            format=1, requested=['base'], database_sha256=offline_repo.digest(database),
            packages=[dict(name='base', version='1-1', filename=self.filename,
                           size=archive.stat().st_size, sha256=offline_repo.digest(archive))])

    def save(self, value):
        (self.repo / 'manifest.json').write_text(json.dumps(value))

    def test_malformed_metadata_never_reaches_the_resolver(self):
        invalid = [None, [], {}, dict(self.manifest, format=True),
                   dict(self.manifest, requested='base'),
                   dict(self.manifest, requested=[]),
                   dict(self.manifest, requested=[None]),
                   dict(self.manifest, database_sha256='bad')]
        for packages in (None, {}, [], [None], [[]], ['package'], [{}]):
            invalid.append(dict(self.manifest, packages=packages))
        missing = deepcopy(self.manifest)
        missing.pop('packages')
        invalid.append(missing)
        for changes in ({'name': None}, {'version': []}, {'filename': '../../base.pkg.tar.zst'},
                        {'filename': 'bad\x00.pkg.tar.zst'}, {'size': True}, {'size': -1},
                        {'sha256': None}, {'sha256': 'not-a-hash'}):
            value = deepcopy(self.manifest)
            value['packages'][0].update(changes)
            invalid.append(value)
        duplicate = deepcopy(self.manifest)
        duplicate['packages'] *= 2
        invalid.append(duplicate)
        for index, value in enumerate(invalid):
            with self.subTest(index=index), patch.object(offline_repo, 'resolve_packages') as resolve:
                self.save(value)
                with self.assertRaises(ValueError):
                    offline_repo.verify_repository(self.repo)
                resolve.assert_not_called()

    def test_actual_pacman_database_must_match_the_verified_database(self):
        self.save(self.manifest)
        alias = self.repo / 'orinos.db'
        alias.unlink()
        alias.write_bytes(b'different package database')
        with patch.object(offline_repo, 'resolve_packages') as resolve:
            with self.assertRaisesRegex(ValueError, 'does not match'):
                offline_repo.verify_repository(self.repo)
            resolve.assert_not_called()

    def test_an_empty_explicit_request_does_not_use_manifest_defaults(self):
        self.save(self.manifest)
        with patch.object(offline_repo, 'resolve_packages') as resolve:
            with self.assertRaises(ValueError):
                offline_repo.verify_repository(self.repo, requested=[])
            resolve.assert_not_called()

    def test_matching_size_cannot_hide_a_corrupted_archive(self):
        self.save(self.manifest)
        (self.repo / self.filename).write_bytes(b'X' * self.manifest['packages'][0]['size'])
        with patch.object(offline_repo, 'resolve_packages',
                          return_value=[['base', '1-1', self.filename]]):
            with self.assertRaisesRegex(ValueError, 'damaged'):
                offline_repo.verify_repository(self.repo)


if __name__ == '__main__':
    unittest.main(verbosity=2)
