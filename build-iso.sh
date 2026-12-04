#!/usr/bin/env bash
# Build an OrinOs live ISO from profiles/common + the selected mode profile.
#
# Usage:
#   ./build-iso.sh terminal   terminal-only live ISO (current behavior)
#   ./build-iso.sh desktop    Plasma live session with "Install OrinOs"
#   ORINOS_BUILD_REPO=/absolute/local/repo ./build-iso.sh desktop
#       use only a prebuilt orinos-build.db and local package archives
#
# mkarchiso needs a single profile directory, so this script assembles
# work/<mode>-profile by layering the mode-specific files on top of
# profiles/common and then runs mkarchiso on it.

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")" && pwd)"
MODE="${1:-}"
if [[ $EUID -eq 0 ]]; then
    echo "Run this script as a normal user; sudo is used for mkarchiso." >&2
    exit 1
fi
BUILD_DIR="${REPO_ROOT}/work"
OUT_DIR="${REPO_ROOT}/out"

usage() {
    echo "Usage: $0 <terminal|desktop>" >&2
    exit 1
}

[[ -n "${MODE}" ]] || usage
[[ "${MODE}" == desktop || "${MODE}" == terminal ]] || {
    echo "Unknown mode '${MODE}'. Available: terminal, desktop" >&2
    exit 1
}

# The [orinos] repository must be built first: both modes install
# orinos-branding (desktop additionally orinos-installer) from it, and
# mkarchiso consumes it through profiles/common/pacman.conf.
if [[ ! -f "${REPO_ROOT}/packages/os/x86_64/orinos.db.tar.gz" ]]; then
    echo "==> [orinos] repo not found; building it first"
    "${REPO_ROOT}/packages/build-repo.sh"
fi

# Rebuild the repo unconditionally when package sources are newer than
# the built database, so the ISO never embeds a stale repository.
NEWEST_SRC=$(find "${REPO_ROOT}/installer" "${REPO_ROOT}"/packages/orinos-* \
    -type f ! -path '*/src/*' ! -path '*/pkg/*' \
    ! -path '*/__pycache__/*' ! -name '*.pkg.tar.*' \
    -newer "${REPO_ROOT}/packages/os/x86_64/orinos.db.tar.gz" 2>/dev/null \
    -print -quit)
if [[ -n "${NEWEST_SRC}" ]]; then
    echo "==> Package source changed (${NEWEST_SRC}); rebuilding repo"
    (cd "${REPO_ROOT}/packages" && ./build-repo.sh)
fi

PROFILE="${BUILD_DIR}/${MODE}-profile"
# mkarchiso leaves root-owned read-only directories behind (airootfs image
# layout); a plain rm -rf would fail on a rebuild. Wipe the whole work dir
# with sudo (previous build's root-owned leftovers) when the user can't.
if [[ -d "${BUILD_DIR}" ]]; then
    chmod -R u+w "${BUILD_DIR}" 2>/dev/null || true
    rm -rf "${BUILD_DIR}" 2>/dev/null || {
        echo "==> Cleaning previous build leftovers (needs sudo)"
        sudo rm -rf "${BUILD_DIR}"
    }
fi
rm -rf "${PROFILE}"
mkdir -p "${PROFILE}"
cp -a "${REPO_ROOT}/profiles/common/." "${PROFILE}/"
cp -a "${REPO_ROOT}/profiles/${MODE}/." "${PROFILE}/"

# Embed the built [orinos] repository into the assembled airootfs. It is
# materialized at /orinos-repo at boot by refresh-orinos-repo.service, so
# the live environment (and the installed system) can consume it offline.
EMBED_DIR="${PROFILE}/airootfs/opt/orinos-repo"
mkdir -p "${EMBED_DIR}/x86_64"
cp "${REPO_ROOT}/packages/os/x86_64/"*.pkg.tar.zst "${EMBED_DIR}/x86_64/"
cp "${REPO_ROOT}/packages/os/x86_64/orinos.db.tar.gz" "${EMBED_DIR}/x86_64/"
ln -s orinos.db.tar.gz "${EMBED_DIR}/x86_64/orinos.db"

# The independently built Arch dependency closure is optional until all local
# archives are present. When available, ship it for the installer's offline
# preflight and package resolver; never fetch or refresh it during ISO builds.
OFFLINE_REPO="${REPO_ROOT}/packages/offline/x86_64"
if [[ -f "${OFFLINE_REPO}/manifest.json" && -f "${OFFLINE_REPO}/orinos-offline.db" ]]; then
    mkdir -p "${PROFILE}/airootfs/opt/orinos-offline/x86_64"
    cp -a "${OFFLINE_REPO}/." \
        "${PROFILE}/airootfs/opt/orinos-offline/x86_64/"
else
    echo "==> No complete local offline package repository; ISO will require online packages"
fi

# The [orinos] Server line in the profile pacman.conf points at
# /orinos-repo — a path that exists inside the live system but NOT on the
# build host. Build-time pacstrap runs on the host, so rewrite the URL to
# the host repository copy for the build only (the shipped airootfs keeps
# the runtime path, because only the profile-root pacman.conf is read by
# mkarchiso; the live /etc/pacman.conf comes from the pacman package).
sed -i \
    "s|^Server = file:///orinos-repo/x86_64$|Server = file://${REPO_ROOT}/packages/os/x86_64|" \
    "${PROFILE}/pacman.conf"

# Optional local-only build input. Keep remote repositories out of pacstrap's
# configuration so a missing archive fails instead of starting a download.
# This changes only build-time resolution; the live pacman.conf stays normal.
if [[ -n "${ORINOS_BUILD_REPO:-}" ]]; then
    LOCAL_BUILD_REPO="$(realpath -e "${ORINOS_BUILD_REPO}")"
    [[ -f "${LOCAL_BUILD_REPO}/orinos-build.db" ]] || {
        echo "Missing local build database: ${LOCAL_BUILD_REPO}/orinos-build.db" >&2
        exit 1
    }
    cat > "${PROFILE}/pacman.conf" <<EOF
[options]
Architecture = auto
SigLevel = Required DatabaseOptional
LocalFileSigLevel = Optional
CacheDir = /var/cache/pacman/pkg/
[orinos]
SigLevel = Optional TrustAll
Server = file://${REPO_ROOT}/packages/os/x86_64
[orinos-build]
SigLevel = Optional
Server = file://${LOCAL_BUILD_REPO}
EOF
fi

# packages.x86_64 is layered per mode: the mode file may REPLACE the
# common file on a naive cp, so merge the two lists explicitly
# (common first, then mode extras; duplicates removed, order kept).
sort -u -o "${PROFILE}/packages.x86_64" \
    <(cat "${REPO_ROOT}/profiles/common/packages.x86_64") \
    <(cat "${REPO_ROOT}/profiles/${MODE}/packages.x86_64")

echo "==> Assembled ${MODE} profile at ${PROFILE}"
cd "${PROFILE}"

mkdir -p "${OUT_DIR}"
sudo mkarchiso -v -w "${BUILD_DIR}/mkarchiso-${MODE}" \
    -o "${OUT_DIR}" "${PROFILE}"

echo "==> Done. ISO in ${OUT_DIR}"
