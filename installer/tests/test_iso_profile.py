"""Check that the ISO profile assembly produces a usable package list.

Run with:  python3 installer/tests/test_iso_profile.py

This reproduces what build-iso.sh does when it layers the profiles, without
running mkarchiso. A package list that lost entries fails the build with a
message about a boot loader, which is a long way from the cause.
"""
import hashlib
import json
import subprocess  # noqa: E402
import sys
import tempfile  # noqa: E402
import shutil
import os
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
MODES = ['terminal', 'desktop']
failures = []


def check(label, condition, detail=''):
    print(f'{"PASS" if condition else "FAIL"}  {label}'
          + (f'   {detail}' if detail and not condition else ''))
    if not condition:
        failures.append(label)


build_iso = (REPO / 'build-iso.sh').read_text()

# The merge has to happen inside build-iso.sh; without it the mode file simply
# replaces the common one and every package only listed there is dropped.
check('build-iso.sh merges both package lists',
      'sort -u -o "${PROFILE}/packages.x86_64"' in build_iso,
      'no merge step found')
check('the merge keeps the common list',
      'profiles/common/packages.x86_64' in build_iso,
      'the common list is not part of the merge')
check('installer tests do not trigger an OrinOs package rebuild',
      '"${REPO_ROOT}/installer/tests"' not in build_iso
      and '"${REPO_ROOT}/installer/install.py"' in build_iso,
      'only packaged installer sources should stale the repository')

# Repeated builds should clean only their own generated tree, avoid a costly
# recursive chmod over gigabytes, check free space, and yield CPU/I/O priority.
check('build-iso.sh does not delete the entire work directory',
      'rm -rf "${BUILD_DIR}"' not in build_iso
      and 'MKARCHISO_WORK="${BUILD_DIR}/mkarchiso-${MODE}"' in build_iso,
      'cleanup must stay within the selected mode build tree')
check('build-iso.sh skips recursive chmod cleanup',
      'chmod -R u+w "${BUILD_DIR}"' not in build_iso,
      'recursive chmod needlessly walks the full generated tree')
check('build-iso.sh checks free space before mkarchiso',
      'MIN_BUILD_KIB=$((20 * 1024 * 1024))' in build_iso
      and build_iso.index('MIN_BUILD_KIB=') < build_iso.index('sudo --preserve-env'),
      'a low-space build should stop before compression starts')
check('mkarchiso runs at reduced CPU and I/O priority',
      'sudo --preserve-env=SOURCE_DATE_EPOCH nice -n 10 ionice -c 2 -n 7 mkarchiso' in build_iso,
      'the ISO build should yield to interactive work')

desktop_profile = (REPO / 'profiles/desktop/profiledef.sh').read_text()
check('EROFS compression uses normal LZMA and at most two workers',
      "'-zlzma,6' --workers=2" in desktop_profile
      and "'-zlzma,109'" not in desktop_profile,
      'avoid extreme compression and default all-core worker count')

# The [orinos] repository ships on the medium and is served from
# /orinos-repo at runtime. Build-time pacstrap runs on the host, where that
# path does not exist, so the profile copy has to be rewritten to the host
# path. Losing that rewrite makes pacman look for the database at a path that
# only exists on the installed machine.
check('build-iso.sh rewrites the [orinos] URL for the build host',
      's|^Server = file:///orinos-repo/x86_64$' in build_iso,
      'the profile would point at /orinos-repo, which does not exist here')
check('the rewrite targets the profile pacman.conf',
      '"${PROFILE}/pacman.conf"' in build_iso,
      'the rewrite must apply to the assembled profile')

with tempfile.TemporaryDirectory() as tmp:
    for mode in MODES:
        profile = Path(tmp) / mode
        profile.mkdir()
        merged = sorted(set(
            (REPO / 'profiles' / 'common' / 'packages.x86_64')
            .read_text().split()
        ) | set(
            (REPO / 'profiles' / mode / 'packages.x86_64')
            .read_text().split()
        ))

        # Everything mkarchiso validates against the boot mode must be there.
        for required in ('syslinux', 'linux', 'base'):
            check(f'{mode}: {required} is in the merged list',
                  required in merged, f'missing from the assembled profile')

        # Every entry must be a real package, otherwise pacstrap aborts with
        # "target not found" part-way through the build. Our own packages are
        # exempt: they come from the [orinos] repository, which the profile
        # pacman.conf points at.
        unknown = []
        for name in merged:
            if name.startswith('orinos-'):
                continue
            info = subprocess.run(['pacman', '-Si', name],
                                  capture_output=True, text=True)
            if info.returncode != 0:
                group = subprocess.run(['pacman', '-Spg', name],
                                       capture_output=True, text=True)
                if group.returncode != 0 or not group.stdout.strip():
                    unknown.append(name)
        check(f'{mode}: every listed package exists', not unknown,
              f'do not exist: {unknown}')

        # The desktop profile carries Plasma; the terminal one must not, or
        # the terminal ISO is not a terminal ISO.
        has_plasma = 'plasma' in merged
        check(f'{mode}: plasma is {"present" if mode == "desktop" else "absent"}',
              has_plasma == (mode == 'desktop'),
              'the terminal profile must not pull in the desktop')

        print(f'      ({mode}: {len(merged)} packages)')

# Every step the assembly depends on must be present. Three separate build
# failures came from a step going missing while another part of the script was
# edited, so each one is named explicitly rather than inferred.
for step, needle, why in [
        ('layers the common profile',
         'cp -a "${REPO_ROOT}/profiles/common/."', 'base system and boot mode'),
        ('layers the mode profile',
         'cp -a "${REPO_ROOT}/profiles/${MODE}/."', 'the desktop'),
        ('embeds the [orinos] repository',
         'orinos.db.tar.gz', 'orinos-branding and orinos-installer'),
        ('rewrites the repository URL',
         'Server = file://${REPO_ROOT}/packages/os/x86_64', 'build-time sync'),
        ('merges the package lists',
         'sort -u -o "${PROFILE}/packages.x86_64"', 'syslinux, linux, base'),
        ('runs mkarchiso on the assembled profile',
         'mkarchiso -v', 'the ISO itself'),
]:
    check(f'build-iso.sh {step}', needle in build_iso,
          f'missing: {why} would be dropped')

# The live session starts before Plasma has a shell to talk to. A bootstrap
# that waits for plasmashell is what puts the OrinOs wallpaper on the medium;
# without the file_permissions entry mkarchiso drops the exec bit and systemd
# fails with 203/EXEC.
live_bootstrap = (REPO / 'profiles/desktop/airootfs/usr/local/bin/'
                  'orinos-live-desktop')
check('the live desktop bootstrap exists', live_bootstrap.is_file())
check('the live desktop bootstrap is executable',
      os.access(live_bootstrap, os.X_OK))
live_unit = (REPO / 'profiles/desktop/airootfs/usr/lib/systemd/user/'
             'orinos-live-desktop.service').read_text()
check('the live desktop unit runs the waiting bootstrap',
      'ExecStart=/usr/local/bin/orinos-live-desktop' in live_unit)
profiledef = (REPO / 'profiles/desktop/profiledef.sh').read_text()
check('the live desktop bootstrap keeps its exec bit in the image',
      '["/usr/local/bin/orinos-live-desktop"]="0:0:755"' in profiledef)

with tempfile.TemporaryDirectory() as tmp:
    checkout = Path(tmp)
    shutil.copy2(REPO / 'build-iso.sh', checkout)
    shutil.copytree(REPO / 'profiles', checkout / 'profiles', symlinks=True)
    (checkout / 'installer').mkdir()
    (checkout / 'installer/gui').mkdir(parents=True)
    for source in ('install.py', 'offline_repo.py', 'gui/orinos_installer.py'):
        (checkout / 'installer' / source).write_text('synthetic packaged source')
    shutil.copy2(REPO / 'installer/offline_repo.py', checkout / 'installer/offline_repo.py')
    for name in ('repository_trust.py', 'privacy.py'):
        shutil.copy2(REPO / 'installer' / name, checkout / 'installer' / name)
    (checkout / 'docs').mkdir()
    for name in ('RECOVERY.md', 'RECOVERY.fa.md', 'PRIVACY.md', 'PRIVACY.fa.md'):
        shutil.copy2(REPO / 'docs' / name, checkout / 'docs' / name)
    (checkout / 'scripts').mkdir()
    shutil.copy2(REPO / 'scripts/capture-build-inputs.py', checkout / 'scripts')
    shutil.copy2(REPO / '.gitignore', checkout)
    subprocess.run(['git', 'init', '-q', str(checkout)], check=True)
    subprocess.run(['git', '-C', str(checkout), 'add', 'build-iso.sh'], check=True)
    subprocess.run(['git', '-C', str(checkout), '-c', 'user.name=OrinOs fixture',
                    '-c', 'user.email=fixture@example.invalid', '-c', 'commit.gpgsign=false',
                    'commit', '-qm', 'synthetic profile fixture'], check=True)
    (checkout / 'packages/orinos-installer').mkdir(parents=True)

    # Synthetic artifacts only: mkarchiso is stubbed below. Test assembly
    # without a prebuilt repository, downloading packages or invoking sudo.
    repository = checkout / 'packages/os/x86_64'
    repository.mkdir(parents=True)
    database = b'synthetic OrinOs database for assembly checks'
    package = b'synthetic OrinOs package for assembly checks'
    package_name = 'orinos-fixture-1-1-any.pkg.tar.zst'
    (repository / 'orinos.db.tar.gz').write_bytes(database)
    (repository / package_name).write_bytes(package)

    offline = checkout / 'packages/offline/x86_64'
    offline.mkdir(parents=True)
    (offline / 'orinos-offline.db').write_bytes(b'synthetic offline database')
    (offline / 'orinos.db').symlink_to('orinos-offline.db')
    offline_package = 'base-fixture-1-any.pkg.tar.zst'
    (offline / offline_package).write_bytes(b'synthetic offline archive')
    (offline / package_name).write_bytes(package)
    (offline / 'manifest.json').write_text(json.dumps({
        'format': 1, 'requested': ['base', 'orinos-fixture'],
        'database_sha256': hashlib.sha256(b'synthetic offline database').hexdigest(),
        'packages': [
            {'name': name, 'version': '1-1', 'filename': filename,
             'size': (offline / filename).stat().st_size,
             'sha256': hashlib.sha256((offline / filename).read_bytes()).hexdigest()}
            for name, filename in [('base', offline_package),
                                   ('orinos-fixture', package_name)]],
    }))

    bindir = checkout / 'bin'
    bindir.mkdir()
    (bindir / 'sudo').write_text('#!/bin/sh\n'
                               '[ "$1" != --preserve-env=SOURCE_DATE_EPOCH ] || shift\n'
                               'exec "$@"\n')
    (bindir / 'df').write_text(
        '#!/bin/sh\nprintf "Filesystem 1024-blocks Used Available Capacity Mounted on\\n"'
        '\nprintf "fixture 40000000 0 40000000 0%% /\\n"\n')
    (bindir / 'mkarchiso').write_text(
        '#!/bin/sh\nprintf "%s\\n" "$@" > "$ORINOS_TEST_MKARCHISO_ARGS"\n')
    for executable in bindir.iterdir():
        executable.chmod(0o755)
    env = dict(os.environ, PATH=f'{bindir}:{os.environ["PATH"]}')
    env['SOURCE_DATE_EPOCH'] = '1700000000'
    env.pop('ORINOS_UPDATE_REPO_URL', None)
    env.pop('ORINOS_UPDATE_TRUST_DIR', None)
    for mode in MODES:
        unrelated_work = checkout / 'work/unrelated.txt'
        unrelated_work.parent.mkdir(parents=True, exist_ok=True)
        unrelated_work.write_text('keep this user data')
        args_file = checkout / f'{mode}.mkarchiso-args'
        env['ORINOS_TEST_MKARCHISO_ARGS'] = str(args_file)
        result = subprocess.run(['bash', str(checkout / 'build-iso.sh'), mode],
                                env=env, capture_output=True, text=True)
        check(f'{mode}: actual profile assembly succeeds',
              result.returncode == 0, result.stderr)
        check(f'{mode}: unrelated work files survive build preparation',
              unrelated_work.read_text() == 'keep this user data')
        assembled = checkout / f'work/{mode}-profile'
        embedded = assembled / 'airootfs/opt/orinos-repo/x86_64'
        record = json.loads((assembled / 'airootfs/usr/share/orinos/build-info.json').read_text())
        check(f'{mode}: source provenance and fixed build epoch are embedded',
              record['variant'] == mode and record['source_date_epoch'] == 1700000000
              and len(record['source_commit']) == 40 and record['source_dirty'] is True)
        check(f'{mode}: embedded database resolves by pacman name',
              (embedded / 'orinos.db').is_file() and
              (embedded / 'orinos.db').read_bytes() == database)
        check(f'{mode}: package artifacts are embedded unchanged',
              (embedded / package_name).is_file() and
              (embedded / package_name).read_bytes() == package)
        embedded_offline = assembled / 'airootfs/opt/orinos-offline/x86_64'
        check(f'{mode}: offline repository is embedded only from local artifacts',
              (embedded_offline / 'manifest.json').is_file()
              and (embedded_offline / 'orinos-offline.db').read_bytes()
              == b'synthetic offline database'
              and (embedded_offline / offline_package).read_bytes()
              == b'synthetic offline archive')
        expected = sorted(set(
            (REPO / 'profiles/common/packages.x86_64').read_text().split() +
            (REPO / f'profiles/{mode}/packages.x86_64').read_text().split()))
        check(f'{mode}: assembled package list contains both profile layers',
              sorted((assembled / 'packages.x86_64').read_text().split()) ==
              expected)
        check(f'{mode}: assembled pacman config uses the build-host repository',
              f'Server = file://{repository}' in
              (assembled / 'pacman.conf').read_text())
        check(f'{mode}: mkarchiso receives the assembled profile and output paths',
              args_file.is_file() and args_file.read_text().splitlines() == [
                  '-v', '-w', str(checkout / f'work/mkarchiso-{mode}'),
                  '-o', str(checkout / 'out'), str(assembled)])

    local_build = checkout / 'local-build'
    local_build.mkdir()
    (local_build / 'orinos-build.db').write_bytes(b'synthetic build database')
    env['ORINOS_BUILD_REPO'] = str(local_build)
    result = subprocess.run(['bash', str(checkout / 'build-iso.sh'), 'desktop'],
                            env=env, capture_output=True, text=True)
    check('local-only build profile assembles successfully',
          result.returncode == 0, result.stderr)
    config = (checkout / 'work/desktop-profile/pacman.conf').read_text()
    check('local-only build has no network servers or mirrorlist includes',
          'https://' not in config and 'http://' not in config
          and 'Include =' not in config and '[core]' not in config
          and '[extra]' not in config)
    check('local-only build uses the supplied archives and fresh OrinOs packages',
          f'Server = file://{local_build}' in config
          and f'Server = file://{repository}' in config)
    check('local-only build trusts the unsigned local build database',
          '[orinos-build]\nSigLevel = Optional\n' in config)

    # Malformed snapshots and changed package bytes must fail before replacing
    # a staged profile or invoking even the stubbed mkarchiso.
    staged_marker = checkout / 'work/desktop-profile/keep-until-inputs-valid'
    staged_marker.write_text('previous staging')
    args_file.unlink()
    good_manifest = (offline / 'manifest.json').read_text()
    invalid = json.loads(good_manifest)
    invalid['packages'] = {}
    (offline / 'manifest.json').write_text(json.dumps(invalid))
    result = subprocess.run(['bash', str(checkout / 'build-iso.sh'), 'desktop'],
                            env=env, capture_output=True, text=True)
    check('malformed offline manifest stops before cleanup and build',
          result.returncode != 0 and staged_marker.is_file()
          and not args_file.exists() and 'Invalid offline manifest' in result.stderr)
    (offline / 'manifest.json').write_text(good_manifest)
    (repository / package_name).write_bytes(b'changed package after offline snapshot')
    result = subprocess.run(['bash', str(checkout / 'build-iso.sh'), 'desktop'],
                            env=env, capture_output=True, text=True)
    check('changed OrinOs package stops before cleanup and build',
          result.returncode != 0 and staged_marker.is_file()
          and not args_file.exists() and 'Offline OrinOs packages changed' in result.stderr)

print()
if failures:
    print(f'{len(failures)} FAILED: {failures}')
    sys.exit(1)
print('ALL ISO PROFILE CHECKS PASS')
