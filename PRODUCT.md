# OrinOs product scope

OrinOs is an Arch-compatible desktop for daily work and development, with a
reliable offline installer and first-class English/Persian support. The terminal
ISO is a separate live/rescue surface. KDE and Arch remain upstream; OrinOs
maintains the installer, defaults, its own small package set and release tools.

The installer is an **Operate** surface. The user must know the selected disk,
what will be erased, what will be preserved, whether packages come from the ISO,
and how to proceed when a check fails. Follow the existing identity in DESIGN.md.
Personal desktop changes survive subsequent logins and package updates.

## Quality priorities

1. Protect data: validate before writes, make destructive actions explicit,
   keep errors and recovery instructions useful, and test on disposable disks.
2. Prove the completed artifact boots, installs, reboots and reaches a usable
   session. Source checks alone are insufficient.
3. Keep Arch full upgrades intact. Remote OrinOs updates require HTTPS, a pinned
   signing key and mandatory package/database signatures. Unsigned ISO snapshots
   remain an explicitly documented candidate limitation.
4. Provide local recovery guidance and external personal-data backup steps.
   Automatic snapshot rollback is not advertised without its complete design.
5. Treat Persian direction, mixed technical text, keyboard access, text scaling,
   readable errors and screen-reader labels as release requirements.
6. Collect performance baselines on named, repeatable hardware/VM profiles.
   Publish measured results and limitations, not unmeasured speed claims.
7. Keep diagnostics explicit, local, minimal and reviewable. No OrinOs telemetry
   daemon or automatic report submission.

## Release contract

The machine-readable contract is `docs/release-criteria.json`; the procedure is
`docs/QUALITY.md`. Each report identifies the actual ISO checksum and build
commit. A candidate may disclose missing hosted updates/signing infrastructure.
Daily-use status also requires signed-update, key-recovery and backup/restore
checks. Missing evidence remains pending; no tool invents pass results.

## Maintenance boundaries

Do not introduce a new package manager, compositor or custom kernel without a
separate need and maintenance decision. Keep dependencies upstream where
possible. Reuse existing system tooling for update, recovery and inspection.
Handle signing-key custody and repository publication as explicit operator
actions; private keys never belong in the repository or ISO.
