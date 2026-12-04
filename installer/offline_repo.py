"""Local-only pacman repository checks shared by the installer and builder.

Never refreshes remote databases or downloads packages. An empty local
package database forces pacman's resolver to include the entire dependency
closure, rather than depending on packages installed in the live session.
"""
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

OFFLINE_REPO = Path('/opt/orinos-offline/x86_64')
REPO_NAME = 'orinos-offline'


def digest(path):
    with Path(path).open('rb') as stream:
        return __import__('hashlib').file_digest(stream, 'sha256').hexdigest()


def pacman_config(repo, *, only_local=True):
    return ('[options]\nArchitecture = x86_64\nSigLevel = Optional\n'
            'LocalFileSigLevel = Optional\nParallelDownloads = 1\n\n'
            f'[{REPO_NAME}]\nSigLevel = Optional\nServer = file://{Path(repo).resolve()}\n')


def resolve_packages(config, database, requested):
    """Return name/version/archive rows; -Sp is read-only and never downloads."""
    command = ['pacman', '--config', str(config), '--dbpath', str(database),
               '-Sp', '--noconfirm', '--print-format', '%n\t%v\t%f', '--',
               *sorted(set(requested))]
    result = subprocess.run(command, capture_output=True, text=True, timeout=120)
    if result.returncode:
        raise ValueError('Cannot resolve local packages: ' + result.stderr.strip())
    rows = [line.split('\t') for line in result.stdout.splitlines() if line.strip()]
    if not rows or any(len(row) != 3 or Path(row[2]).name != row[2]
                       or not row[2].endswith(('.pkg.tar.zst', '.pkg.tar.xz'))
                       for row in rows):
        raise ValueError('pacman returned an invalid package list')
    return rows


def verify_repository(repo=OFFLINE_REPO, requested=None, *, hashes=True):
    """Check DB, complete resolution, archive sizes and (before writes) hashes."""
    repo = Path(repo)
    try:
        manifest = json.loads((repo / 'manifest.json').read_text())
        if manifest.get('format') != 1:
            raise ValueError('Unsupported offline manifest')
        database = repo / f'{REPO_NAME}.db'
        if not database.is_file() or digest(database) != manifest['database_sha256']:
            raise ValueError('Offline database is missing or damaged')
        required = requested or manifest['requested']
        if not required:
            raise ValueError('Offline package request is empty')
        with tempfile.TemporaryDirectory(prefix='orinos-resolve-') as temp:
            root = Path(temp)
            (root / 'db/sync').mkdir(parents=True)
            shutil.copyfile(database, root / f'db/sync/{REPO_NAME}.db')
            config = root / 'pacman.conf'
            config.write_text(pacman_config(repo))
            rows = resolve_packages(config, root / 'db', required)
        records = {record['filename']: record for record in manifest['packages']}
        for name, version, filename in rows:
            record = records.get(filename)
            path = repo / filename
            if (not record or record['name'] != name or record['version'] != version
                    or not path.is_file() or path.stat().st_size != record['size']):
                raise ValueError(f'Offline package missing or truncated: {name} ({filename})')
            if hashes and digest(path) != record['sha256']:
                raise ValueError(f'Offline package damaged: {name} ({filename})')
        return manifest
    except (OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError(f'Offline repository is incomplete: {exc}') from exc


def offline_ready(repo=OFFLINE_REPO):
    try:
        verify_repository(repo, hashes=False)
        return True
    except (ValueError, OSError, subprocess.SubprocessError):
        return False
