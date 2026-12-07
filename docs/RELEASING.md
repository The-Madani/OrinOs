# Preparing a release

Do implementation and packaging first. Run final installation and boot checks
on the completed ISO last. This document does not mark those checks as passed.

## Source and package snapshot

1. Review and commit the intended sources; record the full commit ID. Use an
   `-rc1` version for the first candidate, for example `2026.12-rc1`.
2. On an Arch build host, rebuild OrinOs packages, then the offline installation
   repository, then the live ISO build repository **in that order**:

   ```bash
   ./packages/build-repo.sh
   python3 packages/build-offline-repo.py
   python3 packages/build-iso-build-repo.py --mode desktop
   ORINOS_BUILD_REPO="$PWD/out/iso-build-repo/x86_64" ./build-iso.sh desktop
   ```

   Updating only `packages/os` leaves the offline manifest and archives stale.
   These repository builders use local archives and never download missing
   packages. They report missing archives and preserve the prior publication.
   Readers and publishers share locks so an ISO cannot mix snapshots during a
   concurrent rebuild. Python repository builders reject symlinked, mounted or
   overlapping output paths and keep a 64 MiB staging reserve. If publication
   and rollback both fail, the previous snapshot stays in the reported
   `.x86_64-previous-*` directory outside the temporary build tree.
   Package-build rollback failures similarly retain the printed
   `packages/.orinos-build.*/previous` directory.
   Do not build an ISO and run a VM at the same time on a constrained host.

3. Keep the ISO package list from `work/mkarchiso-desktop/iso/orinos/` with the
   release record. Record `archiso`, `archinstall` and kernel package versions.
   The terminal variant needs its own build repository (`--mode terminal`).
   The ISO also embeds `/usr/share/orinos/build-info.json` with the source
   commit, source-tree digest, dirty status, fixed epoch and host build-tool
   versions. Save the copy from that same build's profile. This records inputs;
   byte-identical reproducibility has not been demonstrated.

## Final validation — deferred until the candidate is built

Use only a disposable virtual disk. Check live boot, an offline UEFI install,
installed-system boot and login, locale and keyboard, networking, desktop
defaults and pacman configuration. Exercise cancellation and encryption/manual
partitioning if advertised. Record the exact ISO checksum and results; do not
reuse results from an older image. See [TESTING.md](TESTING.md).
Create and complete the exact-image evidence checklist in [QUALITY.md](QUALITY.md).
The template marks every check pending; only actual observations become passes.

## Prepare download assets

GitHub Releases permits files below 2 GiB; the desktop ISO exceeds that size.
Stage numbered parts, SHA-256 checksums, reconstruction instructions and a
manifest using the actual source commit recorded before the build:

```bash
python3 scripts/prepare-release.py out/orinos-desktop-YYYY.MM.DD-x86_64.iso \
  --version 2026.12-rc1 --source-commit FULL_BUILD_COMMIT \
  --package-list work/mkarchiso-desktop/iso/orinos/pkglist.x86_64.txt \
  --build-info work/desktop-profile/airootfs/usr/share/orinos/build-info.json \
  --validation-report out/validation-desktop.json \
  --output out/releases/2026.12-rc1-desktop
```

The tool reads the ISO in chunks of at most 1 MiB and does not build, upload or
tag. Before copying, it requires free space for one ISO copy, the package list
and a 1900 MiB reserve. Preparations sharing an output parent are serialized.
An existing output directory or symlink is never overwritten. A failed copy is
cleaned up; if the final directory rename fails, completed assets are preserved
in the `.release-*` path printed by the error for manual recovery.
The source commit is an operator assertion, not inferred provenance of an ISO.
Complete the validation report before final staging; the tool verifies its ISO
hash, source commit, variant and required checks. A supplied build record must
identify a clean build of that commit. Do not manually change a pending result
in `release.json`. Candidate staging without evidence remains explicitly pending.
Non-prerelease versions require a clean build record, complete daily-use evidence
and `--signing-key FULL_PRIMARY_RELEASE_FINGERPRINT`.

The optional signing argument exports only the public key and signs/verifies
`SHA256SUMS`. Publish the full fingerprint independently so users can authenticate
it. Finalize release notes before staging; after any metadata edit, restage into
a new directory and re-sign instead of publishing stale signatures.

Publish only the intended staged directory. Include all numbered parts and all
checksum/instruction files. Create a draft prerelease, review the download and
release notes, then publish it explicitly. Publishing and repository hosting
are separate operations; no script here silently enables a remote update URL.

## CI

The GitHub Actions workflow performs static checks, regressions and real-library
contracts on pushes and pull requests. Regressions can be skipped on manual
dispatch; ISO builds and VM installation do not run automatically on the host.

## Follow-up infrastructure

Signed update staging, pinned-key provisioning and the update policy are
implemented; see [UPDATES.md](UPDATES.md). Real HTTPS hosting and real signing
keys must still be supplied. Until activated and tested, describe the candidate
as an ISO snapshot. Never advertise an active signed service or daily-use release
without its infrastructure and evidence.
