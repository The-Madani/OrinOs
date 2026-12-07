#!/usr/bin/env bash
# Build the [orinos] pacman repository from the PKGBUILDs in this directory.
#
# Usage (on an Arch host with makepkg + repo-add, as root not required):
#   ./build-repo.sh
#
# Output: a flat pacman repository in packages/os/x86_64, embedded into
# the live ISOs by build-iso.sh (and still servable over HTTP for VM tests).
set -euo pipefail

cd "$(dirname "$0")"
REPO_DIR="os/x86_64"
# Serialize publishers; build on the same filesystem for directory renames.
exec 9> .orinos-repo.lock
flock -n 9 || { echo "Another repository build is running" >&2; exit 1; }
STAGING=$(mktemp -d "$PWD/.orinos-build.XXXXXXXX")
cleanup() {
    if [[ -d "$STAGING/previous" && ! -e "$REPO_DIR" ]]; then
        if ! mv -T -- "$STAGING/previous" "$REPO_DIR"; then
            echo "Rollback failed; previous repository preserved at $STAGING/previous" >&2
            return 1
        fi
    elif [[ -d "$STAGING/previous" && -d "$STAGING/repo" ]]; then
        echo "Publication failed; previous repository preserved at $STAGING/previous" >&2
        return 1
    fi
    rm -rf --one-file-system -- "$STAGING"
}
trap cleanup EXIT
mkdir -p "$STAGING/repo" os

for pkg in orinos-*/; do
    [ -d "$pkg" ] || continue
    name=$(basename "$pkg")
    echo "==> Building $name"
    # -d skips dependency resolution: the [orinos] packages declare
    # runtime deps (archinstall, pyside6) that only exist inside the
    # OrinOs live environment, not on the build host.
    mkdir -p "$STAGING/$name"
    # Build from a clean staging directory, including canonical Python sources.
    cp "$pkg"/PKGBUILD "$STAGING/$name/"
    while IFS= read -r source; do
        [[ -n "$source" ]] || continue
        cp "$pkg/$source" "$STAGING/$name/"
    done < <(cd "$pkg" && bash -c 'source PKGBUILD; printf "%s\n" "${source[@]}"' |
             grep -vE '^(install.py|orinos_installer.py|offline_repo.py|repository_trust.py|privacy.py|RECOVERY.md|RECOVERY.fa.md|PRIVACY.md|PRIVACY.fa.md)$')
    if [[ "$name" == orinos-installer ]]; then
        cp ../installer/install.py "$STAGING/$name/"
        cp ../installer/gui/orinos_installer.py "$STAGING/$name/"
        cp ../installer/offline_repo.py "$STAGING/$name/"
        cp ../installer/repository_trust.py "$STAGING/$name/"
        cp ../installer/privacy.py "$STAGING/$name/"
    elif [[ "$name" == orinos-system ]]; then
        cp ../installer/repository_trust.py "$STAGING/$name/"
        cp ../docs/RECOVERY.md ../docs/RECOVERY.fa.md "$STAGING/$name/"
        cp ../docs/PRIVACY.md ../docs/PRIVACY.fa.md "$STAGING/$name/"
    fi
    (cd "$STAGING/$name" && makepkg -f --noconfirm -d)
    cp "$STAGING/$name/"*.pkg.tar.zst "$STAGING/repo/"
done

echo "==> Creating repository database"
repo-add "$STAGING/repo/orinos.db.tar.gz" "$STAGING/repo/"*.pkg.tar.zst
# Only replace the published repository after every package and DB succeeded.
if [[ -e "$REPO_DIR" ]]; then
    mv -T -- "$REPO_DIR" "$STAGING/previous"
fi
mv -T -- "$STAGING/repo" "$REPO_DIR"
echo "==> Done. Repository at packages/os/x86_64"
