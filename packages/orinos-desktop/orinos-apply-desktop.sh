#!/usr/bin/env bash
# Apply the OrinOs Plasma desktop look (wallpaper + colour scheme).
#
# The wallpaper goes through plasma-apply-wallpaperimage, the tool plasma
# ships for exactly this purpose. An earlier version wrote
# plasma-org.kde.plasma.desktop-appletsrc by hand with a guessed plugin id
# (org.kde.plasma.wallpaper.image); the real one is org.kde.image, so Plasma
# silently ignored the file and the desktop kept the default wallpaper.
set -euo pipefail

WALLPAPER="${ORINOS_WALLPAPER:-/usr/share/backgrounds/orinos.png}"
SCHEME="${ORINOS_SCHEME:-OrinOsDark}"
DATA_DIR="${ORINOS_DATA_DIR:-/usr/share}"
STATE_DIR="${XDG_STATE_HOME:-${HOME}/.local/state}/orinos"
MARKER="${STATE_DIR}/desktop-v1"

log() { printf 'orinos-desktop: %s\n' "$*" >&2; }

if [[ -f "${MARKER}" && "${1:-}" != --reset ]]; then
    log "defaults already applied; keeping your personal settings"
    exit 0
fi
if [[ ! -f "${WALLPAPER}" ]]; then
    log "ERROR: wallpaper not found at ${WALLPAPER}"
    exit 1
fi
if [[ ! -f "${DATA_DIR}/color-schemes/${SCHEME}.colors" ]]; then
    log "ERROR: colour scheme ${DATA_DIR}/color-schemes/${SCHEME}.colors missing"
    exit 1
fi

# kdeglobals carries the colour scheme, icon theme and widget style.
plasma-apply-lookandfeel --apply org.orinos.desktop
plasma-apply-colorscheme "${SCHEME}"
kwriteconfig6 --file kdeglobals --group Icons --key Theme breeze-dark
kwriteconfig6 --file kdeglobals --group General --key TerminalApplication kitty
kwriteconfig6 --file kdeglobals --group General --key TerminalService kitty.desktop
log "colour scheme set to ${SCHEME}"

if ! command -v plasma-apply-wallpaperimage >/dev/null 2>&1; then
    log "ERROR: plasma-apply-wallpaperimage not found (plasma-workspace?)"
    exit 1
fi

# The tool talks to plasmashell over the session bus, so it can only work once
# the shell is up. systemd orders it after plasma-plasmashell.service, but a
# shell that is still starting answers nothing; retry rather than writing a
# config the shell would overwrite on exit.
#
# -f preserveAspectCrop fills the screen without distorting the image.
applied=no
for attempt in 1 2 3 4 5; do
    if plasma-apply-wallpaperimage "${WALLPAPER}" -f preserveAspectCrop; then
        applied=yes
        break
    fi
    log "attempt ${attempt} failed (plasmashell not ready?), retrying"
    sleep 3
done

if [[ "${applied}" == yes ]]; then
    log "wallpaper applied via plasma-apply-wallpaperimage"
else
    log "WARNING: the wallpaper could not be applied"
    exit 1
fi

mkdir -p "${STATE_DIR}"
touch "${MARKER}"
log "defaults applied once; run orinos-apply-desktop --reset to reapply"
