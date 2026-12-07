# First candidate checkpoint — 2026-12-07

Source work is ready for candidate assembly. Local validation completed:

- `python3 scripts/check-source.py`: 37 Python files, 16 shell files,
  embedded Python, package metadata and English/Persian translations passed.
- `PYTHON=.venv/bin/python ./installer/tests/run-tests.sh`: all checks passed,
  including real signatures made only with disposable fixture keys.
- `python3 installer/tests/test_archinstall_contract.py`: four checks passed.
- Offscreen native Qt captures: English and Persian, including enlarged Persian
  fonts at 1000×700; navigation remained reachable. Actual screen-reader and
  installed-desktop verification are still pending.

No fresh package repository or ISO was built, no real installation was run,
and no production signing key or hosted update service was provisioned.
Current package releases: installer 28, desktop 7, branding 3, system tools 1.

Next: follow [RELEASING.md](RELEASING.md), rebuild packages, offline repository,
desktop build repository and ISO in that order. Test graphically with 4 GiB RAM,
2 vCPU, networking disabled and a disposable disk. Record the actual clean
source commit, embedded build record, package list and exact-ISO checklist from
[QUALITY.md](QUALITY.md). Keep all host disks and personal Kitty settings intact.
Signed hosting and automatic snapshot integration must not be claimed active.
