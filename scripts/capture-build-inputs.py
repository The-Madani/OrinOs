#!/usr/bin/env python3
"""Record build inputs inside the ISO; not a claim of byte-for-byte reproducibility."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def git(*args):
    return subprocess.run(['git', '-C', str(ROOT), *args], check=True,
                          capture_output=True).stdout


def capture(profile, mode):
    commit = git('rev-parse', 'HEAD').decode().strip()
    records = []
    for raw in sorted(set(git('ls-files', '--cached', '--others', '--exclude-standard', '-z').split(b'\0'))):
        if not raw:
            continue
        name = os.fsdecode(raw)
        path = ROOT / name
        if path.is_symlink():
            digest = hashlib.sha256(os.fsencode(os.readlink(path))).hexdigest()
            kind = 'symlink'
        elif path.is_file():
            with path.open('rb') as stream:
                digest = hashlib.file_digest(stream, 'sha256').hexdigest()
            kind = 'file'
        else:
            records.append({'path': name, 'kind': 'deleted'})
            continue
        records.append({'path': name, 'kind': kind, 'sha256': digest,
                        'mode': stat.S_IMODE(path.lstat().st_mode)})
    source_digest = hashlib.sha256(json.dumps(records, sort_keys=True).encode()).hexdigest()
    tools = {}
    for name in ('archiso', 'pacman', 'archinstall'):
        result = subprocess.run(['pacman', '-Q', name], capture_output=True, text=True)
        tools[name] = result.stdout.strip() if result.returncode == 0 else 'unavailable'
    record = {'format': 1, 'variant': mode, 'source_commit': commit,
              'source_dirty': bool(git('status', '--porcelain', '--untracked-files=normal').strip()),
              'source_tree_sha256': source_digest,
              'source_date_epoch': int(os.environ.get('SOURCE_DATE_EPOCH') or
                                       git('show', '-s', '--format=%ct', 'HEAD').decode().strip()),
              'host_build_tools': tools,
              'profile_packages': (profile / 'packages.x86_64').read_text().split(),
              'profile_packages_sha256': hashlib.sha256((profile / 'packages.x86_64').read_bytes()).hexdigest(),
              'reproducibility': 'input record; byte-identical rebuild not verified'}
    manifest = ROOT / 'packages/offline/x86_64/manifest.json'
    if manifest.is_file():
        record['offline_manifest_sha256'] = hashlib.sha256(manifest.read_bytes()).hexdigest()
    destination = profile / 'airootfs/usr/share/orinos/build-info.json'
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(record, indent=2, sort_keys=True) + '\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile', type=Path, required=True)
    parser.add_argument('--mode', choices=('desktop', 'terminal'), required=True)
    args = parser.parse_args()
    capture(args.profile, args.mode)


if __name__ == '__main__':
    main()
