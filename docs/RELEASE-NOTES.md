# OrinOs — first release candidate

This is a release candidate. Final installation and boot validation is pending;
replace this status with the results for the exact ISO before publication.

## Included

- Arch Linux base with a Plasma desktop, SDDM, NetworkManager, Fish and Kitty.
- English and Persian graphical installer with automatic erase and manual
  partitioning, optional root encryption, swapfile and bootloader choices.
- Offline installation from the embedded package repository when available.
- OrinOs desktop, terminal, login, boot-menu and wallpaper defaults.
- Reduced build priority and two compression workers for local builds.
- Live SSH is opt-in; root and password-based SSH authentication are disabled.
- Full-system updates, private local diagnostics and read-only recovery
  inspection with local English/Persian recovery and privacy guides.
- Screen-reader labels, technical-text direction, scalable layouts, safe
  confirmations and frontend report redaction.
- Embedded build records, exact-ISO checklists and signed repository/release
  preparation with operator-supplied pinned keys.

## Requirements and limits

- x86_64 computer. Installation requires UEFI; live boot also supports BIOS.
- Root partition: at least 20 GiB plus the selected swapfile size. A separate
  FAT32 EFI system partition needs at least 512 MiB; allow more space for data.
- Desktop live environment: 4 GiB RAM is the current VM configuration, not a
  validated minimum hardware requirement.
- Install alongside another OS through manual partitioning. Back up files and
  verify the selected disk and partition assignments before installing.
- The terminal ISO is a live terminal environment and does not include the
  graphical installer.
- OrinOs packages use the embedded repository snapshot. Arch packages update
  through Arch mirrors; a hosted OrinOs update repository is not configured.
- Signed HTTPS updates require real-key provisioning and hosting; tooling is
  implemented, but no service or identity is enabled by default. Checksums alone
  do not authenticate the publisher.
- Automatic snapshot rollback is not integrated; use the local recovery guide
  and a separately verified personal-data backup.

## Download

Large ISOs are split into numbered assets to fit GitHub's per-file size limit.
Follow `DOWNLOAD.txt` to verify the parts and reconstruct the ISO before writing
it to USB. The terminal and desktop variants must be downloaded separately.

## Reporting problems

Report at <https://github.com/The-Madani/OrinOs/issues> with the ISO version,
SHA-256, firmware type, hardware or VM configuration, and reproduction steps.
Include the installer log after removing personal information. Never include
passwords or an installer plan JSON, which contains account credentials.
