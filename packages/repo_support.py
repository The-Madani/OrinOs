"""Filesystem transactions shared by the local repository builders."""
from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import tempfile


def lock_path(destination):
    destination = Path(destination).absolute()
    return destination.parent / f'.{destination.name}.lock'


@contextmanager
def repository_lock(path, *, shared=False):
    """Coordinate publishers and readers without ever replacing the lock inode."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_CLOEXEC |
                 os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError(f'Repository lock is not a regular file: {path}')
        try:
            fcntl.flock(fd, (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError(f'Repository is in use by another build: {path}') from exc
        yield
    finally:
        os.close(fd)


def validate_output(destination, inputs):
    destination = Path(destination).absolute()
    if destination.is_symlink():
        raise ValueError(f'Repository output must not be a symlink: {destination}')
    if destination.exists() and (not destination.is_dir() or destination.is_mount()):
        raise ValueError(f'Repository output must be an unmounted directory: {destination}')
    resolved = destination.resolve()
    for line in Path('/proc/self/mountinfo').read_text().splitlines():
        mount = re.sub(r'\\([0-7]{3})', lambda match: chr(int(match[1], 8)),
                       line.split()[4])
        if Path(mount).is_relative_to(resolved):
            raise ValueError(f'Repository output contains a mounted filesystem: {mount}')
    for source in inputs:
        source = Path(source).resolve()
        if resolved.is_relative_to(source) or source.is_relative_to(resolved):
            raise ValueError(f'Repository output overlaps an input: {source}')


def require_space(directory, archive_bytes):
    # Keep room for database generation and copied signatures after archives.
    required = archive_bytes + 64 * 1024 * 1024
    if shutil.disk_usage(directory).free < required:
        raise ValueError(f'Not enough free space for repository staging: '
                         f'need {required / 1024**3:.2f} GiB')


def publish_repository(repository, destination):
    """Keep the previous publication outside the disposable build directory."""
    repository, destination = Path(repository), Path(destination)
    validate_output(destination, [])
    previous = None
    if destination.exists():
        previous = Path(tempfile.mkdtemp(prefix=f'.{destination.name}-previous-',
                                         dir=destination.parent))
        previous.rmdir()
    try:
        if previous is not None:
            destination.rename(previous)
        repository.rename(destination)
    except BaseException:
        if previous is not None and previous.exists():
            try:
                if destination.exists() or destination.is_symlink():
                    raise FileExistsError(f'Output appeared during rollback: {destination}')
                previous.rename(destination)
            except OSError as rollback:
                raise OSError(f'Publication and rollback failed. Previous repository '
                              f'is preserved at {previous}: {rollback}') from rollback
        raise
    if previous is not None:
        try:
            shutil.rmtree(previous)
        except OSError as exc:
            print(f'WARNING: Repository published, but old snapshot remains at '
                  f'{previous}: {exc}', file=sys.stderr)
