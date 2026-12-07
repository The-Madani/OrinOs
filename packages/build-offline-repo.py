#!/usr/bin/env python3
"""Build an installation repository from existing local archives ONLY.

No sudo, remote refresh, or download. Missing archives are reported with their
exact names. Keep the old publication intact if resolution/copy/validation fails.
"""
import argparse
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from repo_support import (lock_path, publish_repository, repository_lock,
                          require_space, validate_output)
sys.path.insert(0, str(ROOT / 'installer'))
from offline_repo import REPO_NAME, digest, resolve_packages, verify_repository


def requests():
    spec = importlib.util.spec_from_file_location('package_source', ROOT / 'installer/install.py')
    backend = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(backend)
    wanted = set(backend.BASE_PACKAGES + backend.PRE_INITRAMFS_PACKAGES)
    for packages in backend.DESKTOP_PACKAGES.values():
        wanted.update(packages)
    # archinstall selects these for filesystem/firmware/bootloader choices.
    wanted.update(['mkinitcpio', *backend.LIBRARY_PACKAGES])
    return sorted(wanted)


def build(destination, caches, *, check_only=False):
    destination = Path(destination).absolute()
    caches = [Path(path) for path in caches]
    custom = ROOT / 'packages/os/x86_64'
    validate_output(destination, [custom, *caches, Path('/var/lib/pacman')])
    destination.parent.mkdir(parents=True, exist_ok=True)
    with repository_lock(lock_path(destination)), \
            repository_lock(ROOT / 'packages/.orinos-repo.lock', shared=True):
        _build(destination, caches, custom, check_only=check_only)


def _build(destination, caches, custom, *, check_only):
    with tempfile.TemporaryDirectory(prefix='.offline-build-', dir=destination.parent) as tmp:
        stage = Path(tmp)
        db = stage / 'db'
        (db / 'sync').mkdir(parents=True)
        for source in Path('/var/lib/pacman/sync').glob('*.db'):
            shutil.copyfile(source, db / 'sync' / source.name)
        shutil.copyfile(custom / 'orinos.db', db / 'sync/orinos.db')
        config = stage / 'pacman.conf'
        # Server URLs are not contacted by -Sp; existing sync databases only.
        config.write_text('[options]\nArchitecture = x86_64\nSigLevel = Optional\n'
                          f'[orinos]\nServer = file://{custom}\n'
                          '[core]\nServer = file:///unused/core\n'
                          '[extra]\nServer = file:///unused/extra\n')
        wanted = requests()
        rows = resolve_packages(config, db, wanted)
        sources, missing = {}, []
        for name, version, filename in rows:
            source = next((directory / filename for directory in [custom, *caches]
                           if (directory / filename).is_file()), None)
            if source is None:
                missing.append(filename)
            else:
                sources[filename] = source
        total = sum(path.stat().st_size for path in sources.values())
        print(f'Resolver: {len(rows)} packages; present: {len(sources)}; '
              f'archives: {total / 1024**3:.2f} GiB; downloads: disabled', flush=True)
        if missing:
            report = destination.parent / 'missing-packages.txt'
            report.write_text('\n'.join(missing) + '\n')
            raise ValueError(f'{len(missing)} archives missing; no downloads attempted. '
                             f'See {report}\n' + '\n'.join(missing))
        if check_only:
            return
        require_space(destination.parent, total)
        repository = stage / 'repository'
        repository.mkdir()
        records = []
        for name, version, filename in rows:
            source, target = sources[filename], repository / filename
            shutil.copyfile(source, target)
            if source.with_name(filename + '.sig').is_file():
                shutil.copyfile(source.with_name(filename + '.sig'),
                                target.with_name(filename + '.sig'))
            records.append(dict(name=name, version=version, filename=filename,
                                size=target.stat().st_size, sha256=digest(target)))
        subprocess.run(['repo-add', str(repository / f'{REPO_NAME}.db.tar.gz'),
                        *[str(repository / row[2]) for row in rows]], check=True,
                       stdout=subprocess.DEVNULL)
        # pacman's configured [orinos] repository expects the conventional
        # orinos.db name; retain the versioned DB name for full verification.
        (repository / 'orinos.db').symlink_to(f'{REPO_NAME}.db')
        manifest = dict(format=1, requested=wanted, packages=records,
                        database_sha256=digest(repository / f'{REPO_NAME}.db'))
        (repository / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
        verify_repository(repository)
        publish_repository(repository, destination)
        print(f'Published verified offline repository: {destination}', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path,
                        default=ROOT / 'packages/offline/x86_64')
    parser.add_argument('--cache', type=Path, action='append')
    parser.add_argument('--check-only', action='store_true')
    args = parser.parse_args()
    try:
        build(args.output, args.cache or [Path('/var/cache/pacman/pkg')],
              check_only=args.check_only)
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
