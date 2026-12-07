#!/usr/bin/env python3
"""OrinOs installer backend — archinstall-as-library install script.

Usage (as root, inside the live environment):
    python3 install.py PLAN_JSON

The plan file is a JSON document (produced by the graphical frontend or
hand-written) describing the whole installation:

    {
      "disk": "/dev/vda",
      "wipe": true,
      "partitions": [
        {"kind": "create", "start_mib": 1, "size_mib": 512,
         "fs": "fat32", "mountpoint": "/boot"},
        {"kind": "create", "start_mib": 513, "size_mib": 0,
         "fs": "ext4", "mountpoint": "/"}
      ],
      "user": "orin",
      "password": "secret",
      "hostname": "orinos",
      "repo_url": "file:///orinos-repo/x86_64"
    }

- wipe=true  → "erase disk" mode: the disk is wiped and the 'create'
  entries are the new layout (size_mib=0 means "rest of the disk").
- wipe=false → dual-boot mode: the disk is NOT wiped. 'existing' entries
  keep their data and filesystem untouched — only the mountpoint is
  written to the target's fstab. 'create' entries carve new partitions
  out of free space (size_mib=0 means "rest of the free gap").

A file:// repo_url is copied into the installed system, so the target's
pacman.conf keeps consuming the [orinos] repository after reboot.
"""

from __future__ import annotations

import json
from contextlib import contextmanager
import fcntl
import os
import re
import shlex
import shutil
import tempfile
import subprocess
import sys
import signal
import stat
import urllib.request
import pwd
from urllib.parse import unquote, urlsplit
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# Available next to this file both in the package and the source checkout.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from offline_repo import OFFLINE_REPO, pacman_config, verify_repository
from repository_trust import (SIGNED_POLICY, install_pacman_trust, load_trust,
                              verify_remote_database)

INSTALL_LOCK_PATH = Path('/run/orinos-installer.lock')
_library_loaded = False


def load_installation_library() -> None:
    """Import the disk-scanning library only while main owns the install lock."""
    global _library_loaded, device_handler, FilesystemHandler, Installer
    global MirrorListHandler, DeviceModification, DiskEncryption
    global DiskLayoutConfiguration, DiskLayoutType, EncryptionType, FilesystemType
    global ModificationStatus, PartitionFlag, PartitionModification, PartitionType
    global Size, Unit, CustomRepository, MirrorConfiguration, SignCheck, SignOption
    global Password, User, Bootloader, LocaleConfiguration
    if _library_loaded:
        return
    from archinstall.lib.disk.device_handler import device_handler
    from archinstall.lib.disk.filesystem import FilesystemHandler
    from archinstall.lib.installer import Installer
    from archinstall.lib.mirror.mirror_handler import MirrorListHandler
    from archinstall.lib.models.device import (
        DeviceModification, DiskEncryption, DiskLayoutConfiguration,
        DiskLayoutType, EncryptionType, FilesystemType, ModificationStatus,
        PartitionFlag, PartitionModification, PartitionType, Size, Unit,
    )
    from archinstall.lib.models.mirrors import (
        CustomRepository, MirrorConfiguration, SignCheck, SignOption,
    )
    from archinstall.lib.models.users import Password, User
    from archinstall.lib.models.bootloader import Bootloader
    from archinstall.lib.models.locale import LocaleConfiguration
    _library_loaded = True

# Arch endpoints used only to answer "is this machine online at all?".
# A single mirror is not a connectivity test: geo.mirror.pkgbuild.com is
# unreachable on some networks (IPv6-only or blocked), and treating that as
# offline stops an otherwise working install. Each URL is tried in turn.
ARCH_REPO_CHECK_URLS = [
    'https://geo.mirror.pkgbuild.com/core/os/x86_64/core.db',
    'https://mirrors.edge.kernel.org/archlinux/core/os/x86_64/core.db',
    'https://archlinux.org/',
    'https://mirror.rackspace.com/archlinux/core/os/x86_64/core.db',
]


def arch_repositories_reachable():
    """Return True when any Arch endpoint answers over HTTPS."""
    for url in ARCH_REPO_CHECK_URLS:
        try:
            request = urllib.request.Request(url, method='HEAD')
            with urllib.request.urlopen(request, timeout=3) as response:
                if response.status == 200:
                    return True
        except (OSError, ValueError):
            continue
    return False


def repository_available(url):
    """Check the OrinOs repository before touching the disk.

    A file:// repository directory must expose the nonempty, readable
    orinos.db that pacman will request. Follow repo-add's normal symlink,
    but do not accept another repository's database or a broken link.
    HTTP(S) URLs point at orinos.db and use a HEAD request.
    """
    if url.startswith('file:///'):
        database = Path(unquote(urlsplit(url).path)) / 'orinos.db'
        try:
            if not database.is_file():
                return False
            with database.open('rb') as stream:
                return bool(stream.read(1))
        except (OSError, ValueError):
            return False
    try:
        request = urllib.request.Request(url, method='HEAD')
        with urllib.request.urlopen(request, timeout=8) as response:
            return response.status == 200
    except (OSError, ValueError):
        return False


BASE_PACKAGES = [
    'base',
    'linux',
    'linux-firmware',
    'grub',
    'os-prober',
    'efibootmgr',
    'networkmanager',
    'openssh',
    'sudo',
    'fish',
    'kitty',
    'sddm',
    'fastfetch',
    'orinos-branding',
    # Wallpaper + colour scheme. Installed in the base set so it lands in
    # every installation, not only the full-desktop variant.
    'orinos-desktop',
    'orinos-system',
]

# Packages that must exist before archinstall runs mkinitcpio.
#
# The mkinitcpio 'encrypt' hook does `add_binary 'cryptsetup'`, which resolves
# the binary through PATH and calls `error` (and therefore fails the whole
# build) when it is absent. minimal_installation() runs mkinitcpio before
# add_additional_packages(), so anything needed by that hook has to be part of
# the base package set handed to the Installer constructor instead.
PRE_INITRAMFS_PACKAGES = [
    'cryptsetup',
]

# archinstall adds these for filesystem, CPU and bootloader choices. Check the
# whole set offline, including filesystems discovered on existing partitions.
LIBRARY_PACKAGES = [
    'kbd', 'btrfs-progs', 'dosfstools', 'xfsprogs', 'f2fs-tools',
    'amd-ucode', 'intel-ucode', 'refind',
]

DESKTOP_PACKAGES = {
    # Minimal Plasma: core desktop, terminal and file manager.
    # plasma-desktop pulls in plasma-workspace (which carries kwin, the
    # session and the applets), so naming a session package separately would
    # only risk naming one that does not exist.
    'minimal': [
        'plasma-desktop',
        'konsole',
        'dolphin',
    ],
    # Full Plasma: the complete 'plasma' group (apps, system settings, ...).
    # Recommended for most users.
    'full': [
        'plasma',
    ],
}


def desktop_packages(variant: str) -> list:
    return DESKTOP_PACKAGES.get(variant, DESKTOP_PACKAGES['full'])


def load_plan(path: Path) -> dict:
    with open(path) as fh:
        plan = json.load(fh)
    if not isinstance(plan, dict):
        raise ValueError('plan must be an object')
    for key in ('disk', 'wipe', 'partitions', 'user', 'password',
                'hostname', 'repo_url'):
        if key not in plan:
            raise ValueError(f'plan is missing required key: {key}')
    plan.setdefault('desktop', 'full')
    if not isinstance(plan['desktop'], str) or plan['desktop'] not in DESKTOP_PACKAGES:
        raise ValueError('unknown desktop variant')
    plan.setdefault('install_mode', 'online')
    plan.setdefault('timezone', 'UTC')
    plan.setdefault('keyboard', 'us')
    plan.setdefault('locale', 'en_US.UTF-8')
    plan.setdefault('autologin', False)
    plan.setdefault('encryption', None)
    plan.setdefault('swap', 'swapfile')
    plan.setdefault('swap_size_mib', 0)
    plan.setdefault('root_fs', 'ext4')
    plan.setdefault('bootloader', 'grub')
    plan.setdefault('disk_label', 'orinos')
    plan.setdefault('full_name', '')
    plan.setdefault('root_password', '')
    plan.setdefault('clock_24h', True)
    _validate_plan(plan)
    return plan


USERNAME_RE = re.compile(r'^[a-z_][a-z0-9_-]{0,31}$')
# Accounts created by the base system and the services we install, even if
# the build/live host does not have those packages installed yet.
RESERVED_USERNAMES = frozenset({
    'root', 'bin', 'daemon', 'mail', 'ftp', 'http', 'nobody', 'dbus',
    'sddm', 'polkitd', 'avahi', 'uuidd', 'tss',
})
HOSTNAME_RE = re.compile(r'^[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?$')
LOCALE_RE = re.compile(r'^[A-Za-z]{2,3}_[A-Za-z]{2}(\.[A-Za-z0-9-]+)?(@\w+)?$')
TZ_RE = re.compile(r'^[A-Za-z0-9_+-]+(/[A-Za-z0-9_+-]+){0,2}$')
KEYMAP_RE = re.compile(r'^[A-Za-z0-9_.-]+$')
# XKB identifiers are not Linux console keymap names. Where kbd has no
# equivalent, use US on the console and retain the selected desktop layout.
CONSOLE_KEYMAPS = {
    'us': 'us', 'gb': 'uk', 'de': 'de', 'fr': 'fr', 'es': 'es',
    'it': 'it', 'ru': 'ru', 'ir': 'fa', 'tr': 'trq', 'ara': 'us',
    'br': 'br-abnt2', 'ca': 'cf', 'jp': 'jp106', 'kr': 'us',
    'cn': 'us', 'in': 'us', 'nl': 'nl', 'se': 'sv-latin1',
    'ch': 'sg', 'pl': 'pl',
}


def _validate_plan(plan: dict) -> None:
    """Reject values that are later interpolated into commands or files.

    The plan comes from a GUI or is hand-written. Reject invalid types and
    values before filesystem operations, without logging password contents.
    """
    for key in ('user', 'hostname', 'locale', 'timezone', 'keyboard',
                'disk', 'password', 'repo_url', 'full_name', 'root_password',
                'disk_label'):
        if not isinstance(plan.get(key), str):
            raise ValueError(f'{key} must be a string')
        if '\x00' in plan[key]:
            raise ValueError(f'{key} must not contain NUL characters')
    for key in ('wipe', 'autologin', 'clock_24h'):
        if type(plan.get(key)) is not bool:
            raise ValueError(f'{key} must be a boolean')
    for key, choices in {
        'bootloader': ('grub', 'systemd-boot', 'refind', 'none'),
        'swap': ('none', 'swapfile', 'partition'),
        'root_fs': ('ext4', 'btrfs', 'xfs', 'f2fs'),
        'install_mode': ('online', 'offline'),
    }.items():
        if plan.get(key) not in choices:
            raise ValueError(f'unsupported {key}')
    if not plan['password']:
        raise ValueError('password must not be empty')
    validate_repo_url(plan['repo_url'])
    partitions = plan.get('partitions')
    if not isinstance(partitions, list) or not partitions:
        raise ValueError('partitions must be a non-empty list')
    mounts, devices = set(), set()
    for entry in partitions:
        if not isinstance(entry, dict):
            raise ValueError('partition must be an object')
        mp = entry.get('mountpoint')
        if mp is not None:
            if mp not in ('/', '/boot', '/home') or mp in mounts:
                raise ValueError('invalid or duplicate mountpoint')
            mounts.add(mp)
        if entry.get('kind') == 'create':
            for key in ('start_mib', 'size_mib'):
                if type(entry.get(key)) is not int or entry[key] < 0:
                    raise ValueError(f'{key} must be a non-negative integer')
            if entry['start_mib'] < 1:
                raise ValueError('partition must start after the disk header')
            fs = entry.get('fs')
            if fs not in ('ext4', 'btrfs', 'xfs', 'f2fs', 'fat32', 'linux-swap'):
                raise ValueError('unsupported filesystem')
            if mp == '/boot' and (fs != 'fat32' or entry['size_mib'] < 512):
                raise ValueError('/boot requires at least 512 MiB FAT32')
            if mp in ('/', '/home') and fs not in ('ext4', 'btrfs', 'xfs', 'f2fs'):
                raise ValueError('root and home require a Linux filesystem')
            if fs == 'linux-swap' and mp is not None:
                raise ValueError('swap cannot have a mountpoint')
        elif entry.get('kind') == 'existing' and not plan['wipe']:
            dev = entry.get('dev')
            if not valid_device_path(dev) or dev in devices:
                raise ValueError('invalid or duplicate existing device')
            devices.add(dev)
            if mp == '/' and plan.get('encryption'):
                raise ValueError('encryption requires a newly created root partition')
        else:
            raise ValueError('invalid partition kind')
    if not {'/', '/boot'} <= mounts:
        raise ValueError('root and boot partitions are required')
    if not USERNAME_RE.fullmatch(plan['user']):
        raise ValueError(f'invalid user name: {plan["user"]!r}')
    if plan['user'] in RESERVED_USERNAMES or plan['user'].startswith('systemd-'):
        raise ValueError('user name is reserved for a system account')
    try:
        account = pwd.getpwnam(plan['user'])
    except KeyError:
        account = None
    if account is not None and (account.pw_uid < 1000 or account.pw_uid == 65534):
        raise ValueError('user name is reserved for a system account')
    if not HOSTNAME_RE.fullmatch(plan['hostname']):
        raise ValueError(f'invalid hostname: {plan["hostname"]!r}')
    if not LOCALE_RE.fullmatch(plan['locale']):
        raise ValueError(f'invalid locale: {plan["locale"]!r}')
    if not TZ_RE.fullmatch(plan['timezone']):
        raise ValueError(f'invalid timezone: {plan["timezone"]!r}')
    try:
        ZoneInfo(plan['timezone'])
    except (ValueError, ZoneInfoNotFoundError):
        raise ValueError('unknown timezone') from None
    if not KEYMAP_RE.fullmatch(plan['keyboard']):
        raise ValueError(f'invalid keyboard layout: {plan["keyboard"]!r}')
    if not valid_device_path(plan['disk']):
        raise ValueError(f'disk must be a /dev path: {plan["disk"]!r}')
    full_name = plan.get('full_name') or ''
    if any(c in full_name for c in ':\n\r,='):
        raise ValueError('full_name must not contain : , = or newlines')
    if any(ord(c) < 32 or ord(c) == 127 for c in plan['disk_label']):
        raise ValueError('disk_label must not contain control characters')
    for key in ('password', 'root_password'):
        value = plan.get(key) or ''
        if '\n' in value or '\r' in value:
            raise ValueError(f'{key} must not contain newlines')
    swap_mib = plan.get('swap_size_mib', 0)
    if type(swap_mib) is not int or swap_mib < 0:
        raise ValueError('swap_size_mib must be a non-negative integer')
    if plan['swap'] == 'partition' and not any(
            entry.get('fs') == 'linux-swap' for entry in partitions):
        raise ValueError('Partition swap requires a swap partition in the layout')
    enc = plan.get('encryption')
    if enc is not None and (not isinstance(enc, dict) or
                           not isinstance(enc.get('password'), str) or
                           not enc['password']):
        raise ValueError('encryption requires a non-empty password')
    if enc and any(c in enc['password'] for c in '\x00\r\n'):
        raise ValueError('encryption password must not contain NUL or newlines')
    if enc and (plan['swap'] == 'partition' or any(
            p.get('fs') == 'linux-swap' for p in partitions)):
        raise ValueError('Encrypted installations require a swapfile or no swap')
    if plan['keyboard'] not in CONSOLE_KEYMAPS:
        raise ValueError('unsupported desktop keyboard layout')
    update_url = plan.get('target_repo_url')
    if update_url is not None:
        validate_update_repo_url(update_url)


def valid_device_path(path) -> bool:
    return (isinstance(path, str) and
            re.fullmatch(r'/dev/[A-Za-z0-9_./:+-]+', path) is not None and
            '..' not in Path(path).parts)


def validate_repo_url(url: str, *, update: bool = False) -> None:
    """Do not allow configuration lines or credentials in a repository URL."""
    message = ('target_repo_url must be an HTTPS repository URL' if update else
               'repo_url must be an HTTP(S) or absolute file repository URL')
    if (not isinstance(url, str) or
            not url.startswith(('https://',) if update else
                               ('https://', 'http://', 'file:///')) or
            any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in url)):
        raise ValueError(message)
    try:
        parsed = urlsplit(url)
        _ = parsed.port  # Accessing this property validates the port.
        valid = (parsed.scheme in (('https',) if update else ('https', 'http')) and
                 parsed.hostname and
                  parsed.username is None and parsed.password is None and
                  not parsed.fragment and not parsed.query)
        if not update and parsed.scheme == 'file':
            path = unquote(parsed.path)
            valid = (url.startswith('file:///') and not parsed.netloc and
                     path.startswith('/') and path != '/' and
                     '..' not in Path(path).parts and
                     not any(c.isspace() or ord(c) < 32 or ord(c) == 127
                             for c in path) and
                     not parsed.fragment and not parsed.query)
    except ValueError:
        valid = False
    if not valid:
        raise ValueError(message)


def validate_update_repo_url(url: str) -> None:
    validate_repo_url(url, update=True)


def configure_update_repo(target: Path, url: str) -> None:
    """Replace, rather than append, the target's snapshot repository."""
    validate_update_repo_url(url)
    config = target / 'etc/pacman.conf'
    text = pacman_config_without_orinos(config.read_text())
    config.write_text(text.rstrip() + '\n\n[orinos]\n'
                      f'SigLevel = {SIGNED_POLICY}\n'
                      f'Server = {url.rstrip("/")}\n')
    settings = target / 'etc/orinos'
    settings.mkdir(parents=True, exist_ok=True)
    (settings / 'update-repo-url').write_text(url.rstrip('/') + '\n')


def pacman_config_without_orinos(text: str) -> str:
    """Remove all prior snapshot sections before configuring one repository."""
    kept, in_orinos = [], False
    for line in text.splitlines(keepends=True):
        section = re.fullmatch(r'\s*\[([^]]+)\]\s*(?:#.*)?', line.rstrip('\n'))
        if section:
            in_orinos = section[1] == 'orinos'
        if not in_orinos:
            kept.append(line)
    return ''.join(kept)


def configure_grub_identity(target: Path, *, dual_boot: bool) -> None:
    """Set identity before grub-mkconfig; preserve unrelated kernel options."""
    path = target / 'etc/default/grub'
    if not path.is_file():
        return
    settings = {
        'GRUB_DISTRIBUTOR': '"OrinOs"',
        'GRUB_BACKGROUND': '"/usr/share/backgrounds/orinos-grub.png"',
        'GRUB_COLOR_NORMAL': '"light-gray/black"',
        'GRUB_COLOR_HIGHLIGHT': '"cyan/black"',
    }
    if dual_boot:
        settings['GRUB_DISABLE_OS_PROBER'] = 'false'
    text = path.read_text()
    for key, value in settings.items():
        text, count = re.subn(rf'(?m)^\s*{key}=.*$', f'{key}={value}', text)
        if not count:
            text = text.rstrip() + f'\n{key}={value}\n'
    path.write_text(text)


def _build_encryption(plan: dict, modification: DeviceModification
                      ) -> DiskEncryption | None:
    """LUKS encryption when the plan requests it, else None.

    archinstall only encrypts the partitions listed in ``partitions`` and
    refuses an empty list for plain LUKS. The root partition is encrypted;
    /boot stays readable so the bootloader can load the kernel.
    """
    spec = plan.get('encryption')
    if not spec:
        return None
    to_encrypt = [p for p in modification.partitions
                  if p.mountpoint == Path('/')]
    if not to_encrypt:
        raise ValueError('encryption requested but the plan has no / '
                         'partition to encrypt')
    check_encryption_mappings(to_encrypt)
    return DiskEncryption(
        encryption_type=EncryptionType.LUKS,
        encryption_password=Password(plaintext=spec['password']),
        partitions=to_encrypt,
    )


def check_encryption_mappings(partitions):
    for partition in partitions:
        mapper = Path('/dev/mapper') / partition.mapper_name
        if mapper.exists() or mapper.is_symlink():
            raise ValueError(f'Encryption mapping {mapper} is already in use. '
                             'Close it before starting a new installation.')


def validate_partition_ranges(ranges, minimum, maximum):
    """Reject overlapping/out-of-bounds intervals before filesystem writes."""
    previous_end = minimum
    for start, length in sorted(ranges, key=lambda item: item[0]):
        end = start + length
        if start < previous_end or end <= start or end > maximum:
            raise ValueError('Partitions overlap or exceed usable disk space')
        previous_end = end


def build_disk_layout(plan: dict) -> DiskLayoutConfiguration:
    disk_path = Path(plan['disk'])
    device = device_handler.get_device(disk_path)
    if not device:
        raise ValueError(f'No device found for {disk_path}')

    sector_size = device.device_info.sector_size
    disk_end = device.device_info.total_size
    wipe = bool(plan['wipe'])

    modification = DeviceModification(device, wipe=wipe)

    existing = {str(info.path): info for info in device.partition_infos}
    # Keep 1 MiB free at the end: the backup GPT header lives there, and
    # archinstall rejects a partition that overlaps it.
    usable_end = disk_end.gpt_end()
    ranges = ([] if wipe else
              [(info.start, info.length) for info in device.partition_infos])

    for entry in plan['partitions']:
        mp = entry.get('mountpoint')
        mountpoint = Path(mp) if mp else None

        if entry['kind'] == 'create':
            start = Size(int(entry.get('start_mib', 0)), Unit.MiB,
                         sector_size)
            size_mib = int(entry.get('size_mib', 0))
            if size_mib > 0:
                length = Size(size_mib, Unit.MiB, sector_size)
            else:
                # "Rest of the free gap": stop at the next existing
                # partition after `start` (dual-boot), else at the disk end.
                limit = usable_end
                if not wipe:
                    later = [i.start for i in device.partition_infos
                             if i.start > start]
                    if later:
                        limit = min(later)
                length = (limit - start).align()
            fs_type = FilesystemType(entry['fs'])
            ranges.append((start, length))
            flags = []
            # ESP flag makes archinstall mount the ESP in the target's
            # fstab; without it /boot stays unmounted after reboot.
            if mountpoint == Path('/boot'):
                flags = [PartitionFlag.BOOT, PartitionFlag.ESP]
            modification.add_partition(PartitionModification(
                status=ModificationStatus.CREATE,
                type=PartitionType.PRIMARY,
                start=start,
                length=length,
                mountpoint=mountpoint,
                fs_type=fs_type,
                flags=flags,
                mount_options=[],
            ))
        elif entry['kind'] == 'existing' and not wipe:
            info = existing.get(entry['dev'])
            if info is None:
                raise ValueError(
                    f'{entry["dev"]} is not a partition of {disk_path}')
            if not mountpoint:
                continue  # untouched partition — not part of OrinOs
            fs_name = info.fs_type.value if info.fs_type else ''
            if mountpoint == Path('/boot') and (
                    fs_name not in ('fat32', 'vfat') or
                    info.length < Size(512, Unit.MiB, sector_size)):
                raise ValueError('Existing /boot must be FAT32, at least 512 MiB')
            if mountpoint in (Path('/'), Path('/home')) and fs_name not in (
                    'ext4', 'btrfs', 'xfs', 'f2fs'):
                raise ValueError('Existing root/home must use a Linux filesystem')
            flags = list(info.flags)
            if mountpoint == Path('/boot') \
                    and PartitionFlag.ESP not in flags:
                flags = flags + [PartitionFlag.BOOT, PartitionFlag.ESP]
            modification.add_partition(PartitionModification(
                status=ModificationStatus.EXIST,
                type=info.type,
                start=info.start,
                length=info.length,
                fs_type=info.fs_type,
                dev_path=info.path,
                partn=info.partn,
                partuuid=info.partuuid,
                uuid=info.uuid,
                flags=flags,
                mountpoint=mountpoint,
                mount_options=[],
            ))
        else:
            raise ValueError('Invalid partition kind or existing partition '
                             'in erase-disk mode')

    validate_partition_ranges(
        ranges, Size(0, Unit.MiB, sector_size), usable_end)
    root = next((part for part in modification.partitions
                 if part.mountpoint == Path('/')), None)
    swap_mib = plan.get('swap_size_mib', 0) if plan.get('swap') == 'swapfile' else 0
    required_mib = 20 * 1024 + swap_mib
    if root is None or root.length < Size(required_mib, Unit.MiB, sector_size):
        raise ValueError(f'Root partition needs at least {required_mib} MiB '
                         '(20 GiB for OrinOs plus the selected swapfile).')
    return DiskLayoutConfiguration(
        config_type=DiskLayoutType.Default,
        device_modifications=[modification],
        disk_encryption=_build_encryption(plan, modification),
    )


def create_mirror_config(orinos_repo_url: str) -> MirrorConfiguration:
    """Mirror configuration for the target's pacman.conf.

    Only the OrinOs repository is pinned. Arch's own mirrors are left to
    archinstall, which writes a generated mirrorlist.
    """
    mirror_config = MirrorConfiguration()
    mirror_config.custom_repositories = [
        CustomRepository(
            name='orinos',
            url=orinos_repo_url,
            sign_check=(SignCheck.Required if orinos_repo_url.startswith('https://')
                        else SignCheck.Optional),
            sign_option=SignOption.TrustedOnly,
        ),
    ]
    return mirror_config


def stage(name: str) -> None:
    """Emit a machine-readable stage marker for the GUI progress bar."""
    print(f'[orinos-stage] {name}', flush=True)


class PreflightError(RuntimeError):
    """A pre-flight safety check failed; nothing has been written yet."""


@contextmanager
def installation_lock():
    """Serialize installers sharing /mnt and the live pacman configuration.

    Keep the lock file in place: unlinking a locked inode allows a third
    process to acquire a new file while another process still holds the old one.
    """
    fd = None
    try:
        try:
            fd = os.open(INSTALL_LOCK_PATH, os.O_CREAT | os.O_RDWR |
                         os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise PreflightError('The installer lock is not a regular file.')
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise PreflightError(
                'Cannot acquire the installer lock; another installer may be '
                'running or the lock is inaccessible.') from exc
        yield
    finally:
        if fd is not None:
            os.close(fd)


@contextmanager
def preserve_live_pacman_config(enabled: bool, path=Path('/etc/pacman.conf')):
    """Reserve a restoration copy before disk writes or live-overlay exhaustion."""
    if not enabled:
        yield None
        return
    path = Path(path)
    temporary = None
    try:
        original = path.read_text()
        mode = stat.S_IMODE(path.stat().st_mode)
        fd, temporary = tempfile.mkstemp(prefix='.orinos-pacman-', dir=path.parent)
        with os.fdopen(fd, 'w') as stream:
            stream.write(original)
        os.chmod(temporary, mode)
    except OSError as exc:
        if temporary is not None:
            Path(temporary).unlink(missing_ok=True)
        raise PreflightError(f'Cannot preserve the live pacman configuration: {exc}') from exc
    failed = False
    try:
        yield original
    except BaseException:
        failed = True
        raise
    finally:
        try:
            os.replace(temporary, path)
        except OSError as exc:
            message = (f'Cannot restore the live pacman configuration: {exc}. '
                       f'Original configuration is preserved at {temporary}')
            if not failed:
                raise RuntimeError(message) from exc
            print(f'WARNING: {message}', file=sys.stderr)


def target_pacman_config(original: str, repo_url: str) -> str:
    """Restore normal Arch repositories and retain the selected local snapshot."""
    return (pacman_config_without_orinos(original).rstrip() + '\n\n[orinos]\n'
            'SigLevel = Optional\n'
            f'Server = {repo_url.rstrip("/")}\n')


def run(cmd: list) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, check=False)


def findmnt_value(mountpoint: Path, column: str) -> str:
    """Single findmnt column for the filesystem mounted at `mountpoint`."""
    proc = run(['findmnt', '-n', '-o', column, '--target', str(mountpoint)])
    return proc.stdout.strip() if proc.returncode == 0 else ''


def check_target_disk(disk: str) -> None:
    """Only a writable whole block disk may be partitioned."""
    if not Path(disk).is_block_device():
        raise PreflightError('The installation target must be a block disk.')
    proc = run(['lsblk', '-dnro', 'TYPE,RO', disk])
    if proc.returncode != 0 or [row.split() for row in proc.stdout.splitlines()] != [['disk', '0']]:
        raise PreflightError('The installation target must be a writable whole disk.')


def check_not_busy(disk: str) -> None:
    """Refuse to touch a disk that is mounted, in use or has holders.

    Partitioning a mounted disk corrupts whatever is running from it, and a
    disk with active holders (LVM, mdraid, dm-crypt) must be torn down by the
    operator first -- guessing here loses data.
    """
    proc = run(['lsblk', '-nrpo', 'NAME,TYPE,MOUNTPOINTS', disk])
    if proc.returncode != 0:
        raise PreflightError(
            f'lsblk could not inspect {disk}: {proc.stderr.strip()}')

    mounted = []
    holders = []
    lines = proc.stdout.splitlines()
    if not lines or any(len(line.split()) < 2 for line in lines):
        raise PreflightError(f'lsblk returned no usable device information for {disk}.')
    for line in lines:
        fields = line.split()
        name, kind, mounts = fields[0], fields[1], fields[2:]
        # lsblk lists the disk's *children*; anything that is neither the
        # disk itself nor a plain partition is a stacked device on top of
        # it (LVM, mdraid, dm-crypt, multipath ...).
        if kind not in ('disk', 'part'):
            holders.append(f'{name} ({kind})')
        mounted += mounts

    if mounted:
        raise PreflightError(
            f'{disk} has mounted partitions or active swap: '
            f'{", ".join(sorted(set(mounted)))}. Unmount them before '
            'installing.')
    if holders:
        raise PreflightError(
            f'{disk} is in use by {", ".join(holders)}. Tear down the '
            'LVM / RAID / encrypted mappings before installing.')


def check_target_empty(mountpoint: Path) -> None:
    """A stale /mnt from an aborted run must not be reused silently."""
    if mountpoint.is_symlink() or mountpoint.is_mount():
        raise PreflightError(f'{mountpoint} is already mounted or is a symbolic link.')
    if not mountpoint.exists():
        return
    entries = [p for p in mountpoint.iterdir() if p.name not in ('lost+found',)]
    if entries:
        raise PreflightError(
            f'{mountpoint} is not empty ({len(entries)} entries) — a '
            'previous install may have been interrupted. Clear it before '
            'retrying.')


def check_boot_mode() -> str:
    """Return 'uefi' or 'bios'; the bootloader must match the firmware."""
    if Path('/sys/firmware/efi').is_dir():
        return 'uefi'
    return 'bios'


def check_encryption_support() -> None:
    """cryptsetup must exist before an encrypted layout is attempted."""
    if shutil.which('cryptsetup') is None:
        raise PreflightError(
            'cryptsetup is not installed, so LUKS encryption cannot be '
            'used. Reinstall without encryption or add the package.')


def installation_packages(plan: dict) -> list[str]:
    """Packages the live resolver must find for this selected installation."""
    packages = ['base', 'sudo', 'linux-firmware', 'mkinitcpio', 'linux']
    packages.extend(BASE_PACKAGES)
    packages.extend(LIBRARY_PACKAGES)
    packages.extend(desktop_packages(plan.get('desktop', 'full')))
    if plan.get('encryption'):
        packages.extend(PRE_INITRAMFS_PACKAGES)
    return sorted(set(packages))


def preflight(plan: dict, mountpoint: Path) -> str:
    """Run every safety check before a single byte is written."""
    disk = plan['disk']
    check_target_disk(disk)

    # Both modes: partitioning or formatting under a mounted filesystem
    # corrupts it, and dual-boot still rewrites the partition table.
    check_not_busy(disk)

    check_target_empty(mountpoint)

    if plan.get('encryption'):
        check_encryption_support()

    mode = check_boot_mode()
    if mode == 'bios':
        raise PreflightError(
            'The current partition layout requires UEFI. Reboot the live '
            'medium in UEFI mode before installing.')
    boot_choice = plan.get('bootloader', 'grub')
    if boot_choice == 'systemd-boot' and mode == 'bios':
        raise PreflightError(
            'systemd-boot needs UEFI firmware, but this machine booted '
            'in BIOS mode. Choose GRUB or rEFInd instead.')
    if mode == 'bios' and plan.get('encryption'):
        raise PreflightError(
            'Encrypted root requires UEFI firmware for the bootloader to '
            'unlock it at boot; this machine is in BIOS mode.')

    install_mode = plan.get('install_mode', 'online')
    repo_urls = [plan['repo_url']]
    if plan.get('target_repo_url'):
        repo_urls.append(plan['target_repo_url'])
    plan['_repository_trust'] = None
    signed_urls = {url for url in repo_urls if url.startswith('https://')}
    if signed_urls:
        try:
            trust = load_trust()
            plan['_repository_trust'] = trust
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            raise PreflightError(f'Cannot establish trusted OrinOs updates: {exc}') from exc

    # Local repositories are checked first. The offline archive repository is
    # separate from the OrinOs snapshot and must resolve every package chosen
    # for this plan before any target disk can be modified.
    if install_mode == 'offline':
        repo_path = (Path(unquote(urlsplit(plan['repo_url']).path)).resolve()
                     if plan['repo_url'].startswith('file:///') else None)
        if repo_path != OFFLINE_REPO.resolve():
            raise PreflightError(
                'Offline installation must use the verified local package repository.')
        try:
            verify_repository(OFFLINE_REPO,
                              requested=installation_packages(plan))
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            raise PreflightError(
                f'Offline package repository is unavailable or incomplete: {exc}') from exc

    for url in repo_urls:
        # pacman expands these in Server=; urllib does not.
        url = url.replace('$arch', 'x86_64').replace('$repo', 'orinos')
        if url.startswith('file:///'):
            if not repository_available(url):
                raise PreflightError(f'Repository is unavailable: {url}')
        elif install_mode == 'online' and url.startswith(('https://', 'http://')):
            url = url.rstrip('/') + '/orinos.db'
            # Network reachability is checked below, before this remote HEAD.

    if install_mode == 'online':
        if not arch_repositories_reachable():
            raise PreflightError(
                'No internet connection detected. Connect the machine to the '
                'internet and start the installer again.')
        for url in repo_urls:
            if url.startswith(('https://', 'http://')):
                url = url.replace('$arch', 'x86_64').replace('$repo', 'orinos')
                url = url.rstrip('/') + '/orinos.db'
                if not repository_available(url):
                    raise PreflightError(f'Repository is unavailable: {url}')
        if signed_urls:
            try:
                for url in sorted(signed_urls):
                    verify_remote_database(url, plan['_repository_trust'])
            except (ValueError, OSError, subprocess.SubprocessError) as exc:
                raise PreflightError(f'Cannot authenticate the OrinOs repository: {exc}') from exc

    print(f'Pre-flight checks passed (firmware: {mode}, '
          f'target: {disk}, mountpoint: {mountpoint}).')
    return mode


def unmount_all(mountpoint: Path, *, strict: bool = False) -> None:
    """Unmount the target; preserve the original error on failed installs."""
    try:
        mounted = run(['findmnt', '-rn', '-o', 'TARGET', '--mountpoint', str(mountpoint)])
        if mounted.returncode == 1:
            return  # Formatting may have failed before the first mount.
        if mounted.returncode != 0:
            raise RuntimeError('Cannot inspect target mounts during cleanup.')
        result = subprocess.run(
            ['umount', '-R', str(mountpoint)],
            capture_output=True, text=True, check=False, timeout=60)
        if result.returncode != 0:
            raise RuntimeError(f'Cannot unmount {mountpoint}: {result.stderr.strip()}')
    except (OSError, subprocess.SubprocessError, RuntimeError) as exc:
        if strict:
            raise RuntimeError(f'Target cleanup failed: {exc}') from exc
        print(f'WARNING: target cleanup failed: {exc}', file=sys.stderr)


def mapper_backing_devices(mapper: Path) -> set[str]:
    """Read kernel ownership instead of trusting a mapper's reusable name."""
    device = mapper.resolve(strict=True)
    return {entry.name for entry in
            (Path('/sys/class/block') / device.name / 'slaves').iterdir()}


def release_target_devices(disk_config) -> None:
    """Release only swap and encrypted devices belonging to this layout."""
    swaps = [part.dev_path for modification in disk_config.device_modifications
             for part in modification.partitions
             if str(part.fs_type) == 'linux-swap' and part.dev_path]
    if swaps:
        active = run(['swapon', '--show', '--noheadings', '--raw', '--output', 'NAME'])
        if active.returncode:
            raise RuntimeError(f'Cannot inspect active swap: {active.stderr.strip()}')
        active_devices = {Path(line).resolve() for line in active.stdout.splitlines()
                          if line.strip()}
        for device in swaps:
            if Path(device).resolve() in active_devices:
                result = run(['swapoff', str(device)])
                if result.returncode:
                    raise RuntimeError(f'Cannot deactivate target swap {device}: '
                                       f'{result.stderr.strip()}')

    encryption = disk_config.disk_encryption
    if not encryption:
        return
    for partition in encryption.partitions:
        if not partition.dev_path or not partition.mapper_name:
            continue
        mapper = Path('/dev/mapper') / partition.mapper_name
        if not mapper.exists() and not mapper.is_symlink():
            continue
        expected = Path(partition.dev_path).resolve().name
        if mapper_backing_devices(mapper) != {expected}:
            raise RuntimeError(f'Refusing to close {mapper}: it belongs to another device')
        result = run(['cryptsetup', 'close', str(mapper)])
        if result.returncode:
            raise RuntimeError(f'Cannot close target encryption mapping {mapper}: '
                               f'{result.stderr.strip()}')


def cleanup_installation(mountpoint: Path, disk_config, *, strict=False) -> None:
    """Attempt every cleanup step without replacing an installation failure."""
    problems = []
    for action in (lambda: unmount_all(mountpoint, strict=True),
                   lambda: release_target_devices(disk_config)):
        try:
            action()
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            problems.append(str(exc))
    if problems:
        message = 'Target cleanup failed: ' + '; '.join(problems)
        if strict:
            raise RuntimeError(message)
        print(f'WARNING: {message}', file=sys.stderr)


def prepare_target_fstab(target: Path, disk_config) -> None:
    """Replace this installation's mount entries while preserving other mounts."""
    path = target / 'etc/fstab'
    if not path.resolve().is_relative_to(target.resolve()):
        raise RuntimeError('Target fstab resolves outside the installation root')
    original = path.read_text() if path.is_file() else ''
    managed = {str(part.mountpoint) for modification in disk_config.device_modifications
               for part in modification.partitions if part.mountpoint}
    kept = []
    for line in original.splitlines(keepends=True):
        fields = line.split()
        if not fields or fields[0].startswith('#'):
            kept.append(line)
        elif (len(fields) < 2 or fields[1] not in managed) and (
                len(fields) < 3 or fields[2] != 'swap'):
            kept.append(line)
    text = ''.join(kept)
    if text != original:
        fd, backup = tempfile.mkstemp(prefix='fstab.orinos-backup-', dir=path.parent)
        with os.fdopen(fd, 'w') as stream:
            stream.write(original)
        print(f'Previous fstab saved to {backup}')
    path.write_text(text.rstrip() + '\n')


def write_target_swap(target: Path, plan, disk_config) -> None:
    """genfstab's target prefix excludes /dev swap partitions; add them explicitly."""
    entries = []
    if plan.get('swap') == 'swapfile' and plan.get('swap_size_mib', 0) > 0:
        entries.append('/swapfile none swap defaults 0 0\n')
    for modification in disk_config.device_modifications:
        for part in modification.partitions:
            if str(part.fs_type) != 'linux-swap':
                continue
            if not part.dev_path:
                raise RuntimeError('Swap partition has no device path after formatting')
            result = run(['blkid', '-s', 'UUID', '-o', 'value', str(part.dev_path)])
            uuid = result.stdout.strip()
            if result.returncode or not re.fullmatch(r'[A-Fa-f0-9-]+', uuid):
                raise RuntimeError(f'Cannot identify target swap partition {part.dev_path}')
            entries.append(f'UUID={uuid} none swap defaults 0 0\n')
    if entries:
        with (target / 'etc/fstab').open('a') as stream:
            stream.writelines(entries)


def main() -> None:
    def interrupted(signum, frame):
        # Repeated Cancel clicks must not interrupt unmounting or restoration.
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, interrupted)
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(1)

    # The very first thing a user sees if something is wrong is this banner,
    # so say who is running and what is available before anything else.
    print(f'OrinOs installer backend starting '
          f'(uid={os.geteuid()}, python={sys.version.split()[0]})', flush=True)

    if os.geteuid() != 0:
        print('This installer must run as root.', file=sys.stderr)
        sys.exit(1)

    mountpoint = Path('/mnt')

    # Every destructive check runs before anything is written, so a refusal
    # leaves the machine exactly as it was.
    stage('preparing')
    try:
        try:
            plan = load_plan(Path(sys.argv[1]))
        except (OSError, ValueError) as exc:
            raise PreflightError(str(exc)) from exc
        repo_url = plan['repo_url'].replace('$arch', 'x86_64').replace('$repo', 'orinos')
        with installation_lock():
            try:
                firmware = preflight(plan, mountpoint)
                load_installation_library()
                disk_config = build_disk_layout(plan)
                mirror_list_handler = MirrorListHandler()
                mirror_config = create_mirror_config(repo_url)
                fs_handler = FilesystemHandler(disk_config)
                # Network checks and library discovery can take time. A desktop
                # automount during that interval must still stop disk writes.
                check_not_busy(plan['disk'])
                if disk_config.disk_encryption:
                    check_encryption_mappings(disk_config.disk_encryption.partitions)
            except Exception as exc:
                raise PreflightError(str(exc)) from exc

            with preserve_live_pacman_config(True) as original_pacman_config:
                if repo_url.startswith('https://'):
                    try:
                        install_pacman_trust(plan['_repository_trust'])
                    except (ValueError, OSError, subprocess.SubprocessError) as exc:
                        raise PreflightError(f'Cannot initialize repository trust: {exc}') from exc
                stage('partitioning')
                if plan['wipe']:
                    print(f'WARNING: erasing {plan["disk"]} completely.')
                else:
                    print(f'Dual-boot install on {plan["disk"]}: existing partitions '
                          'assigned to OrinOs are reused without formatting; '
                          'installation changes their files.')
                try:
                    fs_handler.perform_filesystem_operations()
                    _install(plan, disk_config, mirror_list_handler, mirror_config,
                             repo_url, mountpoint, firmware,
                             original_pacman_config=original_pacman_config)
                except BaseException:
                    # Include Ctrl-C / SIGTERM, without hiding the original failure.
                    cleanup_installation(mountpoint, disk_config)
                    raise
                else:
                    # archinstall's context syncs logs but does not unmount the target.
                    cleanup_installation(mountpoint, disk_config, strict=True)
    except PreflightError as exc:
        print(f'PREFLIGHT FAILED: {exc}', file=sys.stderr)
        sys.exit(2)
    stage('done')
    print('OrinOs install finished. Check for warnings above, then reboot.')


def run_minimal_installation(installation, **kwargs):
    """Avoid the keymap machine and make initramfs failure fatal."""
    keyboard_setter = installation.set_keyboard_language
    mkinitcpio = installation.mkinitcpio

    def require_initramfs(*args, **options):
        if not mkinitcpio(*args, **options):
            raise RuntimeError('Failed to generate initramfs; the target cannot boot. '
                               'See the mkinitcpio errors above.')
        return True

    installation.set_keyboard_language = lambda _layout: True
    installation.mkinitcpio = require_initramfs
    try:
        return installation.minimal_installation(**kwargs)
    finally:
        installation.set_keyboard_language = keyboard_setter
        installation.mkinitcpio = mkinitcpio


def set_install_mirrors(installation, handler, config, *, on_target=False):
    # archinstall appends custom repositories, and base installation already
    # copies the live config onto the target. Normalize both calls and retries.
    path = ((installation.target / 'etc/pacman.conf') if on_target else
            Path('/etc/pacman.conf'))
    path.write_text(pacman_config_without_orinos(path.read_text()))
    installation.set_mirrors(handler, config, on_target=on_target)


def _install(plan, disk_config, mirror_list_handler, mirror_config,
             repo_url, mountpoint, firmware, *, original_pacman_config=None):
    """Run the installation inside the archinstall Installer context."""
    # base_packages replaces archinstall's default set, so the defaults
    # (base, sudo, linux-firmware, mkinitcpio) have to be repeated here.
    base_packages = ['base', 'sudo', 'linux-firmware', 'mkinitcpio']
    if plan.get('encryption'):
        base_packages += PRE_INITRAMFS_PACKAGES

    with Installer(
        mountpoint,
        disk_config,
        base_packages=base_packages,
        kernels=['linux'],
        silent=True,
    ) as installation:
        if plan.get('install_mode') == 'offline':
            repo_path = Path(unquote(urlsplit(repo_url).path)).resolve()
            Path('/etc/pacman.conf').write_text(
                '[options]\nArchitecture = x86_64\nSigLevel = Optional\n'
                'LocalFileSigLevel = Optional\nParallelDownloads = 1\n\n'
                '[orinos]\nSigLevel = Optional\n'
                f'Server = file://{repo_path}\n')
        else:
            set_install_mirrors(installation, mirror_list_handler, mirror_config)
        stage('mounting')
        installation.mount_ordered_layout()

        # Copy local repositories onto the mounted target disk, preserving
        # the absolute path used by pacman.conf (including /opt/orinos-offline
        # for offline installs). Never stage the archives in the live overlay.
        # HTTP(S) URLs need no copy.
        if repo_url.startswith('file://'):
            src = Path(unquote(urlsplit(repo_url).path))
            if src.is_dir():
                dest = installation.target / src.relative_to('/')
                shutil.copytree(src, dest, dirs_exist_ok=True)

        stage('base-system')
        locale_config = LocaleConfiguration(
            kb_layout=CONSOLE_KEYMAPS[plan['keyboard']],
            sys_lang=plan['locale'],
            sys_enc=(plan['locale'].split('.', 1)[1].split('@')[0]
                     if '.' in plan['locale'] else 'UTF-8'))
        # archinstall's keyboard setter boots the target in a temporary
        # systemd-nspawn machine and waits for its login prompt. That path
        # hangs in the live installer, where there is no system bus for
        # `systemd-run --machine=archinstall`. The console keymap is already
        # written by set_vconsole(); write the console and X11 settings below
        # without booting the target.
        run_minimal_installation(
            installation, hostname=plan['hostname'],
            locale_config=locale_config)

        for name in ('vmlinuz-linux', 'initramfs-linux.img'):
            image = installation.target / 'boot' / name
            if not image.is_file() or image.stat().st_size == 0:
                raise RuntimeError(f'Base installation produced no usable {name}; '
                                   'the target cannot boot.')

        if plan.get('_repository_trust'):
            install_pacman_trust(plan['_repository_trust'], installation.target)

        # The base setup can copy the live pacman.conf or leave packaged
        # defaults. Configure one [orinos] section in either case.
        set_install_mirrors(installation, mirror_list_handler, mirror_config,
                            on_target=True)

        # Locale, timezone and keyboard layout as picked in the GUI.
        # archinstall's arch_chroot() does NOT run a shell (the command is
        # shlex-split), so '>', '&&', '||' and '|' would be passed to the
        # program as literal arguments. Plain files are written from Python.
        locale, timezone, keyboard = (
            plan['locale'], plan['timezone'], plan['keyboard'])
        target = installation.target

        (target / 'etc/locale.conf').write_text(f'LANG={locale}\n')
        # Keep the FONT= line archinstall wrote; only replace KEYMAP=.
        vconsole = target / 'etc/vconsole.conf'
        kept = [ln for ln in (vconsole.read_text().splitlines()
                              if vconsole.is_file() else [])
                if not ln.startswith('KEYMAP=')]
        vconsole.write_text('\n'.join(
            [f'KEYMAP={CONSOLE_KEYMAPS[keyboard]}'] + kept) + '\n')

        localtime = target / 'etc/localtime'
        localtime.unlink(missing_ok=True)
        installation.arch_chroot(
            f'ln -s /usr/share/zoneinfo/{shlex.quote(timezone)} '
            '/etc/localtime')

        # X11/SDDM layout. /etc/default/keyboard is Debian-only; on Arch the
        # equivalent is an xorg.conf.d snippet.
        xorg_dir = target / 'etc/X11/xorg.conf.d'
        xorg_dir.mkdir(parents=True, exist_ok=True)
        (xorg_dir / '00-keyboard.conf').write_text(
            'Section "InputClass"\n'
            '    Identifier "system-keyboard"\n'
            '    MatchIsKeyboard "on"\n'
            f'    Option "XkbLayout" "{keyboard}"\n'
            'EndSection\n')

        # Writing LANG into /etc/locale.conf is not enough: the locale itself
        # only exists after locale-gen has compiled it. locale.gen lines are
        # "<name> <charset>" (not the bare name), and en_US stays available
        # as a fallback for programs that do not ship the chosen locale.
        wanted = []
        time_locale = 'en_GB.UTF-8' if plan['clock_24h'] else 'en_US.UTF-8'
        for loc in (locale, 'en_US.UTF-8', time_locale):
            charset = loc.split('.', 1)[1].split('@')[0] \
                if '.' in loc else 'UTF-8'
            line = f'{loc} {charset}'
            if line not in wanted:
                wanted.append(line)
        (target / 'etc/locale.gen').write_text('\n'.join(wanted) + '\n')
        installation.arch_chroot('locale-gen')

        # What is actually mounted at / decides how swap and the label are
        # handled; plan['root_fs'] is only a hint and can disagree with the
        # partition list.
        root_fs = findmnt_value(mountpoint, 'FSTYPE') or plan['root_fs']

        # Swap: either a swap partition (created by the GUI as a partition
        # with mountpoint None) or a swapfile sized by the plan. The file is
        # only created and listed in fstab; swapon inside the chroot is
        # pointless and the swap is enabled by fstab on first boot.
        swap_mib = int(plan.get('swap_size_mib', 0))
        if plan.get('swap') == 'swapfile' and swap_mib > 0:
            if root_fs == 'btrfs':
                # A plain dd file on btrfs is a COW file and swapon rejects
                # it; mkswapfile creates a correct NOCOW one.
                installation.arch_chroot(
                    f'btrfs filesystem mkswapfile --size {swap_mib}m '
                    '/swapfile')
            else:
                installation.arch_chroot(
                    f'dd if=/dev/zero of=/swapfile bs=1M '
                    f'count={swap_mib} status=none')
                installation.arch_chroot('chmod 600 /swapfile')
                installation.arch_chroot('mkswap /swapfile')

        stage('packages')
        installation.add_additional_packages(
            BASE_PACKAGES + desktop_packages(plan['desktop']))
        installation.enable_service('NetworkManager.service')
        installation.enable_service('sddm.service')

        # Optional automatic desktop login (off by default, like every
        # mainstream distro: a password-protected session is the default).
        if plan.get('autologin'):
            sddm_dir = target / 'etc/sddm.conf.d'
            sddm_dir.mkdir(parents=True, exist_ok=True)
            (sddm_dir / '00-autologin.conf').write_text(
                '[Autologin]\n'
                f'User={plan["user"]}\n'
                'Session=plasma\n'
                'Relogin=true\n')

        # Apply identity and dual-boot discovery before add_bootloader builds
        # grub.cfg. os-prober is installed above as part of BASE_PACKAGES.
        configure_grub_identity(target, dual_boot=not plan['wipe'])

        stage('bootloader')
        boot_choice = plan.get('bootloader', 'grub')
        if boot_choice == 'none':
            print('Skipping bootloader installation (user chose none).')
        elif boot_choice == 'systemd-boot':
            installation.add_bootloader(Bootloader.Systemd)
        elif boot_choice == 'refind':
            installation.add_bootloader(Bootloader.Refind)
        else:
            installation.add_bootloader(Bootloader.Grub)

        stage('users')
        username = plan['user']
        # GECOS full name and an explicit root password when the user set one.
        gecos = plan.get('full_name') or username
        installation.create_users(
            User(
                username=username,
                password=Password(plaintext=plan['password']),
                sudo=True,
            ),
        )
        # usermod -c is the root-side way to set GECOS (chfn can ask for
        # authentication, and the old "2>/dev/null || true" tail was handed
        # to chfn as arguments because there is no shell here).
        installation.arch_chroot(
            f'usermod -c {shlex.quote(gecos)} {shlex.quote(username)}')

        if plan.get('root_password'):
            # Set the *root* password (the old code changed the user's), in
            # plaintext through stdin so it never appears in a command line.
            subprocess.run(
                ['arch-chroot', '-S', str(target), 'chpasswd'],
                input=f'root:{plan["root_password"]}\n', text=True,
                check=True)

        # orinos-desktop applies the OrinOs wallpaper and colour scheme from
        # a user unit, so it has to be enabled inside the user's home or the
        # account would boot into stock Breeze. Done as the user (before the
        # shell switch below) so every directory has the right owner, and
        # including default.target.wants, which the old code never created.
        unit_dir = f'/home/{username}/.config/systemd/user'
        installation.arch_chroot(
            f'runuser -u {username} -- mkdir -p {unit_dir}/default.target.wants')
        installation.arch_chroot(
            f'runuser -u {username} -- ln -sf '
            '/usr/lib/systemd/user/orinos-desktop.service '
            f'{unit_dir}/default.target.wants/orinos-desktop.service')

        # archinstall's User model has no shell field and useradd defaults
        # to bash; fish is in BASE_PACKAGES so make it the login shell.
        installation.arch_chroot(f'usermod -s /usr/bin/fish {username}')
        installation.arch_chroot(
            f'runuser -u {username} -- kwriteconfig6 --file plasma-localerc '
            f'--group Formats --key LC_TIME {time_locale}')

        # orinos-branding places /etc/os-release + /etc/issue via a rule in
        # /etc/tmpfiles.d (higher precedence than Arch's /usr/lib rule, which
        # would otherwise be treated as duplicate). The explicit path applies
        # the rule immediately; at boot systemd applies it anyway.
        stage('branding')
        installation.arch_chroot(
            'systemd-tmpfiles --create /etc/tmpfiles.d/orinos-branding.conf'
        )

        # Volume label on the root filesystem so it is identifiable in a
        # file manager or parted. Done from the host against the real mount:
        # inside the chroot findmnt reports btrfs sources as /dev/x[/@] and
        # the old script needed a shell for its if/fi, which does not exist.
        label = (plan.get('disk_label') or 'orinos')
        root_dev = (findmnt_value(mountpoint, 'SOURCE') or '').split('[')[0]
        if root_dev and root_fs.startswith('ext'):
            r = run(['e2label', root_dev, label[:16]])
        elif root_dev and root_fs == 'btrfs':
            r = run(['btrfs', 'filesystem', 'label', str(mountpoint), label])
        else:
            r = None  # xfs/f2fs/... cannot be relabelled while mounted
        if r is not None and r.returncode != 0:
            print(f'WARNING: could not set volume label: {r.stderr.strip()}',
                  file=sys.stderr)

        prepare_target_fstab(target, disk_config)
        installation.genfstab()
        write_target_swap(target, plan, disk_config)
        if plan.get('target_repo_url'):
            configure_update_repo(target, plan['target_repo_url'])
        elif repo_url.startswith('file://'):
            if (plan.get('install_mode') == 'offline'
                    and original_pacman_config is not None):
                (target / 'etc/pacman.conf').write_text(
                    target_pacman_config(original_pacman_config, repo_url))
            print('WARNING: OrinOs packages use the ISO repository snapshot. '
                  'Configure an HTTPS [orinos] repository for future updates.')
        # pacman's packaged defaults replace the build-time configuration.
        # Apply the terminal progress preferences after repository setup.
        pacman_conf = target / 'etc/pacman.conf'
        text = pacman_conf.read_text()
        options = text.split('[options]', 1)
        if len(options) != 2:
            raise RuntimeError('Target pacman.conf has no [options] section')
        section = options[1].split('\n[', 1)[0]
        missing = [name for name in ('Color', 'ILoveCandy')
                   if not re.search(rf'(?m)^\s*{name}\s*$', section)]
        if missing:
            pacman_conf.write_text(text.replace(
                '[options]', '[options]\n' + '\n'.join(missing), 1))
        verify_install(plan, mountpoint, firmware)


def verify_install(plan: dict, mountpoint: Path, firmware: str) -> None:
    """Check the installed system is actually bootable before declaring done.

    Runs while /mnt is still mounted, so a missing bootloader or an unusable
    initramfs is reported now rather than as a black screen after reboot.
    """
    problems = []

    def check(label: str, cmd: list):
        proc = run(cmd)
        if proc.returncode != 0:
            problems.append(f'{label}: {proc.stderr.strip() or "failed"}')

    def check_file(label: str, path: Path):
        if not path.is_file() or path.stat().st_size == 0:
            problems.append(f'{label} is missing or empty')

    check_file('kernel image', mountpoint / 'boot/vmlinuz-linux')
    check_file('initramfs', mountpoint / 'boot/initramfs-linux.img')
    check('root filesystem', ['test', '-d', str(mountpoint / 'etc')])
    check('user account', ['test', '-d',
                           str(mountpoint / f'home/{plan["user"]}')])
    fstab = mountpoint / 'etc/fstab'
    entries = []
    if fstab.is_file():
        entries = [line.split() for line in fstab.read_text().splitlines()
                   if line.strip() and not line.lstrip().startswith('#')]
    for mp in ('/', '/boot'):
        matches = [row for row in entries if len(row) >= 4 and row[1] == mp]
        if not matches:
            problems.append(f'fstab has no {mp} entry')
        elif len(matches) != 1:
            problems.append(f'fstab has duplicate {mp} entries')

    boot_choice = plan.get('bootloader', 'grub')
    if boot_choice == 'grub':
        check_file('GRUB configuration', mountpoint / 'boot/grub/grub.cfg')
        if firmware == 'uefi':
            check('GRUB EFI modules',
                  ['test', '-e', str(mountpoint / 'boot/grub/x86_64-efi')])
            # grub-install uses --bootloader-id=GRUB. Its module directory
            # alone is not a bootable EFI executable on the ESP.
            loader = mountpoint / 'boot/EFI/GRUB/grubx64.efi'
            check_file('GRUB EFI executable', loader)
        else:
            check('GRUB BIOS image',
                  ['test', '-e', str(mountpoint / 'boot/grub/i386-pc')])
    elif boot_choice == 'systemd-boot':
        check_file('systemd-boot loader', mountpoint /
                   'boot/EFI/systemd/systemd-bootx64.efi')
        candidates = (list((mountpoint / 'boot/loader/entries').glob('*.conf')) +
                      list((mountpoint / 'boot/EFI/Linux').glob('*.efi')))
        if not any(p.is_file() and p.stat().st_size for p in candidates):
            problems.append('systemd-boot has no boot entries or UKI')
    elif boot_choice == 'refind':
        if not any(p.is_file() and p.stat().st_size
                   for p in (mountpoint / 'boot/EFI').glob('**/refind_x64.efi')):
            problems.append('rEFInd EFI loader is missing or empty')

    if plan.get('encryption'):
        # The encrypt hook does `add_binary cryptsetup`; if cryptsetup was
        # missing at build time mkinitcpio exits non-zero and the initramfs
        # ships without it, which boots into an emergency shell instead of
        # asking for the LUKS password. Verify the binary is really inside.
        initramfs = mountpoint / 'boot/initramfs-linux.img'
        if initramfs.is_file():
            listing = run(['lsinitcpio', str(initramfs)])
            # lsinitcpio prints symlinks as "path -> target".
            entries = [e.split(' -> ')[0].strip().lstrip('./')
                       for e in listing.stdout.splitlines()]
            if listing.returncode != 0:
                problems.append(
                    f'initramfs unreadable: {listing.stderr.strip()}')
            elif 'usr/bin/cryptsetup' not in entries:
                problems.append(
                    'initramfs has no cryptsetup binary — an encrypted root '
                    'would boot into an emergency shell')
        else:
            problems.append('initramfs missing, cannot verify LUKS support')

    if problems:
        raise RuntimeError(
            'The installation finished but verification failed:\n  - '
            + '\n  - '.join(problems))

    print('Verification passed: kernel, initramfs, bootloader and user '
          'account are all in place.')


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print('\nInterrupted by the user.', file=sys.stderr)
        sys.exit(130)
    except Exception:
        # The traceback is the only thing that says why a run stopped, and a
        # failure with no output is indistinguishable from a success in the
        # log the user is asked to read. Print it in full and exit non-zero.
        import traceback
        traceback.print_exc()
        print('\nThe installation failed. Nothing further was attempted.',
              file=sys.stderr)
        sys.exit(1)
