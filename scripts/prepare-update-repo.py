#!/usr/bin/env python3
"""Stage a signed HTTPS update repository locally; never upload or generate keys."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'installer'), str(ROOT / 'packages')]
from repository_trust import fingerprint, validate_public_key, verify_detached
from repo_support import (lock_path, publish_repository, repository_lock,
                          require_space, validate_output)


def sign(path, key):
    subprocess.run(['gpg', '--local-user', key, '--detach-sign',
                    '--output', str(path) + '.sig', str(path)], check=True)


def prepare(source, destination, key):
    source, destination = Path(source).resolve(strict=True), Path(destination).absolute()
    key = fingerprint(key)
    validate_output(destination, [source])
    destination.parent.mkdir(parents=True, exist_ok=True)
    source_lock = (ROOT / 'packages/.orinos-repo.lock'
                   if source == (ROOT / 'packages/os/x86_64').resolve() else lock_path(source))
    with repository_lock(source_lock, shared=True), repository_lock(lock_path(destination)):
        archives = sorted(source.glob('*.pkg.tar.zst'))
        if not archives or any(path.is_symlink() or not path.is_file() for path in archives):
            raise ValueError('Provide a repository containing regular package archives')
        require_space(destination.parent, sum(path.stat().st_size for path in archives))
        public = subprocess.run(['gpg', '--armor', '--export', key], check=True,
                                capture_output=True, timeout=60).stdout
        trust = validate_public_key(public, key)
        with tempfile.TemporaryDirectory(prefix='.signed-repo-', dir=destination.parent) as work:
            stage = Path(work) / 'repository'
            stage.mkdir()
            records = []
            for source_path in archives:
                path = stage / source_path.name
                shutil.copyfile(source_path, path)
                sign(path, key)
                verify_detached(path, Path(str(path) + '.sig'), trust)
                with path.open('rb') as stream:
                    digest = hashlib.file_digest(stream, 'sha256').hexdigest()
                records.append({'filename': path.name, 'bytes': path.stat().st_size,
                                'sha256': digest})
            database = stage / 'orinos.db.tar.gz'
            subprocess.run(['repo-add', '--sign', '--key', key, str(database),
                            *(str(stage / row['filename']) for row in records)], check=True)
            verify_detached(database, Path(str(database) + '.sig'), trust)
            # Explicit aliases keep clients independent of the archive compression.
            for name, target in (('orinos.db', database.name),
                                 ('orinos.db.sig', database.name + '.sig')):
                alias = stage / name
                alias.unlink(missing_ok=True)
                alias.symlink_to(target)
            (stage / 'repository-key.asc').write_bytes(public)
            (stage / 'repository-key.fingerprint').write_text(key + '\n')
            manifest = stage / 'update-repo.json'
            manifest.write_text(json.dumps({'format': 1, 'signing_key': key,
                                           'packages': records}, indent=2) + '\n')
            sign(manifest, key)
            verify_detached(manifest, Path(str(manifest) + '.sig'), trust)
            publish_repository(stage, destination)
    print(f'Signed repository staged at {destination}; signing key {key}')
    print('Distribute the fingerprint through a trusted channel before enabling updates.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=ROOT / 'packages/os/x86_64')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--signing-key', required=True, help='Complete existing primary-key fingerprint')
    args = parser.parse_args()
    try:
        prepare(args.source, args.output, args.signing_key)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
