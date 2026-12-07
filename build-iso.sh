#!/usr/bin/env bash
# Build an OrinOs live ISO from profiles/common + the selected mode profile.
#
# Usage:
#   ./build-iso.sh terminal   terminal-only live ISO (current behavior)
#   ./build-iso.sh desktop    Plasma live session with "Install OrinOs"
#   ORINOS_BUILD_REPO=/absolute/local/repo ./build-iso.sh desktop
#       use only a prebuilt orinos-build.db and local package archives
#   python3 packages/build-iso-build-repo.py --mode desktop
#   ORINOS_BUILD_REPO="$PWD/out/iso-build-repo/x86_64" ./build-iso.sh desktop
#       resolve ISO packages from the local pacman databases and cache, offline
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

# A fixed epoch helps repeat builds from a recorded source snapshot. It is also
# passed through sudo, which otherwise drops this environment variable.
SOURCE_DATE_EPOCH="${SOURCE_DATE_EPOCH:-$(git -C "${REPO_ROOT}" show -s --format=%ct HEAD)}"
[[ "${SOURCE_DATE_EPOCH}" =~ ^[0-9]+$ ]] || {
    echo "SOURCE_DATE_EPOCH must be a non-negative integer" >&2
    exit 1
}
export SOURCE_DATE_EPOCH

# Signing keys are supplied explicitly by the release operator. Validation does
# not contact a server, including on the local-only ISO build path.
if [[ -n "${ORINOS_UPDATE_REPO_URL:-}" || -n "${ORINOS_UPDATE_TRUST_DIR:-}" ]]; then
    [[ -n "${ORINOS_UPDATE_REPO_URL:-}" && -n "${ORINOS_UPDATE_TRUST_DIR:-}" ]] || {
        echo "Set both ORINOS_UPDATE_REPO_URL and ORINOS_UPDATE_TRUST_DIR" >&2
        exit 1
    }
    python3 - "${REPO_ROOT}/installer" "${ORINOS_UPDATE_TRUST_DIR}" \
        "${ORINOS_UPDATE_REPO_URL}" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
from repository_trust import load_trust, validate_https_url
load_trust(sys.argv[2])
validate_https_url(sys.argv[3])
PY
fi

# Serialize all build modes: repository publication and staging are shared.
exec 8> "${REPO_ROOT}/.orinos-iso.lock"
flock -n 8 || { echo "Another ISO build is running" >&2; exit 1; }

# Refuse invalid local input before rebuilding packages or cleaning work.
if [[ -n "${ORINOS_BUILD_REPO:-}" ]]; then
    LOCAL_BUILD_REPO="$(realpath -e "${ORINOS_BUILD_REPO}")"
    [[ -f "${LOCAL_BUILD_REPO}/orinos-build.db" ]] || {
        echo "Missing local build database: ${LOCAL_BUILD_REPO}/orinos-build.db" >&2
        exit 1
    }
fi

# The [orinos] repository must be built first: both modes install
# orinos-branding (desktop additionally orinos-installer) from it, and
# mkarchiso consumes it through profiles/common/pacman.conf.
if [[ ! -f "${REPO_ROOT}/packages/os/x86_64/orinos.db.tar.gz" ]]; then
    echo "==> [orinos] repo not found; building it first"
    "${REPO_ROOT}/packages/build-repo.sh"
fi

# Rebuild the repo unconditionally when package sources are newer than
# the built database, so the ISO never embeds a stale repository.
# Only files installed by the OrinOs packages can make their repository
# snapshot stale. Installer tests/docs must not trigger needless package builds.
NEWEST_SRC=$(find "${REPO_ROOT}/installer/install.py" \
    "${REPO_ROOT}/installer/gui/orinos_installer.py" \
    "${REPO_ROOT}/installer/offline_repo.py" \
    "${REPO_ROOT}/installer/repository_trust.py" \
    "${REPO_ROOT}/installer/privacy.py" \
    "${REPO_ROOT}/docs/RECOVERY.md" "${REPO_ROOT}/docs/RECOVERY.fa.md" \
    "${REPO_ROOT}/docs/PRIVACY.md" "${REPO_ROOT}/docs/PRIVACY.fa.md" \
    "${REPO_ROOT}"/packages/orinos-* \
    -type f ! -path '*/src/*' ! -path '*/pkg/*' \
    ! -path '*/__pycache__/*' ! -name '*.pkg.tar.*' \
    -newer "${REPO_ROOT}/packages/os/x86_64/orinos.db.tar.gz" 2>/dev/null \
    -print -quit)
if [[ -n "${NEWEST_SRC}" ]]; then
    echo "==> Package source changed (${NEWEST_SRC}); rebuilding repo"
    (cd "${REPO_ROOT}/packages" && ./build-repo.sh)
fi

# Keep each published input stable while it is read. The Python builders use
# the corresponding exclusive output locks; package builds use .orinos-repo.lock.
exec 7> "${REPO_ROOT}/packages/.orinos-repo.lock"
flock -sn 7 || { echo "The OrinOs repository is being rebuilt" >&2; exit 1; }
mkdir -p "${REPO_ROOT}/packages/offline"
exec 6> "${REPO_ROOT}/packages/offline/.x86_64.lock"
flock -sn 6 || { echo "The offline repository is being rebuilt" >&2; exit 1; }
if [[ -n "${ORINOS_BUILD_REPO:-}" ]]; then
    LOCAL_BUILD_LOCK="$(dirname -- "${LOCAL_BUILD_REPO}")/.$(basename -- "${LOCAL_BUILD_REPO}").lock"
    exec 5> "${LOCAL_BUILD_LOCK}"
    flock -sn 5 || { echo "The local ISO repository is being rebuilt" >&2; exit 1; }
fi

# A newly rebuilt branding/desktop package must also reach offline installs.
# Reject a stale offline snapshot before deleting or copying gigabytes of work.
OFFLINE_REPO="${REPO_ROOT}/packages/offline/x86_64"
if [[ -f "${OFFLINE_REPO}/manifest.json" ]]; then
    python3 - "${OFFLINE_REPO}/manifest.json" "${REPO_ROOT}/packages/os/x86_64" \
        "${REPO_ROOT}/installer" <<'PY'
import json
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[3])
from offline_repo import digest, validate_manifest
try:
    manifest = validate_manifest(json.loads(Path(sys.argv[1]).read_text()))
except (ValueError, OSError) as exc:
    raise SystemExit(f'Invalid offline manifest: {exc}. Rebuild the offline repository.')
current = Path(sys.argv[2])
offline = Path(sys.argv[1]).parent
for name in ('orinos-offline.db', 'orinos.db'):
    if not (offline / name).is_file() or digest(offline / name) != manifest['database_sha256']:
        raise SystemExit('Offline database is missing or damaged. Rebuild the offline repository.')
for record in manifest['packages']:
    embedded = offline / record['filename']
    if not embedded.is_file() or embedded.stat().st_size != record['size']:
        raise SystemExit(f'Offline archive missing or truncated: {record["filename"]}')
    if not record['name'].startswith('orinos-'):
        continue
    archive = current / record['filename']
    if archive.parent != current or not archive.is_file():
        raise SystemExit('Offline OrinOs packages are stale. Run python3 packages/build-offline-repo.py first.')
    if digest(archive) != record['sha256'] or digest(embedded) != record['sha256']:
        raise SystemExit('Offline OrinOs packages changed. Run python3 packages/build-offline-repo.py first.')
PY
fi

PROFILE="${BUILD_DIR}/${MODE}-profile"
MKARCHISO_WORK="${BUILD_DIR}/mkarchiso-${MODE}"
if [[ -L "${BUILD_DIR}" ]]; then
    echo "Refusing to build through a symlinked work directory" >&2
    exit 1
fi
mkdir -p "${BUILD_DIR}"

# Clean only this mode's generated mkarchiso tree. Do not recursively chmod
# and delete all of work/: that needlessly walks gigabytes of files and could
# erase unrelated work placed there by the user.
if [[ -L "${MKARCHISO_WORK}" || -L "${PROFILE}" ]]; then
    echo "Refusing to clean a symlink in the build paths" >&2
    exit 1
fi
# Refuse to traverse mounted filesystems in either generated tree, including
# same-filesystem bind mounts which rm --one-file-system cannot protect.
python3 - "${MKARCHISO_WORK}" "${PROFILE}" <<'PY'
import re
import sys
from pathlib import Path
roots = [str(Path(name).resolve()) for name in sys.argv[1:]]
for line in Path('/proc/self/mountinfo').read_text().splitlines():
    mount = re.sub(r'\\([0-7]{3})', lambda m: chr(int(m[1], 8)), line.split()[4])
    if any(mount == root or mount.startswith(root + '/') for root in roots):
        raise SystemExit(f'Refusing cleanup: unmount the build filesystem first: {mount}')
PY
if [[ -e "${MKARCHISO_WORK}" ]]; then
    echo "==> Removing previous ${MODE} mkarchiso work tree (sudo required)"
    sudo rm -rf --one-file-system -- "${MKARCHISO_WORK}"
fi
rm -rf --one-file-system -- "${PROFILE}"

# Check before copying the embedded archives as well as before extraction.
# Keep the 20 GiB build reserve available after the profile has been staged.
MIN_BUILD_KIB=$((20 * 1024 * 1024))
REPOSITORY_DIRS=("${REPO_ROOT}/packages/os/x86_64")
if [[ -f "${OFFLINE_REPO}/manifest.json" ]]; then
    REPOSITORY_DIRS+=("${OFFLINE_REPO}")
fi
REPOSITORY_KIB="$(du -sk -- "${REPOSITORY_DIRS[@]}" | awk '{total += $1} END {print total}')"
AVAILABLE_KIB="$(df -Pk -- "${BUILD_DIR}" | awk 'NR == 2 { print $4 }')"
if [[ -z "${AVAILABLE_KIB}" ]] || (( AVAILABLE_KIB < MIN_BUILD_KIB + REPOSITORY_KIB )); then
    echo "Not enough free space to stage repositories and retain the 20 GiB build reserve." >&2
    exit 1
fi
mkdir -p "${PROFILE}"
cp -a "${REPO_ROOT}/profiles/common/." "${PROFILE}/"
cp -a "${REPO_ROOT}/profiles/${MODE}/." "${PROFILE}/"

if [[ -n "${ORINOS_UPDATE_REPO_URL:-}" ]]; then
    python3 - "${REPO_ROOT}/installer" "${ORINOS_UPDATE_TRUST_DIR}" \
        "${ORINOS_UPDATE_REPO_URL}" "${PROFILE}/airootfs/etc/orinos" <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from repository_trust import FINGERPRINT_NAME, KEY_NAME, load_trust, validate_https_url
trust = load_trust(sys.argv[2])
directory = Path(sys.argv[4])
directory.mkdir(parents=True, exist_ok=True)
(directory / KEY_NAME).write_bytes(trust.public_key)
(directory / FINGERPRINT_NAME).write_text(trust.fingerprint + '\n')
(directory / 'update-repo-url').write_text(validate_https_url(sys.argv[3]) + '\n')
PY
fi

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

python3 "${REPO_ROOT}/scripts/capture-build-inputs.py" --profile "${PROFILE}" --mode "${MODE}"

echo "==> Assembled ${MODE} profile at ${PROFILE}"
cd "${PROFILE}"

# A desktop image needs substantial temporary space for the staged package
# repository, extracted root filesystem, compressed image, and final ISO.
# Check only after replacing the previous working tree to give a fair reading.
AVAILABLE_KIB="$(df -Pk -- "${PROFILE}" | awk 'NR == 2 { print $4 }')"
if [[ -z "${AVAILABLE_KIB}" ]] || (( AVAILABLE_KIB < MIN_BUILD_KIB )); then
    echo "Not enough free space for an ISO build: need at least 20 GiB after cleanup." >&2
    exit 1
fi

mkdir -p "${OUT_DIR}"
sudo --preserve-env=SOURCE_DATE_EPOCH nice -n 10 ionice -c 2 -n 7 mkarchiso -v -w "${MKARCHISO_WORK}" \
    -o "${OUT_DIR}" "${PROFILE}"

echo "==> Done. ISO in ${OUT_DIR}"
