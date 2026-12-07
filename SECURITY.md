# Security and support status

OrinOs is preparing its first release candidate. No stable support lifetime or
hosted update service is promised by the current snapshot. Arch security fixes
come through complete Arch upgrades; fixes to OrinOs' own packages require an
updated snapshot or the explicitly provisioned signed repository described in
[UPDATES.md](docs/UPDATES.md).

Report a vulnerability privately through this repository's Security reporting
feature when available. If it is unavailable, open a minimal issue requesting a
private maintainer contact, without exploit details, credentials, personal
information or unreviewed logs. There is no invented reporting email or promised
response SLA. Ordinary non-sensitive bugs can use the issue templates.

The installer and update tools must reject unsafe plans and untrusted remote
packages, protect secrets in frontend reports, and preserve useful failures.
Public update keys need independently verified full fingerprints. Private keys
and revocation/recovery material stay outside the repository and ISO. Signing
does not make unreviewed source code safe, and checksums alone do not establish
publisher identity.

Maintainers should reproduce reports in disposable environments, record affected
versions, ship a reviewed fix and explain the upgrade/recovery procedure. Publish
security details after users have a usable remediation path. Do not silently
disable signature checks or weaken authentication to work around a failure.
