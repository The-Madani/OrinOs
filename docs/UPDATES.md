# OrinOs updates and signing

`orinos-update` performs an interactive **full** upgrade (`pacman -Syu`). It does
not accept a package subset or add `--noconfirm`. Read Arch news before a system
upgrade, review pacman prompts and merge relevant `.pacnew` files afterwards.
Back up important personal files first. `orinos-update --check` uses
`checkupdates` and an isolated temporary sync database; it never refreshes the
installed system's database without upgrading it.

The first candidate can retain its embedded `file://` snapshot. In this mode
Arch packages update normally, but newer OrinOs packages cannot appear from that
snapshot. The tool says so explicitly. This is not a maintained hosted update
channel and must remain a stated candidate limitation.

## Prepare a signed repository

The operator supplies an existing signing key and its **complete primary
fingerprint**. Create/manage keys with GnuPG outside this source tree; protect
private keys, make an offline recovery copy and prepare a revocation certificate.
Do not put a private key, passphrase or recovery material in Git, a public CI
artifact or an ISO. Enter key passphrases through GnuPG's own local prompt.

After rebuilding the intended package sources:

```bash
python3 scripts/prepare-update-repo.py \
  --signing-key FULL_PRIMARY_FINGERPRINT \
  --output out/update-repo/x86_64
```

This signs and verifies every package, the pacman database and a package-hash
manifest before publishing the local directory. It coordinates readers/writers
and preserves the prior output on failure. It does not upload anything or change
the host's pacman trust. Publish the **complete directory** through real HTTPS
hosting, including database aliases, signatures and package archives. Retain
older archives while existing repository databases can still refer to them;
publish the new database/signature pair together after its archives are present.
The local directory transaction does not make a remote hosting deployment atomic.

## Bake trust into a new ISO

Publish the public fingerprint through an independently trusted release channel.
Pass a local bundle containing `repository-key.asc` and
`repository-key.fingerprint` plus the real HTTPS directory URL to the ISO builder:

```bash
ORINOS_UPDATE_TRUST_DIR="$PWD/out/update-repo/x86_64" \
ORINOS_UPDATE_REPO_URL="https://YOUR_HOST/orinos/x86_64" \
ORINOS_BUILD_REPO="$PWD/out/iso-build-repo/x86_64" \
  ./build-iso.sh desktop
```

The build validates/copies only the public key; no private key is needed there.
This step still respects the local-only build repository and makes no remote
trust request. Online installation authenticates the database before disk
writes. Offline installation can provision the already pinned key without a
network connection, ready for a signed full upgrade later. The target uses
`SigLevel = Required TrustedOnly`, covering both packages and the database.

## Enable updates on an existing snapshot installation

Obtain the public bundle and verify its primary fingerprint independently. On
the installed system, explicitly enroll it:

```bash
orinos-update --configure-repository https://YOUR_HOST/orinos/x86_64 \
  --trust-directory /path/to/public-bundle \
  --fingerprint FULL_PRIMARY_FINGERPRINT
orinos-update --check
orinos-update
```

Enrollment verifies the bundle against the separately supplied fingerprint and
authenticates the remote database before changing the configuration. It imports
and locally signs the selected key through pacman-key, requires signatures and
keeps a private `pacman.conf.orinos-backup-*`. It never downloads and trusts a
server-provided key on its own. A public key shipped beside a signature is not
an independent trust source.

## Rotation, expiration and compromise

Monitor expiry before it interrupts upgrades. For planned rotation, announce
the new full fingerprint through the existing trusted channel, distribute the
new public bundle while the old key is still trusted, and test enrollment and
upgrade in a disposable installation. Keep recovery instructions usable offline.
This version pins one primary key per trust bundle; rotation is explicit
re-enrollment, not silent acceptance of another signing key.

For compromise, stop publication, distribute the revocation through trusted
channels, remove the compromised key's local trust, and enroll a new key only
after independently verifying its fingerprint. If the old channel itself is
compromised, recover through a separately authenticated fresh ISO or public-key
bundle. Never recover by setting `SigLevel = Never`, `TrustAll`, or accepting an
unverified short key ID. Revoke the old key in pacman's keyring as well; replacing
the pinned bundle alone does not remove previously trusted keys.

Checksums detect changed bytes; signatures bind them to the trusted signing
key. Record and exercise valid, tampered, unsigned, unknown-key, expired-key and
revoked-key cases before claiming maintained daily-use support.
