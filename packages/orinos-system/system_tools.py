"""Explicit local tools. Nothing runs on a timer or sends a diagnostic report."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import re
import stat
import subprocess
import sys
import tempfile
import time

from repository_trust import (SIGNED_POLICY, install_pacman_trust, load_trust,
                              fingerprint, validate_https_url, verify_remote_database)

PACKAGES = ('linux', 'linux-lts', 'systemd', 'pacman', 'plasma-workspace',
            'archinstall', 'orinos-branding', 'orinos-desktop', 'orinos-installer',
            'orinos-system')
DOCS = Path('/usr/share/doc/orinos')


def command(args):
    try:
        return subprocess.run(args, capture_output=True, text=True, check=False,
                              timeout=15, env=dict(os.environ, LC_ALL='C'))
    except (OSError, subprocess.TimeoutExpired):
        return None


def read_text(path, limit=65536):
    try:
        with Path(path).open() as stream:
            return stream.read(limit)
    except OSError:
        return ''


def memory_info(text):
    values = {}
    for line in text.splitlines():
        match = re.fullmatch(r'(MemTotal|MemAvailable|SwapTotal|SwapFree):\s+(\d+) kB', line)
        if match:
            values[match[1]] = int(match[2])
    return values


def cpu_counters(text):
    row = next((line.split()[1:] for line in text.splitlines() if line.startswith('cpu ')), [])
    if len(row) < 4:
        return None
    values = [int(value) for value in row]
    # guest/guest_nice are already included in user/nice.
    return sum(values[:8]), values[3] + (values[4] if len(values) > 4 else 0)


def diagnostics(profile, sample_seconds=0):
    """Allowlist numeric metrics; exclude hostnames, users, device IDs and logs."""
    report = {'format': 1, 'profile': profile,
              'recorded_at': datetime.now(timezone.utc).isoformat(),
              'architecture': platform.machine(), 'kernel': platform.release(),
              'cpu_threads': os.cpu_count(),
              'memory_kib': memory_info(read_text('/proc/meminfo')),
              'packages': {}, 'services': {}, 'pressure': {}, 'boot_monotonic_usec': {}}
    for name in PACKAGES:
        result = command(['pacman', '-Q', name])
        if result is not None and result.returncode == 0:
            fields = result.stdout.strip().split()
            if len(fields) == 2 and fields[0] == name:
                report['packages'][name] = fields[1]
    for name in ('NetworkManager.service', 'sddm.service'):
        result = command(['systemctl', 'is-active', name])
        state = result.stdout.strip() if result is not None else ''
        report['services'][name] = state if state in (
            'active', 'inactive', 'failed', 'activating', 'deactivating') else 'unavailable'
    for resource in ('cpu', 'memory', 'io'):
        values = {}
        for line in read_text(f'/proc/pressure/{resource}').splitlines():
            fields = line.split()
            if fields and fields[0] in ('some', 'full'):
                values[fields[0]] = {key: float(value) for key, value in
                                     (item.split('=', 1) for item in fields[1:])
                                     if key in ('avg10', 'avg60', 'avg300', 'total')}
        report['pressure'][resource] = values
    properties = ('KernelTimestampMonotonic', 'InitRDTimestampMonotonic',
                  'UserspaceTimestampMonotonic', 'FinishTimestampMonotonic')
    result = command(['systemctl', 'show', *(f'--property={name}' for name in properties)])
    if result is not None and result.returncode == 0:
        for line in result.stdout.splitlines():
            key, _, value = line.partition('=')
            if key in properties and value.isdigit():
                report['boot_monotonic_usec'][key] = int(value)
    if sample_seconds:
        before = cpu_counters(read_text('/proc/stat'))
        time.sleep(sample_seconds)
        after = cpu_counters(read_text('/proc/stat'))
        if before is not None and after is not None and after[0] > before[0]:
            report['cpu_busy_percent'] = round(100 * (1 - (after[1] - before[1]) /
                                                    (after[0] - before[0])), 2)
        report['sample_seconds'] = sample_seconds
    return report


def compare_reports(current, previous):
    if (not isinstance(previous, dict) or not isinstance(previous.get('memory_kib'), dict) or
            not isinstance(previous.get('boot_monotonic_usec'), dict) or
            previous.get('format') != 1 or previous.get('profile') != current['profile'] or
            previous.get('architecture') != current['architecture'] or
            previous.get('cpu_threads') != current['cpu_threads'] or
            previous.get('memory_kib', {}).get('MemTotal') != current['memory_kib'].get('MemTotal')):
        raise ValueError('Compare reports from the same profile, architecture, CPU count and RAM size')
    changes = {}
    for key in ('MemAvailable', 'SwapFree'):
        old, new = previous.get('memory_kib', {}).get(key), current['memory_kib'].get(key)
        if type(old) is int and type(new) is int:
            changes[key + '_delta_kib'] = new - old
    if previous.get('sample_seconds') == current.get('sample_seconds') and all(
            type(report.get('cpu_busy_percent')) in (int, float) for report in (previous, current)):
        changes['cpu_busy_delta_percentage_points'] = round(
            current['cpu_busy_percent'] - previous['cpu_busy_percent'], 2)
    for key, value in current['boot_monotonic_usec'].items():
        old = previous.get('boot_monotonic_usec', {}).get(key)
        if type(old) is int:
            changes[key + '_delta_usec'] = value - old
    return changes


def write_private(path, text):
    """Create a new report exclusively; refuse symlinks and existing files."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as stream:
        stream.write(text)


def recovery_inspect(target):
    target = Path(target).resolve(strict=True)
    if not target.is_dir():
        raise ValueError('Recovery target must be an existing mounted system directory')
    entries = [line.split() for line in read_text(target / 'etc/fstab').splitlines()
               if line.strip() and not line.lstrip().startswith('#')]
    problems = []
    for mount in ('/', '/boot'):
        if sum(len(row) >= 4 and row[1] == mount for row in entries) != 1:
            problems.append(f'Expected exactly one {mount} entry in fstab')
    for name in ('boot/vmlinuz-linux', 'boot/initramfs-linux.img', 'etc/pacman.conf'):
        path = target / name
        if not path.is_file() or path.stat().st_size == 0:
            problems.append(f'Missing or empty {name}')
    result = command(['findmnt', '-rn', '--mountpoint', str(target), '-o', 'FSTYPE'])
    mounted = result is not None and result.returncode == 0
    if not mounted:
        problems.append('The selected directory is not a mountpoint; mount the intended root first')
    boot = target / 'boot'
    loaders = [path for pattern in ('EFI/GRUB/grubx64.efi', 'EFI/systemd/systemd-bootx64.efi',
                                    'EFI/**/refind_x64.efi') for path in boot.glob(pattern)
               if path.is_file() and path.stat().st_size > 0]
    if not loaders:
        problems.append('No supported EFI bootloader found; verify that the ESP is mounted at /boot')
    return {'format': 1, 'mounted': mounted, 'problems': problems,
            'package_lock_present': (target / 'var/lib/pacman/db.lck').exists(),
            'automatic_repairs_performed': False}


def orinos_repository(text):
    section, repositories = '', []
    for raw in text.splitlines():
        line = raw.split('#', 1)[0].strip()
        if line.startswith('[') and line.endswith(']'):
            section = line[1:-1]
            if section == 'orinos':
                repositories.append({'servers': [], 'policy': ''})
        elif section == 'orinos' and '=' in line:
            key, value = (part.strip() for part in line.split('=', 1))
            if key == 'Server':
                repositories[-1]['servers'].append(value)
            elif key == 'SigLevel':
                repositories[-1]['policy'] = value
            elif key == 'Include':
                raise ValueError('Use an explicit [orinos] Server and signature policy before updating')
    if len(repositories) != 1 or len(repositories[0]['servers']) != 1:
        raise ValueError('Expected one [orinos] repository with one explicit Server')
    return repositories[0]


def validate_update_configuration(config=Path('/etc/pacman.conf')):
    repository = orinos_repository(config.read_text())
    url = repository['servers'][0]
    if url.startswith('file:///'):
        print('OrinOs packages use the ISO snapshot. Arch packages will receive a full upgrade.',
              file=sys.stderr)
        return None
    validate_https_url(url)
    if set(repository['policy'].split()) != set(SIGNED_POLICY.split()):
        raise ValueError('HTTPS OrinOs updates require SigLevel = Required TrustedOnly')
    trust = load_trust()
    verify_remote_database(url, trust)
    return trust


def configure_repository(url, directory, expected, config=Path('/etc/pacman.conf')):
    """Explicitly enroll an independently pinned key; preserve the old configuration."""
    url = validate_https_url(url)
    trust = load_trust(directory)
    if trust.fingerprint != fingerprint(expected):
        raise ValueError('The trust bundle does not match the independently supplied fingerprint')
    verify_remote_database(url, trust)
    if config.is_symlink() or not config.is_file():
        raise ValueError('pacman.conf must be a regular file before configuring updates')
    original = config.read_text()
    kept, in_orinos = [], False
    for line in original.splitlines(keepends=True):
        section = re.fullmatch(r'\s*\[([^]]+)\]\s*(?:#.*)?', line.rstrip('\n'))
        if section:
            in_orinos = section[1] == 'orinos'
        if not in_orinos:
            kept.append(line)
    if '[options]' not in ''.join(kept):
        raise ValueError('pacman.conf has no [options] section')
    replacement = ''.join(kept).rstrip() + f'\n\n[orinos]\nSigLevel = {SIGNED_POLICY}\nServer = {url}\n'
    fd, backup = tempfile.mkstemp(prefix='pacman.conf.orinos-backup-', dir=config.parent)
    with os.fdopen(fd, 'w') as stream:
        stream.write(original)
    install_pacman_trust(trust)
    fd, temporary = tempfile.mkstemp(prefix='.orinos-pacman-', dir=config.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            stream.write(replacement)
        os.chmod(temporary, stat.S_IMODE(config.stat().st_mode))
        os.replace(temporary, config)
    finally:
        Path(temporary).unlink(missing_ok=True)
    print(f'Signed OrinOs updates configured. Previous pacman configuration: {backup}')


def update(args):
    if Path('/run/archiso/bootmnt').is_mount():
        raise ValueError('Run updates from the installed system; rebuild the live image separately')
    if not args.check and os.geteuid() != 0:
        arguments = []
        if args.configure_repository:
            arguments = ['--configure-repository', args.configure_repository,
                         '--trust-directory', str(args.trust_directory),
                         '--fingerprint', args.fingerprint]
        os.execvp('sudo', ['sudo', '--', '/usr/bin/orinos-update', *arguments])
    if args.configure_repository:
        configure_repository(args.configure_repository, args.trust_directory, args.fingerprint)
        return 0
    trust = validate_update_configuration()
    if args.check:
        # checkupdates uses its own sync database, never pacman -Sy on the host.
        with tempfile.TemporaryDirectory(prefix='orinos-checkupdates-') as directory:
            result = subprocess.run(['checkupdates'],
                                    env=dict(os.environ, CHECKUPDATES_DB=f'{directory}/db'))
        return 0 if result.returncode == 2 else result.returncode
    if trust is not None:
        install_pacman_trust(trust)
    print('Performing a complete system upgrade. Review pacman prompts and .pacnew files.', flush=True)
    return subprocess.run(['pacman', '-Syu']).returncode


def main(argv=None):
    entry = Path(sys.argv[0]).name.removeprefix('orinos-')
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    diagnostic = sub.add_parser('diagnostics', help='Print a local report; never upload it')
    diagnostic.add_argument('--profile', default='unspecified', help='Nonpersonal hardware/test label')
    diagnostic.add_argument('--sample-seconds', type=int, choices=range(0, 11), default=0)
    diagnostic.add_argument('--compare', type=Path)
    diagnostic.add_argument('--output', type=Path, help='Create a new private JSON file')
    recovery = sub.add_parser('recovery', help='Inspect only; never mount, format or repair a disk')
    recovery.add_argument('--target', type=Path, default=Path('/'))
    recovery.add_argument('--guide', choices=('en', 'fa'))
    upgrade = sub.add_parser('update', help='Interactive full system upgrade')
    mode = upgrade.add_mutually_exclusive_group()
    mode.add_argument('--check', action='store_true', help='Check using a separate temporary database')
    mode.add_argument('--configure-repository', metavar='HTTPS_URL', help='Explicitly enable signed updates')
    upgrade.add_argument('--trust-directory', type=Path, help='Local public-key bundle')
    upgrade.add_argument('--fingerprint', help='Full fingerprint verified through an independent channel')
    arguments = list(sys.argv[1:] if argv is None else argv)
    if entry in ('diagnostics', 'recovery', 'update'):
        arguments.insert(0, entry)
    args = parser.parse_args(arguments)
    if args.action == 'update' and (
            bool(args.configure_repository) != bool(args.trust_directory and args.fingerprint) or
            (not args.configure_repository and (args.trust_directory or args.fingerprint))):
        parser.error('Repository enrollment requires --configure-repository, --trust-directory and --fingerprint')
    try:
        if args.action == 'update':
            return update(args)
        if args.action == 'recovery':
            if args.guide:
                name = 'RECOVERY.fa.md' if args.guide == 'fa' else 'RECOVERY.md'
                print((DOCS / name).read_text())
                return 0
            report = recovery_inspect(args.target)
        else:
            if not re.fullmatch(r'[A-Za-z0-9._-]{1,64}', args.profile):
                raise ValueError('Use a short nonpersonal profile label containing letters, digits, ., _ or -')
            report = diagnostics(args.profile, args.sample_seconds)
            if args.compare:
                previous = json.loads(args.compare.read_text())
                report['comparison'] = compare_reports(report, previous)
        text = json.dumps(report, indent=2, ensure_ascii=False) + '\n'
        if args.action == 'diagnostics' and args.output:
            write_private(args.output, text)
            print(f'Local report saved to {args.output}. Review it before sharing.')
        else:
            print(text, end='')
        return 1 if args.action == 'recovery' and report['problems'] else 0
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
