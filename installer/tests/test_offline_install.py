"""Exercise offline plan validation against local fixture archives only."""
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
from unittest.mock import patch

from backend_fixture import load_backend

backend = load_backend()
import offline_repo  # noqa: E402


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


with tempfile.TemporaryDirectory(prefix='orinos-offline-test-') as temporary:
    root = Path(temporary)
    repository = root / 'offline' / 'x86_64'
    repository.mkdir(parents=True)
    package_names = backend.installation_packages({
        'desktop': 'minimal', 'encryption': None,
    })
    records = []
    package_dir = root / 'package'
    package_dir.mkdir()
    for name in package_names:
        filename = f'{name}-1-1-any.pkg.tar.zst'
        archive = repository / filename
        (package_dir / '.PKGINFO').write_text(
            f'pkgname = {name}\npkgbase = {name}\npkgver = 1-1\n'
            'pkgdesc = offline fixture\nurl = https://example.invalid\n'
            'builddate = 1\npackager = local-test\nsize = 1\n'
            'arch = any\nlicense = custom\n')
        tar_data = subprocess.check_output(
            ['tar', '-C', str(package_dir), '-cf', '-', '.PKGINFO'])
        archive.write_bytes(subprocess.check_output(
            ['zstd', '-q', '-c'], input=tar_data))
    subprocess.run(
        ['repo-add', str(repository / f'{offline_repo.REPO_NAME}.db.tar.gz'),
         *[str(repository / f'{name}-1-1-any.pkg.tar.zst')
           for name in package_names]],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    database = repository / f'{offline_repo.REPO_NAME}.db'
    (repository / 'orinos.db').symlink_to(database.name)
    for name in package_names:
        filename = f'{name}-1-1-any.pkg.tar.zst'
        archive = repository / filename
        records.append({
            'name': name, 'version': '1-1', 'filename': filename,
            'size': archive.stat().st_size, 'sha256': digest(archive),
        })
    manifest = {
        'format': 1,
        'requested': package_names,
        'packages': records,
        'database_sha256': digest(database),
    }
    (repository / 'manifest.json').write_text(json.dumps(manifest))

    orinos_repository = backend.OFFLINE_REPO
    backend.OFFLINE_REPO = repository
    plan = {
        'disk': '/dev/test-a', 'wipe': True, 'user': 'offline_test_user',
        'password': 'synthetic-test-password', 'hostname': 'orinos-test',
        'repo_url': repository.as_uri(), 'install_mode': 'offline',
        'desktop': 'minimal', 'encryption': None,
        'partitions': [
            {'kind': 'create', 'start_mib': 1, 'size_mib': 512,
             'fs': 'fat32', 'mountpoint': '/boot'},
            {'kind': 'create', 'start_mib': 513, 'size_mib': 0,
             'fs': 'ext4', 'mountpoint': '/'},
        ],
    }
    plan_file = root / 'plan.json'
    plan_file.write_text(json.dumps(plan))
    plan = backend.load_plan(plan_file)

    with patch.object(backend, 'check_target_disk'), \
            patch.object(backend, 'check_not_busy'), \
            patch.object(backend, 'check_target_empty'), \
            patch.object(backend, 'check_boot_mode', return_value='uefi'), \
            patch.object(backend, 'arch_repositories_reachable',
                         side_effect=AssertionError('offline mode probed the network')):
        firmware = backend.preflight(plan, root / 'mnt')
        assert firmware == 'uefi'
        print('PASS  offline plan validates local DB and every selected archive without network')

        mismatched = dict(plan, repo_url=(root / 'other-repository').as_uri())
        try:
            backend.preflight(mismatched, root / 'mnt')
        except backend.PreflightError as error:
            assert 'verified local package repository' in str(error)
            print('PASS  offline plan cannot point pacman at a different repository')
        else:
            raise AssertionError('offline plan accepted a different package source')

        damaged = repository / records[0]['filename']
        damaged.write_bytes(b'damaged archive')
        try:
            backend.preflight(plan, root / 'mnt')
        except backend.PreflightError as error:
            assert 'Offline package repository' in str(error)
            print('PASS  damaged local archive stops preflight before disk work')
        else:
            raise AssertionError('damaged offline archive was accepted')

    backend.OFFLINE_REPO = orinos_repository

print('ALL OFFLINE INSTALL CHECKS PASS')
