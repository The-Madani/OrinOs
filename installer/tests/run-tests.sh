#!/usr/bin/env bash
# Run the installer test suite. No disk, no network and no root required.
#
#   ./installer/tests/run-tests.sh
#   PYTHON=/path/to/venv/bin/python ./installer/tests/run-tests.sh
set -euo pipefail

TESTS_DIR="$(cd "$(dirname "$0")" && pwd)"
PYTHON="${PYTHON:-python3}"

if [[ $EUID -eq 0 ]]; then
    echo "Run the tests as a normal user; the build scripts reject root." >&2
    exit 1
fi
for dependency in "${PYTHON}" pacman loadkeys gpg gpgconf repo-add; do
    if ! command -v "${dependency}" >/dev/null 2>&1; then
        echo "Missing test dependency: ${dependency}. See docs/TESTING.md." >&2
        exit 1
    fi
done
if ! "${PYTHON}" -c 'from PySide6 import QtCore, QtGui, QtWidgets' >/dev/null 2>&1; then
    echo "PySide6 could not be imported by ${PYTHON}." >&2
    echo "Install pyside6 or use the test requirements in docs/TESTING.md." >&2
    exit 1
fi
if ! pacman -Si base >/dev/null 2>&1; then
    echo "Tests require initialized Arch package databases. See docs/TESTING.md." >&2
    exit 1
fi

# Imports should not create cache files in a fresh source checkout.
export PYTHONDONTWRITEBYTECODE=1

echo "== backend safety =="
"${PYTHON}" "${TESTS_DIR}/test_backend_safety.py"

echo
echo "== installation flow and disk-write boundary =="
"${PYTHON}" "${TESTS_DIR}/test_installation_flow.py"

echo
echo "== offline repository and plan validation =="
"${PYTHON}" "${TESTS_DIR}/test_offline_manifest.py"
"${PYTHON}" "${TESTS_DIR}/test_offline_install.py"

echo
echo "== arch_chroot shell usage =="
"${PYTHON}" "${TESTS_DIR}/test_chroot_calls.py"

echo
echo "== network check =="
"${PYTHON}" "${TESTS_DIR}/test_network_check.py"

echo
echo "== frontend =="
QT_QPA_PLATFORM=offscreen "${PYTHON}" "${TESTS_DIR}/test_installer_gui.py"

echo
echo "== installer visual structure and disk choices =="
QT_QPA_PLATFORM=offscreen "${PYTHON}" "${TESTS_DIR}/test_wizard_design.py"

echo
echo "== ISO profile =="
"${PYTHON}" "${TESTS_DIR}/test_iso_profile.py"

echo
echo "== local-only ISO build repository =="
"${PYTHON}" "${TESTS_DIR}/test_iso_build_repo.py"

echo
echo "== release asset integrity and staging failures =="
"${PYTHON}" "${TESTS_DIR}/test_release_assets.py"
"${PYTHON}" "${TESTS_DIR}/test_release_quality.py"

echo
echo "== pinned repository signatures and explicit system tools =="
"${PYTHON}" "${TESTS_DIR}/test_repository_trust.py"
"${PYTHON}" "${TESTS_DIR}/test_system_tools.py"
"${PYTHON}" "${TESTS_DIR}/test_report_privacy.py"

echo
echo "== branding =="
"${PYTHON}" "${TESTS_DIR}/test_branding.py"

echo
echo "== desktop identity and first-login defaults =="
"${PYTHON}" "${TESTS_DIR}/test_desktop_theme.py"

echo
echo "== repository build and launcher =="
"${PYTHON}" "${TESTS_DIR}/test_repo_publication.py"
"${PYTHON}" "${TESTS_DIR}/test_repo_build.py"
echo "All installer tests passed."
