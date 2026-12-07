"""Real isolated GnuPG checks; keys are disposable fixtures, never the user's keys."""
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'installer'))
import repository_trust as trust


class RepositorySignatures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix='orinos-signature-fixture-')
        cls.root = Path(cls.temporary.name)
        cls.keyring = cls.root / 'keys'
        cls.keyring.mkdir(mode=0o700)
        cls.gpg('--quick-generate-key', 'OrinOs fixture <fixture@example.invalid>',
                'ed25519', 'cert', '1d')
        rows = cls.gpg('--with-colons', '--list-keys').stdout.decode().splitlines()
        cls.fingerprint = next(row.split(':')[9] for row in rows if row.startswith('fpr:'))
        cls.gpg('--quick-add-key', cls.fingerprint, 'ed25519', 'sign', '1d')
        cls.public = cls.gpg('--armor', '--export', cls.fingerprint).stdout
        cls.pinned = trust.validate_public_key(cls.public, cls.fingerprint)

    @classmethod
    def tearDownClass(cls):
        subprocess.run(['gpgconf', '--homedir', str(cls.keyring), '--kill', 'all'],
                       capture_output=True, check=False)
        cls.temporary.cleanup()

    @classmethod
    def gpg(cls, *args):
        return subprocess.run(['gpg', '--homedir', str(cls.keyring), '--batch',
                               '--pinentry-mode', 'loopback', '--passphrase', '', *args],
                              check=True, capture_output=True, timeout=30)

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=self.root)
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)
        self.database = self.work / 'orinos.db'
        self.database.write_bytes(b'fixture database\n')
        self.gpg('--local-user', self.fingerprint, '--detach-sign', str(self.database))
        self.signature = Path(str(self.database) + '.sig')

    def test_signing_subkey_is_accepted_through_its_pinned_primary_key(self):
        trust.verify_detached(self.database, self.signature, self.pinned)

    def test_tampering_is_rejected(self):
        self.database.write_bytes(b'tampered fixture\n')
        with self.assertRaises(subprocess.CalledProcessError):
            trust.verify_detached(self.database, self.signature, self.pinned)

    def test_an_unknown_primary_fingerprint_cannot_be_enrolled(self):
        with self.assertRaisesRegex(ValueError, 'pinned primary'):
            trust.validate_public_key(self.public, '0' * 40)

    def test_secret_key_material_is_rejected(self):
        secret = self.gpg('--armor', '--export-secret-keys', self.fingerprint).stdout
        with self.assertRaises(ValueError):
            trust.validate_public_key(secret, self.fingerprint)

    def test_an_expired_primary_key_is_rejected(self):
        old = self.work / 'expired-keys'
        old.mkdir(mode=0o700)
        try:
            subprocess.run(['gpg', '--homedir', str(old), '--batch', '--pinentry-mode',
                            'loopback', '--passphrase', '', '--faked-system-time', '20000101T000000',
                            '--quick-generate-key', 'Expired fixture <expired@example.invalid>',
                            'ed25519', 'sign', '1d'], check=True, capture_output=True, timeout=30)
            result = subprocess.run(['gpg', '--homedir', str(old), '--with-colons', '--list-keys'],
                                    check=True, capture_output=True)
            key = next(row.split(':')[9] for row in result.stdout.decode().splitlines()
                       if row.startswith('fpr:'))
            public = subprocess.run(['gpg', '--homedir', str(old), '--armor', '--export', key],
                                    check=True, capture_output=True).stdout
            with self.assertRaisesRegex(ValueError, 'expired'):
                trust.validate_public_key(public, key)
        finally:
            subprocess.run(['gpgconf', '--homedir', str(old), '--kill', 'all'], capture_output=True)

    def test_remote_verification_has_bounded_reads_and_refuses_insecure_redirects(self):
        class Response(io.BytesIO):
            def geturl(self):
                return 'https://fixture.invalid/orinos.db'

        replies = [Response(self.database.read_bytes()), Response(self.signature.read_bytes())]
        with patch.object(trust, 'https_open', side_effect=replies):
            trust.verify_remote_database('https://fixture.invalid', self.pinned)
        class InsecureResponse(Response):
            def geturl(self):
                return 'http://fixture.invalid/orinos.db'
        with patch.object(trust, 'https_open', return_value=InsecureResponse(b'fixture')):
            with self.assertRaisesRegex(ValueError, 'insecure'):
                trust.verify_remote_database('https://fixture.invalid', self.pinned)
        with self.assertRaisesRegex(ValueError, 'insecure'):
            trust.HTTPSRedirectHandler().redirect_request(
                None, None, 302, 'redirect', {}, 'http://fixture.invalid/database')

    def test_signed_repository_contains_verifiable_package_database_and_manifest(self):
        spec = importlib.util.spec_from_file_location('signed_builder', ROOT / 'scripts/prepare-update-repo.py')
        builder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(builder)
        source = self.work / 'source'
        source.mkdir()
        archive = source / 'orinos-fixture-1-1-any.pkg.tar.zst'
        metadata = (b'pkgname = orinos-fixture\npkgbase = orinos-fixture\n'
                    b'pkgver = 1-1\npkgdesc = disposable fixture\narch = any\nsize = 1\n')
        with tarfile.open(archive, 'w') as package:
            entry = tarfile.TarInfo('.PKGINFO')
            entry.size = len(metadata)
            package.addfile(entry, io.BytesIO(metadata))
        output = self.work / 'published'
        with patch.dict(os.environ, GNUPGHOME=str(self.keyring)):
            builder.prepare(source, output, self.fingerprint)
        for name in (archive.name, 'orinos.db', 'update-repo.json'):
            trust.verify_detached(output / name, output / (name + '.sig'), self.pinned)
        manifest = json.loads((output / 'update-repo.json').read_text())
        self.assertEqual(manifest['signing_key'], self.fingerprint)
        self.assertEqual(manifest['packages'][0]['filename'], archive.name)
        self.assertEqual((source / archive.name).read_bytes(), (output / archive.name).read_bytes())


if __name__ == '__main__':
    unittest.main(verbosity=2)
