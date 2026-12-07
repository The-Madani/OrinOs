# Changelog

## Unreleased — first release candidate

- Add `orinos-system`: interactive full upgrades, isolated update checks, pinned
  repository enrollment, private local performance reports and read-only recovery.
- Add signed repository and release staging, mandatory trusted HTTPS signatures,
  public-key provisioning and offline provisioning of a future update channel.
- Add embedded source/build records, fixed build epochs and exact-image quality
  checklists; require complete daily-use evidence for non-prerelease staging.
- Improve spoken field labels, native font scaling, Persian technical-field
  direction, scrolling, confirmation defaults and frontend report redaction.
- Add bilingual quality, update, recovery and privacy guidance; run regressions
  and real archinstall contracts in source CI by default.

- English/Persian graphical installer with offline repository validation,
  manual and automatic partitioning, root encryption and swap choices.
- Bypass archinstall's temporary keyboard-configuration machine, which stalled
  the live installer during the base-system stage.
- Abort on initramfs-generation failure and missing/empty base boot images;
  keep package failures noninteractive in the graphical installer.
- Validate offline manifest types, checksums, sizes and duplicate records;
  require pacman's database alias to match the database verified before writes.
- Verify archinstall's filesystem, microcode and bootloader packages offline.
- Replace duplicate snapshot repository sections and restore the live pacman
  configuration after both online and offline installation attempts.
- Reserve the live configuration backup before disk writes; preserve it if
  restoration fails without hiding the original installation error.
- Clean up target swap and encryption mappings after success, failure or
  cancellation; reject occupied mapper names before partitioning.
- Record dedicated swap partitions by UUID; replace stale managed fstab entries
  on reused roots, keeping unrelated mounts and a private backup.
- Reject root partitions too small for the system and requested swapfile.
- Correct offline progress text and installation-cancel confirmation actions.
- Write pacman color and candy progress options into the live and installed
  systems, rather than only the build-time pacman configuration.
- OrinOs Plasma, SDDM, GRUB, Fish and Kitty defaults; Kitty adopts the selected
  transparency, cursor, clipboard, scrollback and shortcut behavior.
- Remove proof-of-concept wording from the installed system identity.
- Keep graphical installer dependencies in the desktop profile.
- Make live SSH opt-in with root/password authentication disabled.
- Limit both image variants to two normal-LZMA compression workers and lower
  build scheduling priority; serialize ISO builds and scope cleanup by mode.
- Reject stale OrinOs packages in the offline repository before staging an ISO.
- Check build space before copying repositories, coordinate readers/publishers
  with locks, and preserve previous snapshots even if rollback fails.
- Add source CI, bug-report template, bilingual release guide and streaming
  ISO splitting/checksum preparation for GitHub Releases.
- Check release-staging disk space, serialize preparations, detect changed ISO
  inputs and preserve completed assets if the final directory rename fails.

Final ISO installation/boot checks and public publication remain pending.
