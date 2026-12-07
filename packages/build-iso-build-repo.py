#!/usr/bin/env python3
"""Build a local-only package repository for an ISO from existing archives.

Package versions and the dependency closure come from the host's existing
pacman sync databases. Archives are read only from the package cache and the
already-built OrinOs repository; this script never refreshes or downloads.
"""
import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from repo_support import (lock_path, publish_repository, repository_lock,
                          require_space, validate_output)
REPO_NAME = 'orinos-build'
PACKAGE_SUFFIXES = ('.pkg.tar.zst', '.pkg.tar.xz')


def profile_packages(mode):
    names = set()
    for profile in ('common', mode):
        path = ROOT / 'profiles' / profile / 'packages.x86_64'
        names.update(path.read_text().split())
    return sorted(names)


def pacman_config(sync_dir, orinos_repo):
    databases = sorted(Path(sync_dir).glob('*.db'))
    if not databases:
        raise ValueError(f'No local pacman sync databases in {sync_dir}')
    if not (Path(orinos_repo) / 'orinos.db').is_file():
        raise ValueError(f'No OrinOs package database in {orinos_repo}')

    repositories = {'orinos'}
    repositories.update(path.name[:-3] for path in databases)
    lines = [
        '[options]',
        'Architecture = x86_64',
        'SigLevel = Optional',
        'LocalFileSigLevel = Optional',
        '',
    ]
    for repository in ['orinos', *sorted(repositories - {'orinos'})]:
        lines.extend((
            f'[{repository}]',
            'SigLevel = Optional',
            (f'Server = file://{Path(orinos_repo).resolve()}' if repository == 'orinos'
             else f'Server = file:///unused/{repository}/os/$arch'),
            '',
        ))
    return '\n'.join(lines)


def resolve_packages(config, database, wanted):
    """Resolve without syncing or downloading; return name/version/filename rows."""
    result = subprocess.run(
        ['pacman', '--config', str(config), '--dbpath', str(database),
         '-Sp', '--noconfirm', '--print-format', '%n\t%v\t%f', '--', *wanted],
        capture_output=True, text=True, timeout=120)
    if result.returncode:
        raise ValueError('Cannot resolve ISO packages from local databases: '
                         + result.stderr.strip())
    rows = [line.split('\t') for line in result.stdout.splitlines() if line.strip()]
    if not rows or any(len(row) != 3 or Path(row[2]).name != row[2]
                       or not row[2].endswith(PACKAGE_SUFFIXES) for row in rows):
        raise ValueError('pacman returned an invalid local package list')
    return rows


def verify(repository, mode):
    repository = Path(repository)
    database = repository / f'{REPO_NAME}.db'
    if not database.is_file():
        raise ValueError(f'Missing {REPO_NAME} database in {repository}')
    with tempfile.TemporaryDirectory(prefix='iso-build-verify-') as tmp:
        root = Path(tmp)
        (root / 'db/sync').mkdir(parents=True)
        shutil.copyfile(database, root / f'db/sync/{REPO_NAME}.db')
        config = root / 'pacman.conf'
        config.write_text(
            '[options]\nArchitecture = x86_64\nSigLevel = Optional\n'
            'LocalFileSigLevel = Optional\n'
            f'[{REPO_NAME}]\nSigLevel = Optional\n'
            f'Server = file://{repository.resolve()}\n')
        rows = resolve_packages(config, root / 'db', profile_packages(mode))
    missing = [filename for _, _, filename in rows
               if not (repository / filename).is_file()]
    if missing:
        raise ValueError('Repository database references missing archives: '
                         + ', '.join(missing))
    print(f'Verified: {len(rows)} resolved packages and archives for {mode}',
          flush=True)


def build(destination, mode, caches, sync_dir, orinos_repo):
    destination = Path(destination).absolute()
    cache_dirs = [Path(path) for path in caches]
    sync_dir = Path(sync_dir)
    orinos_repo = Path(orinos_repo)
    validate_output(destination, [sync_dir, orinos_repo, *cache_dirs])
    destination.parent.mkdir(parents=True, exist_ok=True)
    with repository_lock(lock_path(destination)), \
            repository_lock(ROOT / 'packages/.orinos-repo.lock', shared=True):
        _build(destination, mode, cache_dirs, sync_dir, orinos_repo)


def _build(destination, mode, cache_dirs, sync_dir, orinos_repo):
    with tempfile.TemporaryDirectory(prefix='.iso-build-repo-',
                                     dir=destination.parent) as temporary:
        temporary = Path(temporary)
        database_root = temporary / 'db'
        sync_root = database_root / 'sync'
        sync_root.mkdir(parents=True)
        for database in sync_dir.glob('*.db'):
            shutil.copyfile(database, sync_root / database.name)
        shutil.copyfile(orinos_repo / 'orinos.db', sync_root / 'orinos.db')
        config = temporary / 'pacman.conf'
        config.write_text(pacman_config(sync_root, orinos_repo))

        wanted = profile_packages(mode)
        rows = resolve_packages(config, database_root, wanted)
        filenames = sorted({row[2] for row in rows})
        sources = {}
        missing = []
        # OrinOs packages take precedence if a cache happens to contain a
        # same-named archive; all names come from pacman's resolved database.
        for filename in filenames:
            source = next((directory / filename
                           for directory in [orinos_repo, *cache_dirs]
                           if (directory / filename).is_file()), None)
            if source is None:
                missing.append(filename)
            else:
                sources[filename] = source.resolve()
        if missing:
            raise ValueError(f'{len(missing)} package archives are missing; '
                              'no downloads were attempted:\n' + '\n'.join(missing))
        require_space(destination.parent, 0)

        stage = temporary / 'repository'
        stage.mkdir()
        for filename, source in sources.items():
            (stage / filename).symlink_to(source)
        subprocess.run(
            ['repo-add', str(stage / f'{REPO_NAME}.db.tar.gz'),
             *[str(stage / filename) for filename in filenames]],
            check=True, stdout=subprocess.DEVNULL)
        database_link = stage / f'{REPO_NAME}.db'
        if not database_link.is_file():
            database_link.symlink_to(f'{REPO_NAME}.db.tar.gz')
        verify(stage, mode)

        publish_repository(stage, destination)
    print(f'Published {destination} ({len(filenames)} archives)', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode', choices=('desktop', 'terminal'), default='desktop')
    parser.add_argument('--output', type=Path,
                        default=ROOT / 'out/iso-build-repo/x86_64')
    parser.add_argument('--cache', type=Path, action='append')
    parser.add_argument('--sync-db', type=Path, default=Path('/var/lib/pacman/sync'))
    parser.add_argument('--orinos-repo', type=Path,
                        default=ROOT / 'packages/os/x86_64')
    args = parser.parse_args()
    try:
        build(args.output, args.mode,
              args.cache or [Path('/var/cache/pacman/pkg')],
              args.sync_db, args.orinos_repo)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
