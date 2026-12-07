# Quality and release acceptance

The product scope is [PRODUCT.md](../PRODUCT.md). Candidate and daily-use checks
are defined in [release-criteria.json](release-criteria.json). These are release
requirements, not claims that the current tree or an older ISO has passed.

Implementation and packaging come first. Run the completed source checks and
regressions, then assemble the candidate and perform installation/boot tests.
Do not build an ISO and run its VM simultaneously on a constrained host.

## Record evidence for the actual image

After building the final image:

```bash
python3 scripts/release_quality.py init \
  --iso out/orinos-desktop-YYYY.MM.DD-x86_64.iso \
  --source-commit FULL_BUILD_COMMIT --variant desktop \
  --audience candidate --output out/validation-desktop.json
```

Every item starts pending. For each check, record `result`, `profile`, an ISO
8601 `tested_at` with timezone, and `evidence` describing the observed outcome
and any saved logs/captures. Do not put names, credentials or personal hardware
serials in a public report. A pass must describe actual execution. A failed or
pending mandatory check blocks completion. Only suspend/resume may be explicitly
not-applicable on a candidate VM, with its limitation explained. Daily-use status
requires its hardware and update/recovery checks; it cannot use that exception.

```bash
python3 scripts/release_quality.py check out/validation-desktop.json \
  --iso out/orinos-desktop-YYYY.MM.DD-x86_64.iso
```

The validator checks report structure, required checks and the image hash. It
cannot independently prove a human observation. Reports remain operator
assertions; keep the referenced evidence. Editing an ISO invalidates its prior
report. A terminal image has its own hash, source record and live/rescue checks.

## Source and installation checks

Run `python3 scripts/check-source.py`, the unprivileged regression runner and
the real archinstall contract checks described in [TESTING.md](TESTING.md).
All must succeed on the intended source snapshot. Source CI runs static checks
and regressions for pushes/PRs; it does not prove an ISO installation works.

The initial offline VM profile is **4 GiB RAM, 2 vCPU, UEFI and no NIC**, with a
new disposable disk of at least 40 GiB. Open it graphically so the installation
is observable. Never use a host disk. Record the ISO checksum, VM configuration,
bootloader and filesystem for every scenario:

- Automatic erase install, complete progress, boot without ISO and account login.
- Manual install in free space with a preserved fixture partition; compare its
  contents before and after. Exercise the supported alternate bootloaders and
  filesystems separately when advertising them.
- Encrypted root, passphrase prompt, chosen swap and installed-system boot.
- Corrupt/missing repository input and undersized root refused before writes.
- Cancellation before writes, during package operations and repeated cancellation;
  no false success, target mounts/swap/mappings released, live config restored.

Use a separate disposable online scenario for network/upgrade testing. Verify
DNS, audio output and microphone, screen lock/unlock, logout, reboot and shutdown.
Test suspend/resume on the hardware for which support is claimed. Keep VM-only
results labelled as VM results; actual Wi-Fi/GPU/battery support needs hardware
evidence. A hardware profile matrix records tested CPU/GPU class, graphics driver,
Wi-Fi/Bluetooth, display scaling and power behavior without publishing serials.

## English, Persian and accessibility

Walk through the full installer using only Tab, Shift+Tab, arrows, Space, Enter
and Escape in each language. Destructive confirmations default to keeping the
current state. Check meaningful spoken names with a screen reader, visible
focus, reading order, and error recovery without losing entered answers.

Check normal and enlarged application fonts (including approximately 200%) and
the small supported screen size. The disk, user and summary bodies scroll;
navigation and destructive explanations must stay reachable. Review contrast
for normal, disabled, focus and error states. No animation is required to
understand progress.

In Persian, type `می‌روم` with ZWNJ and a mixed phrase such as
`پارتیشن /dev/nvme0n1p2 برای /boot`. Check correct glyph shaping, selection,
copy/paste, path direction, password/account fields and switching keyboard
layouts in the installed desktop. Full names retain the original Unicode text;
technical identifiers follow their documented ASCII requirements.

## Performance measurements

Use the same CPU/RAM, storage, GPU, display resolution and package snapshot when
comparing. Record whether indexing, first-login setup, updates or warm caches
are involved. Measure at least three runs and compare medians:

1. Cold boot to a usable desktop (open the file manager to confirm readiness).
2. Idle CPU, available RAM, swap and pressure after 60 seconds of settling.
3. Application startup and input responsiveness during a repeatable workload.
4. Suspend/resume and battery behavior on the declared real-hardware profile.

```bash
orinos-diagnostics --profile qemu-4g-2cpu --sample-seconds 5 --output baseline.json
orinos-diagnostics --profile qemu-4g-2cpu --sample-seconds 5 \
  --compare baseline.json --output candidate.json
```

These files are local, private and never uploaded automatically. The tool reports
numeric changes, not a quality score. systemd's boot counters are not equivalent
to desktop readiness. Read [PRIVACY.md](PRIVACY.md) before sharing a report.

Project policy: a reproducible increase above 20% in median boot/application
time, or a clear idle CPU/memory/input-responsiveness regression, needs an issue
and a recorded explanation/fix before acceptance. This is an investigation
threshold against a baseline, not a universal minimum hardware specification.
No current performance number is validated merely by documenting the procedure.

## Daily-use acceptance and maintenance

In addition to candidate checks, exercise [UPDATES.md](UPDATES.md): a complete
upgrade and reboot, trusted signatures, tampered/unsigned inputs, key expiration,
revocation and explicit rotation/recovery. Verify a personal-data backup can
restore selected files into a separate location using [RECOVERY.md](RECOVERY.md).
Automatic snapshot rollback is not part of the current support claim.

Keep the maintenance workload small: review upstream Arch notices, package and
archinstall changes; run contracts after library updates; monitor key expiry;
retain older published archives; record known issues and support status. Do not
claim a fixed support lifetime or security-response SLA without staffing it.

Research references: [Fedora release criteria](https://fedoraproject.org/wiki/Fedora_Release_Criteria),
[Arch maintenance](https://wiki.archlinux.org/title/System_maintenance),
[pacman signature policy](https://man.archlinux.org/man/pacman.conf.5.en),
[KDE accessibility](https://develop.kde.org/hig/accessibility/),
[Snapper](https://doc.opensuse.org/documentation/tumbleweed/snapper/),
[reproducible builds](https://reproducible-builds.org/docs/definition/).
