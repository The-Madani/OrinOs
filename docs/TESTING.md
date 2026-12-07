# OrinOs testing

English | [فارسی](TESTING.fa.md)

## Local regression suite

Run from the repository root as a normal user:

```bash
./installer/tests/run-tests.sh
```

The host needs Arch Linux, Python 3, Bash, Git, `pacman`, `repo-add`, GnuPG
(`gpg` and `gpgconf`), `loadkeys` (the
`kbd` package), and PySide6 (the `pyside6` package). Arch's local sync
databases must already be initialized: `pacman -Si base` must succeed.
The suite reads those databases to check package and group names; it never
refreshes them, downloads packages, or changes the host's package state.

If PySide6 is not installed system-wide, use an isolated environment:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r installer/tests/requirements.txt
PYTHON="$PWD/.venv/bin/python" ./installer/tests/run-tests.sh
```

Installing these Python dependencies needs network access once. Subsequent
test runs do not need a network connection. `PYTHON` selects the interpreter
for every test process; activating the environment is optional. The runner
checks dependencies before starting and fails if any test fails.

No target disk, mounted installation, prebuilt OrinOs packages or ISO is
required. The GUI runs offscreen with synthetic disks and mocked network
results. Build checks run in temporary directories with stubbed `sudo`,
`mkarchiso`, `makepkg`, `repo-add` and `pkexec`; they never elevate privileges
or build a real ISO. Temporary test directories are removed automatically.
Python bytecode caches are disabled by the runner.

### ISO build resource use

The desktop build embeds the offline package repository and temporarily keeps
both its staged profile and extracted live root filesystem. Allow at least
20 GiB free after the embedded archives have been copied into the profile.
The builder checks archive space plus that reserve before copying. Compression is
limited to two EROFS workers at normal LZMA level; `mkarchiso` runs with lower
CPU and disk-I/O priority. Build preparation only removes the selected mode's
generated profile and mkarchiso tree, not unrelated contents under `work/`.
KDE Baloo may independently index large source/build trees under the home
directory; excluding the repository's generated `work/` directory from Baloo
can reduce background disk and CPU use without disabling indexing elsewhere.

### Coverage

| Check | What it verifies |
| --- | --- |
| Backend safety | Plan validation, partition bounds, encryption restrictions, local and HTTP repository checks, installation artifacts, and stopping before installation on a preflight refusal |
| Installation flow | Preparation before formatting, process lock through cleanup, lazy library imports, busy/read-only/invalid targets, interrupts, cleanup failures, boot-file sanity, fatal initramfs failures, keymap ordering and duplicate repository replacement |
| Target mounts and swap | Reused fstab cleanup with private backup, dedicated swap UUIDs, cleanup limited to target swap/mappings, mapper ownership and collision refusal |
| Offline manifest | Malformed/duplicate records, explicit empty requests, database alias mismatch and archive corruption despite matching size |
| Chroot calls | No shell syntax passed to `arch_chroot`; locale, root password, repository copy and interruption cleanup contracts |
| Connectivity | Both frontend and backend try another endpoint after timeout, DNS, HTTP or TLS failure, use bounded HEAD requests, and report offline only after all candidates fail |
| Frontend | English/Persian parity, navigation, retained answers, manual partition plans, user validation, private plan files, error paths, cancellation, slow/failed background network checks, duplicate starts and escaped review text |
| ISO profiles | Desktop/terminal package lists, both profile layers, embedded repository files, build-host pacman URL and the arguments passed to `mkarchiso` |
| Local-only ISO repository | Resolves package closure from existing sync databases; publishes only selected cached archives; leaves the previous output intact when a package is missing |
| Release assets | Split reconstruction and checksums, insufficient space, concurrent preparations, copy/publication failure and preservation of existing outputs |
| Desktop branding | Wallpaper command, package assets and live-session unit wiring |
| Repository build | Failed package/database builds preserve the published snapshot; successful builds replace it; launcher logs are private and unique |
| Repository publication | Reader/writer locks, unsafe output rejection, disk-space gate, publication rollback and snapshot preservation if rollback also fails |
| Repository trust | Disposable GnuPG subkeys, pinned fingerprints, tampering, secret/expired keys, redirects and signed repository staging |
| System tools and privacy | Full upgrades, isolated checkupdates database, enrollment refusal, private reports, allowlisted diagnostics, read-only inspection and password redaction |
| Release acceptance | Exact-ISO evidence, missing/duplicate checks, timestamps and candidate/daily-use distinction |

Online-mode local repository availability checks require a readable, nonempty `orinos.db`, including
the symlink created by `repo-add`. A different `*.db`, an empty file, a
directory or a dangling symlink is rejected before installation. This is an
availability check, not verification of database contents, package signatures
or the complete package set. Offline mode additionally validates the manifest,
database checksums, dependency closure and required archive checksums.

### Optional real-library contracts

The default suite stubs archinstall so it cannot scan or mount host disks.
For additional model and base-install checks, run this separately with
archinstall and its Python dependencies available to the chosen interpreter:

```bash
python3 installer/tests/test_archinstall_contract.py
```

An extracted package can be selected with `PYTHONPATH` pointing at its
`site-packages` directory. These tests use the real size/partition/encryption
models for 512- and 4096-byte sectors and the real base-install method to
check that the console keymap exists before package and initramfs operations.
Device discovery, package operations and changes to the host are replaced.
All generated configuration and library logs stay in temporary directories.
This is a library contract check, not an installation or boot test.

## Integration tests still required

Passing the local suite does not prove a new ISO boots or completes a real
installation. Automated boot and installation tests remain separate work. The
source CI workflow runs static checks, regressions and real-library contracts
on pushes/PRs; regressions can be skipped on manual dispatch. It does not build
an ISO or validate installation. GnuPG tests use only disposable fixture keys.

Use disposable VM disks for the procedure in
[`installer/README.md`](../installer/README.md#test-procedure-host--arch-machine-test-in-a-vm-only).
For each intended release, build fresh desktop and terminal ISOs, check live
boot, and run a complete graphical UEFI installation through to the installed
system's login. Exercise erase and manual partitioning, encrypted root, and
failure/cancellation paths separately. Verify the bootloader, user account,
network, locale and OrinOs identity after reboot.

The live image's BIOS boot capability is separate from installation support:
the current installer requires UEFI. Do not run installation tests on the
host's real disks. Real-key provisioning and HTTPS hosting remain operator
release work. See [QUALITY.md](QUALITY.md) for per-image acceptance, performance
baselines and accessibility checks.
