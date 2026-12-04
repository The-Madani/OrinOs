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
- **Offline installation path** — the installer can verify and install entirely
  from a local package repository embedded in the ISO, with no network access.
- **archinstall as a library** for the battle-tested install engine, driven by OrinOs'
  own frontend.
- **Own repository** (`[orinos]`) carrying `orinos-desktop`, `orinos-installer` and
  `orinos-branding`.
- **Coherent identity** — logo, wallpaper, GRUB theme, SDDM login, kitty and fish
  prompts, Plasma theme — applied once, on first login, without touching later
  user customization.
- **Dual-boot friendly** — os-prober integration and `GRUB_DISABLE_OS_PROBER=false`
  when installing alongside other systems.

## Status

| Area | State |
| --- | --- |
| Architecture and roadmap | ✅ Done — see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |
| Live ISO (profiles, build) | ✅ Builds with `archiso` |
| Installer backend (archinstall) | ✅ Verified end-to-end in a VM (online install) |
| Graphical frontend (PySide6, EN/FA) | ✅ Implemented; full GUI install verification pending |
| Offline installation | 🟡 Implemented; VM verification pending |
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

Building the ISO requires Arch Linux with `archiso`. The proof-of-concept
repository requires `base-devel` (`makepkg`/`repo-add`). Boot and install testing
requires a VM (`virt-manager`/`qemu` with `edk2-ovmf`).

```bash
./installer/tests/run-tests.sh   # local regression suite, no root/network needed
./build-iso.sh                   # build the live ISO (Arch only)
```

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
