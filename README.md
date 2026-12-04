<p align="center">
  <img src="branding/wordmark.png" alt="OrinOs" width="440">
</p>

<p align="center">
  <a href="README.fa.md">فارسی</a> · English
</p>

<p align="center">
  <img alt="license" src="https://img.shields.io/badge/license-GPL--3.0-2e7d32">
  <img alt="base" src="https://img.shields.io/badge/based%20on-Arch%20Linux-1793d1">
  <img alt="built with" src="https://img.shields.io/badge/built%20with-archiso-555">
  <img alt="status" src="https://img.shields.io/badge/status-in%20active%20development-e4bb78">
</p>

<p align="center"><strong>An independent, Arch-based Linux distribution — live ISO, a graphical installer,<br>
its own package repository, and a coherent desktop identity.</strong></p>

<p align="center">
  <img src="branding/wallpaper.png" alt="OrinOs wallpaper: a turquoise planetary emblem on a dark background" width="960">
</p>

<p align="center">
  <a href="docs/ARCHITECTURE.md">Architecture</a> ·
  <a href="docs/TESTING.md">Testing guide</a> ·
  <a href="installer/README.md">Installer</a>
</p>

---

## What is OrinOs?

OrinOs is an independent, Arch-based Linux distribution. It is **not a fork**:
everything available in the Arch repositories is consumed from Arch as-is.
OrinOs develops and maintains only what is its own — a live ISO, distribution
configuration, a graphical installer, its own package repository and branding —
while installed systems keep updating with `pacman -Syu` from the Arch
repositories plus the `[orinos]` repository.

## Highlights

- **Live ISO** built with `archiso` from `profiles/` — desktop and terminal variants.
- **Graphical installer** written in PySide6, with full English and Persian support,
  a simplified destination-disk flow and optional advanced options.
- **Offline installation path** — the installer checks the local repository and
  required package archives before changing the target disk. The complete 773-package
  repository is prepared locally; the current ISO still needs rebuilding to include it,
  followed by an offline VM check.
- **archinstall as a library** for the battle-tested install engine, driven by OrinOs'
  own frontend.
- **Own repository** (`[orinos]`) carrying `orinos-desktop`, `orinos-installer` and
  `orinos-branding`.
- **Coherent identity** — logo, wallpaper, GRUB theme, SDDM login, kitty and fish
  prompts, Plasma theme — applied once, on first login, without touching later
  user customization.
- **Install alongside another OS** — UEFI installation with manual partitioning,
  os-prober integration and `GRUB_DISABLE_OS_PROBER=false` for GRUB dual boot.

## Status

| Area | State |
| --- | --- |
| Architecture and roadmap | ✅ Done — see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |
| Live ISO (profiles, build) | ✅ Profiles build with `archiso`; the current `out/` image predates the offline repository |
| Installer backend (archinstall) | ✅ Online proof of concept verified in a VM; current release checks pending |
| Graphical frontend (PySide6, EN/FA) | ✅ Implemented; full GUI install verification pending |
| Offline installation | 🟡 Installer path implemented; 773-package repository prepared; ISO rebuild and offline VM verification pending |
| Automated tests | ✅ Local regression suite green |
| CI/CD, first public release | ⬜ Planned |

## Repository layout

```
docs/                 Architecture and project documentation
profiles/             Shared, desktop and terminal archiso profiles
branding/             Brand assets (logo, wordmark, wallpaper, GRUB background)
installer/            Installer: archinstall-as-library + [orinos] repo
packages/             OrinOs package sources (PKGBUILDs) and the offline repo tooling
```

## Build & test

Build on Arch Linux with `archiso`; the OrinOs package repository also needs
`base-devel` (`makepkg`/`repo-add`). The local test suite does not need root or network
access once its dependencies are available. Boot testing needs a VM
(`virt-manager`/`qemu` with `edk2-ovmf`).

```bash
./installer/tests/run-tests.sh
./packages/build-repo.sh
python3 packages/build-offline-repo.py --check-only
python3 packages/build-offline-repo.py
./build-iso.sh desktop       # or: ./build-iso.sh terminal
```

Run builds as a normal user; `build-iso.sh` uses `sudo` for `mkarchiso`. ISO files go
to `out/`. The offline repository builder uses package archives already available
locally and reports missing files instead of downloading them. Generated repositories
and ISO files are excluded from Git; a fresh checkout needs its own local archives.

`build-iso.sh` embeds the offline repository when it is complete. This prepares
offline installation; building the ISO itself may still need Arch mirrors for live
system packages. The existing ISO in `out/` was built before the repository was
prepared, so it does not yet support offline installation.

See [docs/TESTING.md](docs/TESTING.md) for host prerequisites, an isolated
Python environment and the VM checks still pending, and
[installer/README.md](installer/README.md) to reproduce the installer
verification.

## Roadmap

1. ✅ Architecture definition
2. ✅ Minimal ISO
3. ✅ Boot testing
4. ✅ Distribution configuration
5. ✅ Branding
6. ✅ Installer evaluation + PoC (archinstall library — passed); graphical frontend implemented
7. 🟡 Automated testing — local suite green; VM coverage pending
8. ⬜ CI/CD
9. ⬜ First public release
10. ⬜ Long-term maintenance

## License

OrinOs is free and open-source software. All code and configuration in this
repository are licensed under the [GNU GPL v3](LICENSE). The brand assets in
`branding/` (logo, wordmark, wallpapers) are **not** covered by the GPL; see
[branding/LICENSE-BRAND.md](branding/LICENSE-BRAND.md) for their usage terms.

OrinOs is not affiliated with, endorsed by, or a fork of Arch Linux. “Arch
Linux” is a trademark of Arch Linux PKG.
