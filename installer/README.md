# OrinOs Installer

Installs OrinOs onto a target disk using archinstall's documented library
APIs (the Phase 6 decision — see
[docs/INSTALLER-EVALUATION.md](../docs/INSTALLER-EVALUATION.md)).

## What it does

`install.py` (running inside the live environment, as root) installs OrinOs
onto a target disk from a JSON plan file:

1. **Erase-disk mode** (`wipe: true`): ESP (512 MiB, `/boot`) + ext4 root,
   whole-disk wipe.
2. **Dual-boot mode** (`wipe: false`): the disk is NOT wiped. Existing
    partitions assigned to OrinOs (`/boot`, `/`) are reused without formatting;
    installation changes files on those partitions. New partitions are carved
    out of free space. Unassigned partitions are left alone.
3. `[orinos]` custom repository via `MirrorConfiguration` /
   `CustomRepository` — from the repo embedded in the live ISO
   (`file:///orinos-repo`, copied into the target) or an HTTP test URL.
4. Base install + `plasma` + `sddm` + `fish` + branding package
   (`orinos-branding` from `[orinos]`).
5. GRUB bootloader install (menu entry "OrinOs"), `NetworkManager` +
   `sddm` enabled.
6. A regular sudo user with fish as their shell.

## Files

```
install.py                     archinstall library install script (plan JSON)
gui/orinos_installer.py        graphical installer frontend (PySide6)
../packages/orinos-installer/  packaging (launcher, .desktop, polkit rule)
../packages/                   OrinOs package sources (PKGBUILDs)
../packages/build-repo.sh      builds the [orinos] repo from ../packages/
```

`packages/build-repo.sh` stages the canonical Python sources from
`installer/` alongside the installer PKGBUILD. They are declared in `source`,
so a source archive made from that staging directory is self-contained.
Build through `packages/build-repo.sh`, not directly in the package directory.

Installation currently requires UEFI firmware. The live ISO can still boot
in BIOS mode, but the installer rejects that mode before changing the disk.
The final page offers explicit reboot; unimplemented automatic reboot and
release-note checkboxes are no longer shown.

Manual partitioning supports existing partitions and multiple new partitions
inside each free-space gap. Use a swapfile or no swap in manual mode; automatic
erase mode additionally supports a dedicated swap partition.

Encrypted installs support a swapfile on the encrypted root or no swap.
A dedicated unencrypted swap partition is rejected in both the GUI and
backend. Desktop keyboard layouts (XKB) are mapped separately to Linux
console keymaps; layouts with no console equivalent use US on the console.

The root partition needs 20 GiB plus the selected swapfile size, with a separate
ESP of at least 512 MiB. Undersized layouts are rejected before formatting.
Existing root filesystems keep unrelated fstab entries; entries for the newly
assigned mountpoints and old swap are replaced, with a private backup at
`/etc/fstab.orinos-backup-*`. Swap partitions are recorded explicitly by UUID.

### Installation safety

A process lock serializes installers sharing `/mnt` and the live package
configuration. Disk-scanning library imports occur only after the lock and
initial safety checks. Plan, layout and repository configuration failures
stop before formatting; disk use is checked again immediately before writes.
Only writable whole block disks are accepted, and an existing mounted target
or symlink is refused. Input validation rejects NUL passwords, malformed
repository URLs and invalid time zones before installation.

The selected console keymap is passed into the base installation before its
initramfs is generated. Target filesystems are unmounted after success as well
as failure and interruption. Cleanup failure prevents a success result;
failure-path cleanup preserves the original error and prints a warning.
Cleanup also deactivates target swap and closes the target's encryption
mapping after checking its backing device. Unrelated swap and mappings are
left alone. Occupied encryption names stop installation before disk changes;
repeated cancellation cannot interrupt cleanup with another SIGTERM.
The graphical network check runs in a background thread, with a pending state
and retry control. See [testing](../docs/TESTING.md) for local regressions and
the separate VM procedure.

Keyboard settings are written directly into the target's console and X11
configuration. Base installation bypasses archinstall's temporary systemd
machine used by its keyboard setter, which stalled the live installer at the
base-system stage. Offline progress text describes the local repository, and
the cancel confirmation offers “Cancel installation” and “Keep installing”.

Failure to generate initramfs aborts the base installation immediately. Kernel
and initramfs files must be nonempty before subsequent setup, and final boot
artifacts are checked again before unmounting. Package failures are reported
without waiting for terminal input. Both installation modes restore the live
pacman configuration; repository setup replaces prior `[orinos]` sections so
retries and archinstall's copied config cannot duplicate them.
The live configuration backup is allocated before installation, so restoring it
does not need a new copy when the live overlay is full. If restoration fails,
the original stays at the reported `.orinos-pacman-*` path; an existing install
failure remains the primary error, and success is refused otherwise.

Offline preflight validates the manifest's structure and unique package
records, checks the database and its `orinos.db` alias against the same digest,
and verifies every resolved archive. Filesystem, microcode and bootloader
packages selected by archinstall are included in the offline checks.

### Optional future OrinOs updates

No hosted service is required or enabled by default. The installed system
keeps the embedded ISO repository snapshot; Arch's repositories still receive
their normal online updates, but the snapshot cannot supply newer OrinOs
packages.

If a real HTTPS pacman repository is published later, place its **directory**
URL in `/etc/orinos/update-repo-url` in the live image before installation.
The installer checks availability before disk operations and replaces only
the target's `[orinos]` block. `ORINOS_UPDATE_REPO_URL` can override this for
direct launches, but is intentionally not forwarded by the privileged
launcher. No URL or hosting account is created automatically. Public free
hosting can be used; a paid server is not necessary.

The embedded local snapshot can accept unsigned packages. HTTPS OrinOs updates
require a public key and full fingerprint provisioned in
`/etc/orinos/repository-key.asc` and `repository-key.fingerprint`. Online
preflight authenticates the database before disk writes; the target requires
trusted package and database signatures. Offline installs can provision that
pinned future channel without contacting it. No remote key is trusted on its
own. See [UPDATES.md](../docs/UPDATES.md) for staging, enrollment and key recovery.

Release preparation is documented in [RELEASING.md](../docs/RELEASING.md).
Final VM validation is deferred until the candidate ISO is built.

## Graphical frontend

`gui/orinos_installer.py` wraps the same backend:

language (English/Persian) → welcome → disk (auto-erase or manual
partitioning for dual-boot, with Verify) → user → summary → install →
done.

- The manual disk mode matches EndeavourOS-level completeness:
  per-disk partition tables, mountpoint assignment, partition creation
  in free space, and layout validation before continuing.
- Ships packaged as `orinos-installer` (`/usr/bin/orinos-installer`,
  desktop entry "Install OrinOs", polkit rule for the passwordless live
  user).
- The repo URL is resolved automatically: direct-launch `ORINOS_REPO_URL` →
  `/etc/orinos/repo-url` → `file:///orinos-repo/x86_64` when the embedded
  repository exists. No VM-specific host address is assumed. Packaged launches
  use the config file because privilege elevation clears environment variables.
  Without a configured OrinOs repository, the installer reports a clear error.
- When there is no network but `/opt/orinos-offline/x86_64` is present, the GUI
  selects offline mode. The backend verifies its manifest and all package
  archives before disk writes; a locally-present directory alone does not
  prove that the repository is complete.

## Status — backend verified (2026-09-24)

The full flow was verified in a virt-manager/KVM VM: online install of
base + Plasma + sddm + fish + `orinos-branding` from the locally served
`[orinos]` repo; the installed system booted via GRUB into SDDM/Plasma with
`os-release` reporting OrinOs and fish as the user's shell. Findings and
fixes are recorded in
[docs/INSTALLER-EVALUATION.md](../docs/INSTALLER-EVALUATION.md).

Since then the backend gained the JSON-plan interface (erase-disk +
dual-boot modes) and the graphical frontend ships as the
`orinos-installer` package inside the desktop live ISO. GUI click-through
verification in a VM is the current test target.

## Test procedure (host = Arch machine, test in a VM only)

Prerequisites on the host: `makepkg`, `repo-add` (base-devel), `qemu`
desktop with KVM, and the built OrinOs live ISO.

```bash
# 1. Build the desktop live ISO (also builds the [orinos] repo if missing)
./build-iso.sh desktop

# 2. Boot out/orinos-desktop-*.iso in a VM on the same network as the
#    host; the live session auto-logs into Plasma as `liveuser` and a
#    desktop icon "Install OrinOs" starts the graphical installer.

# 3. After the install completes, reboot the VM and verify:
#    - GRUB boots the installed system
#    - SDDM shows a graphical Plasma login
#    - fastfetch reports OS: OrinOs (from orinos-branding)
#    - the created user logs in with fish
```

The backend can also be driven directly inside the live environment
(as root):

```bash
python3 /usr/lib/orinos-installer/install.py /path/to/plan.json
```

## Pass criteria

- Install completes without archinstall errors; post-install check passes.
- Installed system boots to a working Plasma (SDDM) session.
- `/etc/os-release` on the installed system is the OrinOs branding file
  (proving `[orinos]` was consumed during install).
- `pacman.conf` on the installed system contains the `[orinos]` block.
