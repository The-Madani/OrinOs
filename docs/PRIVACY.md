# Privacy and local diagnostics

OrinOs' installer and system tools do not upload crash reports or diagnostic
data, register a device, or run a diagnostic collection timer. There is no
OrinOs telemetry service. Applications installed from upstream have their own
privacy settings; this policy does not claim to control every application.

Installation and updates contact the configured package repositories. The
installer's connectivity probe uses HTTPS HEAD requests to the endpoints listed
in `installer/install.py`; a request still exposes connection metadata to that
endpoint. Fully offline installation uses the embedded archives. Network
availability checks in the GUI can still contact their configured endpoints.

`orinos-diagnostics` runs only when requested. It prints a preview as JSON by
default. `--output NEW_FILE` creates a private file (mode 0600) without replacing
an existing file or following a final symlink. It collects only:

- Architecture, kernel version, CPU thread count and a UTC timestamp.
- Aggregate memory/swap and CPU/memory/I/O pressure counters.
- Versions of a fixed list of OrinOs and core system packages.
- State of NetworkManager and SDDM, and systemd's boot timing counters.
- An optional bounded CPU sample and a nonpersonal test-profile label.

It does not read the journal, installation plans, home files, environment dump,
network addresses, Wi-Fi names, machine IDs, disk UUIDs/serials or account names.
It never uploads a report. Hardware profiles should be labels such as
`qemu-4g-2cpu`, not your name, email or hostname. A timestamp, package version
or custom kernel name can still be identifying; review the JSON before sharing.

```bash
orinos-diagnostics --profile qemu-4g-2cpu
orinos-diagnostics --profile qemu-4g-2cpu --sample-seconds 5 --output baseline.json
```

Installer transcripts stay local in private temporary files. Passwords are
redacted before frontend display, saving and copying. The copy action also
redacts the selected user, full name and hostname. Automatic redaction is a
precaution, not a guarantee that arbitrary package output contains no personal
information. Review copied text before sending it. Backend/launcher and upstream
archinstall logs are separate local diagnostics and may contain system details;
do not attach them wholesale without inspecting them.

No tool sends email, opens an issue or posts a report for you. You choose what
to share. Remove local reports when no longer needed; temporary files are not
a long-term record or secure deletion mechanism.
