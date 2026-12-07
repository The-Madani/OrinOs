"""Backend checks that need neither a disk nor a network.

Run with:  python3 installer/tests/test_backend_safety.py

archinstall is stubbed out so the module imports on a build host that has no
installer environment. This exercises the safety layer: pre-flight checks,
package ordering and the encrypted-root wiring.
"""
import io
from contextlib import nullcontext
import subprocess
import sys
import types
from pathlib import Path
from unittest.mock import patch, MagicMock
from backend_fixture import load_backend

BACKEND = Path(__file__).resolve().parent.parent / 'install.py'
failures = []


def check(label, condition, detail=''):
    print(f'{"PASS" if condition else "FAIL"}  {label}'
          + (f'   {detail}' if detail and not condition else ''))
    if not condition:
        failures.append(label)


backend = load_backend()

# --- the safety layer exists ------------------------------------------------
for fn in ('preflight', 'verify_install', 'unmount_all', 'check_not_busy',
           'check_target_empty', 'check_boot_mode', 'check_encryption_support'):
    check(f'{fn}() defined', callable(getattr(backend, fn, None)))
check('PreflightError defined', issubclass(backend.PreflightError, RuntimeError))

# --- load_plan rejects incomplete plans -------------------------------------
import json  # noqa: E402
import tempfile  # noqa: E402

with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp) / 'plan.json'

    missing = {'disk': '/dev/vda', 'wipe': True, 'partitions': [],
               'user': 'a', 'password': 'b', 'hostname': 'c'}
    path.write_text(json.dumps(missing))
    try:
        backend.load_plan(path)
        check('load_plan rejects a plan without repo_url', False)
    except ValueError as exc:
        check('load_plan rejects a plan without repo_url',
              'repo_url' in str(exc), str(exc))

    good = dict(missing, repo_url='file:///orinos-repo/x86_64',
                partitions=[
                    {'kind': 'create', 'start_mib': 1, 'size_mib': 512,
                     'fs': 'fat32', 'mountpoint': '/boot'},
                    {'kind': 'create', 'start_mib': 513, 'size_mib': 0,
                     'fs': 'ext4', 'mountpoint': '/'}])
    path.write_text(json.dumps(good))
    plan = backend.load_plan(path)
    check('load_plan fills in defaults', plan['desktop'] == 'full'
          and plan['bootloader'] == 'grub', str(plan))
    path.write_text(json.dumps(dict(good, install_mode='offline')))
    check('load_plan accepts offline mode',
          backend.load_plan(path)['install_mode'] == 'offline')

    path.write_text(json.dumps(dict(good, desktop='kde')))
    try:
        backend.load_plan(path)
        check('load_plan rejects an unknown desktop variant', False)
    except ValueError:
        check('load_plan rejects an unknown desktop variant', True)

    for label, change in (
            ('string wipe', {'wipe': 'false'}),
            ('empty partitions', {'partitions': []}),
            ('unknown bootloader', {'bootloader': 'invalid'}),
            ('missing root', {'partitions': good['partitions'][:1]}),
            ('duplicate root', {'partitions': good['partitions'] +
                               [good['partitions'][1]]}),
            ('non-object encryption', {'encryption': 'yes'}),
            ('encrypted swap partition', {
                'encryption': {'password': 'test-only'}, 'swap': 'partition'}),
            ('encrypted swap hidden in partition list', {
                'encryption': {'password': 'test-only'}, 'swap': 'none',
                'partitions': good['partitions'] + [{
                    'kind': 'create', 'start_mib': 20000, 'size_mib': 1024,
                    'fs': 'linux-swap', 'mountpoint': None}]}),
            ('invalid keyboard', {'keyboard': 'canda'}),
            ('hostname with newline', {'hostname': 'test\n'}),
            ('locale with newline', {'locale': 'en_US.UTF-8\n'}),
            ('timezone with newline', {'timezone': 'UTC\n'})):
        path.write_text(json.dumps(dict(good, **change)))
        try:
            backend.load_plan(path)
            check(f'rejects {label}', False)
        except ValueError:
            check(f'rejects {label}', True)

    for swap in ('swapfile', 'none'):
        path.write_text(json.dumps(dict(
            good, encryption={'password': 'test-only'}, swap=swap)))
        check(f'encryption supports {swap}',
              backend.load_plan(path)['swap'] == swap)
    for user in ('root', 'nobody', 'sddm', 'polkitd', 'systemd-network'):
        path.write_text(json.dumps(dict(good, user=user)))
        try:
            backend.load_plan(path)
            check(f'rejects reserved username {user}', False)
        except ValueError as exc:
            check(f'rejects reserved username {user}', 'reserved' in str(exc))
    path.write_text(json.dumps(dict(good, user='synthetic-service')))
    with patch.object(backend.pwd, 'getpwnam',
                      return_value=types.SimpleNamespace(pw_uid=42)):
        try:
            backend.load_plan(path)
            check('rejects other live-system service accounts', False)
        except ValueError as exc:
            check('rejects other live-system service accounts',
                  'reserved' in str(exc))
    path.write_text(json.dumps(dict(good, user='ordinary-user')))
    with patch.object(backend.pwd, 'getpwnam', side_effect=KeyError):
        check('accepts a new regular username',
              backend.load_plan(path)['user'] == 'ordinary-user')
    for name in ('Name, Surname', 'Name:Surname', 'Name=Surname', 'Name\nSurname'):
        path.write_text(json.dumps(dict(good, full_name=name)))
        try:
            backend.load_plan(path)
            check(f'rejects invalid full name {name!r}', False)
        except ValueError:
            check(f'rejects invalid full name {name!r}', True)
    path.write_text(json.dumps(dict(good, full_name='علی رضایی')))
    check('accepts Persian full name',
          backend.load_plan(path)['full_name'] == 'علی رضایی')

    for url in ('http://example.test/repo', 'https://', 'https:///repo',
                'https://example.test/\n[core]', 'https://user:secret@example.test',
                'https://example.test/#fragment', 'https://example.test:bad/repo',
                'https://example.test/\x00'):
        path.write_text(json.dumps(dict(good, target_repo_url=url)))
        try:
            backend.load_plan(path)
            check(f'rejects invalid update URL {url!r}', False)
        except ValueError:
            check(f'rejects invalid update URL {url!r}', True)

    target = Path(tmp) / 'target'
    (target / 'etc').mkdir(parents=True)
    config = target / 'etc/pacman.conf'
    config.write_text(
        '[options]\nArchitecture = auto\n\n'
        ' [orinos] # ISO snapshot\nServer = file:///orinos-repo/x86_64\n'
        '[core]\nInclude = /etc/pacman.d/mirrorlist\n'
        '[orinos]\nServer = file:///old-copy\n'
        '[extra]\nInclude = /etc/pacman.d/mirrorlist\n')
    url = 'https://example.test/orinos/$arch/'
    backend.configure_update_repo(target, url)
    configured = config.read_text()
    backend.configure_update_repo(target, url)
    check('update repository replacement is idempotent',
          config.read_text() == configured)
    check('update repository replaces every old snapshot block',
          configured.count('[orinos]') == 1 and 'file:///' not in configured
          and 'Server = https://example.test/orinos/$arch\n' in configured)
    check('update repository preserves Arch configuration',
          all(s in configured for s in (
              '[options]\nArchitecture = auto', '[core]\nInclude =',
               '[extra]\nInclude =')))
    check('remote update repository requires trusted package and database signatures',
          'SigLevel = Required TrustedOnly\n' in configured)
    with patch.object(backend, 'check_not_busy'), \
            patch.object(backend, 'check_target_disk'), \
            patch.object(backend, 'check_target_empty'), \
            patch.object(backend, 'check_boot_mode', return_value='uefi'), \
            patch.object(backend, 'arch_repositories_reachable',
                          return_value=True), \
            patch.object(backend, 'load_trust', return_value=object()), \
            patch.object(backend, 'verify_remote_database') as signed_database, \
            patch.object(backend, 'repository_available',
                         return_value=True) as repo_available:
        backend.preflight(dict(
            good, disk=str(path), target_repo_url=url), target)
        check('preflight expands pacman repository URL variables',
              repo_available.call_args_list[-1].args[0] ==
               'https://example.test/orinos/x86_64/orinos.db')
        check('preflight authenticates the remote repository before disk operations',
              signed_database.call_args.args[0] == url)
        repo_available.return_value = False
        try:
            backend.preflight(dict(good, disk=str(path)), target)
            check('preflight rejects unavailable repositories', False)
        except backend.PreflightError:
            check('preflight rejects unavailable repositories', True)

    order = []
    with patch.object(backend, 'check_not_busy'), \
            patch.object(backend, 'check_target_disk'), \
            patch.object(backend, 'check_target_empty'), \
            patch.object(backend, 'check_boot_mode', return_value='uefi'), \
            patch.object(backend, 'repository_available',
                         side_effect=lambda _url: order.append('local') or True), \
            patch.object(backend, 'arch_repositories_reachable',
                         side_effect=lambda: order.append('network') or True):
        backend.preflight(dict(good, disk=str(path),
                               repo_url='file:///synthetic/orinos'), target)
    check('file repository is checked before internet reachability',
          order == ['local', 'network'], str(order))

    # A blocked first mirror must not be reported as "no internet".
    class FakeResponse:
        def __init__(self, status):
            self.status = status

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    responses = [OSError('timeout'), FakeResponse(200)]

    def fake_urlopen(request, timeout=None):
        item = responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    with patch.object(backend.urllib.request, 'urlopen',
                      side_effect=fake_urlopen):
        check('backend falls back to the next Arch mirror',
              backend.arch_repositories_reachable() is True)

    with patch.object(backend.urllib.request, 'urlopen',
                      side_effect=OSError('timeout')):
        check('backend reports offline only when every mirror fails',
              backend.arch_repositories_reachable() is False)

    with tempfile.TemporaryDirectory() as repo:
        repo_path = Path(repo)
        repo_url = f'file://{repo_path}'
        database = repo_path / 'orinos.db'
        check('a missing file:// repository is rejected',
              backend.repository_available(f'{repo_url}/missing') is False)
        check('an empty file:// repository directory is rejected',
              backend.repository_available(repo_url) is False)
        (repo_path / 'other.db').write_bytes(b'unrelated database fixture')
        check('a database for another repository is rejected',
              backend.repository_available(repo_url) is False)
        database.mkdir()
        check('a directory named orinos.db is rejected',
              backend.repository_available(repo_url) is False)
        database.rmdir()
        database.touch()
        check('an empty orinos.db is rejected',
              backend.repository_available(repo_url) is False)
        database.write_bytes(b'OrinOs database fixture')
        check('a file:// repository with a database is accepted',
              backend.repository_available(repo_url) is True)
        check('a file cannot be used as a repository directory',
              backend.repository_available(f'{repo_url}/orinos.db') is False)
        with patch.object(Path, 'open', side_effect=PermissionError('denied')):
            check('an unreadable local database is rejected without crashing',
                  backend.repository_available(repo_url) is False)
        database.unlink()
        archive = repo_path / 'orinos.db.tar.gz'
        archive.write_bytes(b'OrinOs database archive fixture')
        database.symlink_to(archive.name)
        check('the repo-add database symlink is accepted',
              backend.repository_available(repo_url) is True)
        archive.unlink()
        check('a dangling database symlink is rejected',
              backend.repository_available(repo_url) is False)

        with patch.object(backend, 'check_not_busy'), \
                patch.object(backend, 'check_target_disk'), \
                patch.object(backend, 'check_target_empty'), \
                patch.object(backend, 'check_boot_mode', return_value='uefi'), \
                patch.object(backend, 'arch_repositories_reachable',
                             return_value=True):
            try:
                backend.preflight(dict(good, disk=str(path), repo_url=repo_url),
                                  target)
                check('preflight rejects a broken local repository', False)
            except backend.PreflightError as exc:
                check('preflight rejects a broken local repository',
                      repo_url in str(exc), str(exc))

    with patch.object(backend.urllib.request, 'urlopen',
                      return_value=FakeResponse(404)):
        check('an HTTP repository that answers 404 is rejected',
              backend.repository_available('https://example.test/orinos.db')
              is False)
    with patch.object(backend.urllib.request, 'urlopen',
                      return_value=FakeResponse(200)):
        check('an HTTP repository that answers 200 is accepted',
              backend.repository_available('https://example.test/orinos.db')
              is True)
    for error in (OSError('timeout'), ValueError('invalid URL')):
        with patch.object(backend.urllib.request, 'urlopen', side_effect=error):
            check(f'an HTTP repository failure ({type(error).__name__}) is rejected',
                  backend.repository_available('https://example.test/orinos.db')
                  is False)

    with patch.object(backend, 'check_not_busy'), \
            patch.object(backend, 'check_target_disk'), \
            patch.object(backend, 'check_target_empty'), \
            patch.object(backend, 'check_boot_mode', return_value='uefi'), \
            patch.object(backend, 'arch_repositories_reachable',
                         return_value=False), \
            patch.object(backend, 'repository_available', return_value=True):
        try:
            backend.preflight(dict(good, disk=str(path)), target)
            check('preflight rejects a machine with no internet', False)
        except backend.PreflightError as exc:
            check('preflight rejects a machine with no internet',
                  'No internet connection' in str(exc), str(exc))

# A preflight refusal must stop main before any installation work starts.
with patch.object(backend.sys, 'argv', [str(BACKEND), 'synthetic-plan.json']), \
        patch.object(backend.os, 'geteuid', return_value=0), \
        patch.object(backend.signal, 'signal'), \
        patch.object(backend, 'installation_lock', return_value=nullcontext()), \
        patch.object(backend, 'load_plan', return_value=good), \
        patch.object(backend, 'preflight',
                     side_effect=backend.PreflightError('test refusal')), \
        patch.object(backend, 'build_disk_layout') as build_layout, \
        patch.object(backend, 'FilesystemHandler') as filesystem, \
        patch.object(backend, '_install') as install, \
        patch.object(backend.sys, 'stderr', new_callable=io.StringIO) as errors:
    try:
        backend.main()
        check('a preflight refusal exits with code 2', False)
    except SystemExit as exc:
        check('a preflight refusal exits with code 2', exc.code == 2)
    check('a preflight refusal reports its reason',
          'PREFLIGHT FAILED: test refusal' in errors.getvalue())
    check('a preflight refusal never creates a disk layout',
          not build_layout.called)
    check('a preflight refusal never creates a filesystem handler',
          not filesystem.called)
    check('a preflight refusal never starts installation', not install.called)

# Use the actual kbd parser without accessing/changing the running console.
for desktop, console in backend.CONSOLE_KEYMAPS.items():
    parsed = subprocess.run(['loadkeys', '--unicode', '--bkeymap', console],
                            capture_output=True)
    check(f'{desktop} maps to a valid console keymap ({console})',
          parsed.returncode == 0, parsed.stderr.decode(errors='replace'))

# --- encrypted-root ordering ------------------------------------------------
backend.validate_partition_ranges([(1, 512), (513, 1000)], 0, 1513)
check('adjacent partitions are valid', True)
for label, ranges in (
        ('overlapping partitions', [(1, 512), (500, 1000)]),
        ('out-of-bounds partition', [(1, 2000)]),
        ('zero-sized partition', [(513, 0)])):
    try:
        backend.validate_partition_ranges(ranges, 0, 1513)
        check(f'rejects {label}', False)
    except ValueError:
        check(f'rejects {label}', True)

with tempfile.TemporaryDirectory() as tmp:
    target = Path(tmp)
    for directory in ('etc', 'boot', 'home/test', 'boot/EFI/refind'):
        (target / directory).mkdir(parents=True, exist_ok=True)
    for filename in ('boot/vmlinuz-linux', 'boot/initramfs-linux.img'):
        (target / filename).write_text('test')
    verify_plan = {'user': 'test', 'bootloader': 'refind'}
    try:
        backend.verify_install(verify_plan, target, 'uefi')
        check('verification rejects missing fstab and rEFInd', False)
    except RuntimeError as exc:
        check('verification rejects missing fstab and rEFInd',
              'fstab' in str(exc) and 'rEFInd' in str(exc))
    (target / 'etc/fstab').write_text(
        'UUID=root / ext4 defaults 0 1\nUUID=boot /boot vfat defaults 0 2\n')
    (target / 'boot/EFI/refind/refind_x64.efi').write_text('test')
    backend.verify_install(verify_plan, target, 'uefi')
    check('verification accepts required rEFInd artifacts', True)
    (target / 'boot/grub/x86_64-efi').mkdir(parents=True)
    (target / 'boot/grub/grub.cfg').write_text('fixture')
    verify_plan['bootloader'] = 'grub'
    loader = target / 'boot/EFI/GRUB/grubx64.efi'
    loader.parent.mkdir()
    for label in ('missing', 'directory', 'empty'):
        if label == 'directory':
            loader.mkdir()
        elif label == 'empty':
            loader.rmdir()
            loader.touch()
        try:
            backend.verify_install(verify_plan, target, 'uefi')
            check(f'GRUB verification rejects {label} EFI executable', False)
        except RuntimeError as exc:
            check(f'GRUB verification rejects {label} EFI executable',
                  'GRUB EFI executable' in str(exc))
    loader.write_bytes(b'nonempty EFI fixture')
    backend.verify_install(verify_plan, target, 'uefi')
    check('GRUB verification accepts its nonempty EFI file', True)

check('cryptsetup is a pre-initramfs package',
      'cryptsetup' in backend.PRE_INITRAMFS_PACKAGES,
      str(backend.PRE_INITRAMFS_PACKAGES))
check('cryptsetup is not in BASE_PACKAGES',
      'cryptsetup' not in backend.BASE_PACKAGES)

src = BACKEND.read_text()
installer_call = src[src.index('with Installer('):src.index(') as installation:')]
check('Installer receives base_packages', 'base_packages=' in installer_call)
check('base_packages repeats archinstall defaults',
      all(p in installer_call or p in src for p in
          ('base', 'sudo', 'linux-firmware', 'mkinitcpio')))
check('no redundant mkinitcpio -P call', 'mkinitcpio -P' not in src)
check('verify_install inspects the initramfs with lsinitcpio',
      'lsinitcpio' in src)

# --- every package we ask for must actually exist ---------------------------
# A typo here is invisible until an install dies deep in pacman, which is why
# it is checked here instead. Our own packages are exempt: they come from the
# [orinos] repository, not from Arch.
wanted = list(backend.BASE_PACKAGES) + list(backend.PRE_INITRAMFS_PACKAGES)
for variant in backend.DESKTOP_PACKAGES:
    wanted += backend.DESKTOP_PACKAGES[variant]

unknown = []
for name in sorted(set(wanted)):
    if name.startswith('orinos-'):
        continue
    info = subprocess.run(['pacman', '-Si', name],
                          capture_output=True, text=True)
    if info.returncode != 0:
        group = subprocess.run(['pacman', '-Spg', name],
                               capture_output=True, text=True)
        if group.returncode != 0 or not group.stdout.strip():
            unknown.append(name)

check('every package the installer requests exists', not unknown,
      f'do not exist in any repository: {unknown}')

print()
if failures:
    print(f'{len(failures)} FAILED: {failures}')
    sys.exit(1)
print('ALL BACKEND SAFETY CHECKS PASS')
