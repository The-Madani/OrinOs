#!/usr/bin/env bash
# Compatibility entry point; accepts desktop or terminal.
set -euo pipefail
exec "$(dirname "$(readlink -f "$0")")/../build-iso.sh" "${1:-desktop}"
