"""Local-only pacman repository checks shared by the installer and builder.

Never refreshes remote databases or downloads packages. An empty local
package database forces pacman's resolver to include the entire dependency
closure, rather than depending on packages installed in the live session.
"""
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

OFFLINE_REPO = Path('/opt/orinos-offline/x86_64')
REPO_NAME = 'orinos-offline'
PACKAGE_SUFFIXES = ('.pkg.tar.zst', '.pkg.tar.xz')
PACKAGE_NAME = re.compile(r'[A-Za-z0-9_@+][A-Za-z0-9_@+.-]*')
SHA256 = re.compile(r'[0-9a-f]{64}')


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def validate_requests(requested):
    if (not isinstance(requested, list) or not requested or any(
            not isinstance(name, str) or not PACKAGE_NAME.fullmatch(name)
            for name in requested)):
        raise ValueError('Offline package request must be a nonempty list of package names')


def validate_manifest(manifest):
    """Reject malformed or ambiguous records before invoking the resolver."""
    if (not isinstance(manifest, dict) or
            type(manifest.get('format')) is not int or manifest['format'] != 1):
        raise ValueError('Unsupported offline manifest')
    checksum = manifest.get('database_sha256')
    if not isinstance(checksum, str) or not SHA256.fullmatch(checksum):
        raise ValueError('Invalid offline database checksum')
    validate_requests(manifest.get('requested'))
    packages = manifest.get('packages')
    if not isinstance(packages, list) or not packages:
        raise ValueError('Offline manifest packages must be a nonempty list')
    names, filenames = set(), set()
    for record in packages:
        if not isinstance(record, dict):
            raise ValueError('Offline package record must be an object')
        name, version, filename = (record.get(key)
                                   for key in ('name', 'version', 'filename'))
        checksum, size = record.get('sha256'), record.get('size')
        if (not isinstance(name, str) or not PACKAGE_NAME.fullmatch(name) or
                not isinstance(version, str) or not version or any(
                    c.isspace() or ord(c) < 32 or ord(c) == 127 for c in version)):
            raise ValueError('Invalid offline package name or version')
        if (not isinstance(filename, str) or Path(filename).name != filename or
                not filename.endswith(PACKAGE_SUFFIXES) or any(
                    c.isspace() or ord(c) < 32 or ord(c) == 127 for c in filename)):
            raise ValueError('Invalid offline package filename')
        if (type(size) is not int or size <= 0 or
                not isinstance(checksum, str) or not SHA256.fullmatch(checksum)):
            raise ValueError(f'Invalid offline package size or checksum: {name}')
        if name in names or filename in filenames:
            raise ValueError(f'Duplicate offline package record: {name}')
        names.add(name)
        filenames.add(filename)
    return manifest


def pacman_config(repo, *, only_local=True):
    return ('[options]\nArchitecture = x86_64\nSigLevel = Optional\n'
            'LocalFileSigLevel = Optional\nParallelDownloads = 1\n\n'
            f'[{REPO_NAME}]\nSigLevel = Optional\nServer = file://{Path(repo).resolve()}\n')


def resolve_packages(config, database, requested):
    """Return name/version/archive rows; -Sp is read-only and never downloads."""
    validate_requests(requested)
    command = ['pacman', '--config', str(config), '--dbpath', str(database),
               '-Sp', '--noconfirm', '--print-format', '%n\t%v\t%f', '--',
               *sorted(set(requested))]
    result = subprocess.run(command, capture_output=True, text=True, timeout=120)
    if result.returncode:
        raise ValueError('Cannot resolve local packages: ' + result.stderr.strip())
    rows = [line.split('\t') for line in result.stdout.splitlines() if line.strip()]
    if not rows or any(len(row) != 3 or not PACKAGE_NAME.fullmatch(row[0])
                       or not row[1] or Path(row[2]).name != row[2]
                       or not row[2].endswith(PACKAGE_SUFFIXES)
                       for row in rows):
        raise ValueError('pacman returned an invalid package list')
    return rows


def verify_repository(repo=OFFLINE_REPO, requested=None, *, hashes=True):
    """Check DB, complete resolution, archive sizes and (before writes) hashes."""
    repo = Path(repo)
    try:
        manifest = validate_manifest(json.loads((repo / 'manifest.json').read_text()))
        database = repo / f'{REPO_NAME}.db'
        if not database.is_file() or digest(database) != manifest['database_sha256']:
            raise ValueError('Offline database is missing or damaged')
        alias = repo / 'orinos.db'
        if not alias.is_file() or digest(alias) != manifest['database_sha256']:
            raise ValueError('Offline orinos.db does not match the verified database')
        required = manifest['requested'] if requested is None else requested
        validate_requests(required)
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
