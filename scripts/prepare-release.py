#!/usr/bin/env python3
"""Stage an existing ISO for GitHub Releases, without building or publishing."""
import argparse
import fcntl
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'scripts'), str(ROOT / 'installer')]
from release_quality import validate_report
from repository_trust import fingerprint, validate_public_key, verify_detached
# Keep each asset below GitHub Releases' 2 GiB per-file limit.
PART_BYTES = 1900 * 1024 * 1024


def prepare(iso, version, source_commit, destination, package_list,
            build_info=None, validation_report=None, signing_key=None):
    destination = destination.absolute()
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Serialize staging in this output parent, including the final existence
    # check and rename. Keep the lock inode in place after releasing it.
    with (destination.parent / '.orinos-release.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError('Another release preparation is using this output directory') from exc
        _prepare(iso, version, source_commit, destination, package_list,
                 build_info, validation_report, signing_key)


def _prepare(iso, version, source_commit, destination, package_list,
             build_info=None, validation_report=None, signing_key=None):
    if not re.fullmatch(r'[0-9][A-Za-z0-9._-]{0,63}', version):
        raise ValueError('Version must start with a digit and contain only letters, digits, ., _ or -')
    iso = iso.resolve(strict=True)
    if not iso.is_file() or iso.suffix.lower() != '.iso' or iso.stat().st_size == 0:
        raise ValueError('Provide a nonempty, regular .iso file')
    # This commit is supplied by the operator who built the ISO. Do not infer
    # that an arbitrary existing ISO was built from today's working tree.
    commit = subprocess.run(
        ['git', '-C', str(ROOT), 'rev-parse', '--verify', '--end-of-options',
         f'{source_commit}^{{commit}}'],
        check=True, capture_output=True, text=True).stdout.strip()
    destination = destination.absolute()
    if destination.exists() or destination.is_symlink():
        raise ValueError(f'Output already exists: {destination}')
    destination.parent.mkdir(parents=True, exist_ok=True)
    before = iso.stat()
    package_list = package_list.resolve(strict=True)
    if not package_list.is_file() or package_list.stat().st_size == 0:
        raise ValueError('Provide the nonempty package list saved from this ISO build')
    total = before.st_size
    required_space = total + package_list.stat().st_size + PART_BYTES
    if shutil.disk_usage(destination.parent).free < required_space:
        raise ValueError(f'Not enough free space to prepare release assets: '
                         f'need {required_space / 1024**3:.2f} GiB')
    count = (total + PART_BYTES - 1) // PART_BYTES
    if count > 999:
        raise ValueError('ISO exceeds the supported 999 download parts')
    # Keep the variant in the public filename.
    variant = 'desktop' if 'desktop' in iso.name else 'terminal' if 'terminal' in iso.name else None
    if variant is None:
        raise ValueError('ISO filename must identify desktop or terminal')
    provenance = None
    if build_info is not None:
        provenance = json.loads(Path(build_info).read_text())
        if (not isinstance(provenance, dict) or provenance.get('format') != 1 or
                provenance.get('source_commit') != commit or provenance.get('variant') != variant or
                provenance.get('source_dirty') is not False):
            raise ValueError('Build record must identify a clean build of this commit and variant')
    candidate = bool(re.search(r'(?:^|[-.])(?:rc|alpha|beta)\d*(?:$|[-.])', version, re.I))
    if not candidate and (validation_report is None or build_info is None or signing_key is None):
        raise ValueError('A daily-use release requires build info, complete daily validation and a signing key')
    name = f'orinos-{variant}-{version}-x86_64.iso'
    stage = Path(tempfile.mkdtemp(prefix='.release-', dir=destination.parent))
    try:
        whole = hashlib.sha256()
        assets = []
        with iso.open('rb') as source:
            for number in range(count):
                asset = name if count == 1 else f'{name}.part{number + 1:03d}'
                digest = hashlib.sha256()
                size = 0
                with (stage / asset).open('wb') as output:
                    while size < PART_BYTES:
                        block = source.read(min(1024 * 1024, PART_BYTES - size))
                        if not block:
                            break
                        output.write(block)
                        whole.update(block)
                        digest.update(block)
                        size += len(block)
                assets.append(dict(name=asset, bytes=size, sha256=digest.hexdigest()))
        after = iso.stat()
        if (sum(asset['bytes'] for asset in assets) != total or
                (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns,
                 before.st_ctime_ns) !=
                (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns,
                 after.st_ctime_ns)):
            raise ValueError('ISO changed while preparing assets; nothing published')
        validation = 'pending final installation and boot checks'
        extra_files = []
        if provenance is not None:
            (stage / 'build-info.json').write_text(json.dumps(provenance, indent=2) + '\n')
            extra_files.append('build-info.json')
        if validation_report is not None:
            evidence = json.loads(Path(validation_report).read_text())
            level = validate_report(evidence, variant=variant, iso_sha256=whole.hexdigest(),
                                    source_commit=commit, audience=None if candidate else 'daily')
            (stage / 'VALIDATION.json').write_text(json.dumps(evidence, indent=2) + '\n')
            extra_files.append('VALIDATION.json')
            validation = f'complete {level} checks; operator-recorded evidence in VALIDATION.json'
        trust = None
        if signing_key is not None:
            signing_key = fingerprint(signing_key)
            public = subprocess.run(['gpg', '--armor', '--export', signing_key], check=True,
                                    capture_output=True, timeout=60).stdout
            trust = validate_public_key(public, signing_key)
            (stage / 'release-key.asc').write_bytes(public)
            (stage / 'release-key.fingerprint').write_text(signing_key + '\n')
            extra_files.extend(('release-key.asc', 'release-key.fingerprint'))
        manifest = dict(
            format=1, version=version, variant=variant,
            source_commit=commit, source_commit_asserted_by_operator=True,
            validation=validation, build_record_supplied=provenance is not None,
            release_signing_key=signing_key,
            iso=dict(name=name, bytes=total, sha256=whole.hexdigest()), assets=assets)
        (stage / 'release.json').write_text(json.dumps(manifest, indent=2) + '\n')
        shutil.copyfile(package_list, stage / 'pkglist.x86_64.txt')
        shutil.copyfile(ROOT / 'docs/RELEASE-NOTES.md', stage / 'RELEASE-NOTES.md')
        if count > 1:
            restore = f'cat {name}.part[0-9][0-9][0-9] > {name}\n'
        else:
            restore = ''
        signature_instructions = ('Verify the independently published release-key fingerprint, '
                                  'then verify the checksum signature:\n'
                                  'gpg --verify SHA256SUMS.sig SHA256SUMS\n\n'
                                  if trust is not None else '')
        (stage / 'DOWNLOAD.txt').write_text(
            f'OrinOs {version} ({variant}, x86_64)\n\n'
            'Download all assets into one directory. ' + signature_instructions + 'On Linux run:\n\n'
            'sha256sum -c SHA256SUMS\n' + restore +
            'sha256sum -c ISO-SHA256SUMS\n\n'
            'On Windows, use WSL for these commands. Extracting individual parts '
            'with an archive manager will not reconstruct the ISO.\n'
            'Write the reconstructed .iso to your installation USB.\n')
        (stage / 'ISO-SHA256SUMS').write_text(f'{whole.hexdigest()}  {name}\n')
        checksums = [f'{asset["sha256"]}  {asset["name"]}' for asset in assets]
        for file in ('release.json', 'RELEASE-NOTES.md', 'DOWNLOAD.txt',
                     'ISO-SHA256SUMS', 'pkglist.x86_64.txt', *extra_files):
            checksums.append(f'{hashlib.sha256((stage / file).read_bytes()).hexdigest()}  {file}')
        (stage / 'SHA256SUMS').write_text('\n'.join(checksums) + '\n')
        if trust is not None:
            sums = stage / 'SHA256SUMS'
            signature = stage / 'SHA256SUMS.sig'
            subprocess.run(['gpg', '--local-user', signing_key, '--detach-sign',
                            '--output', str(signature), str(sums)], check=True)
            verify_detached(sums, signature, trust)
    except BaseException:
        shutil.rmtree(stage)
        raise
    # Publish with one rename on the same filesystem. Keep the completed assets
    # if publication fails so a multi-gigabyte copy need not be repeated.
    try:
        if destination.exists() or destination.is_symlink():
            raise FileExistsError(f'Output already exists: {destination}')
        stage.rename(destination)
    except OSError as exc:
        raise OSError(f'Cannot publish release directory: {exc}. '
                      f'Completed assets are preserved in {stage}') from exc
    print(f'Prepared {len(assets)} ISO asset(s) in {destination}')
    print('No build, tag, upload or publication was performed.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('iso', type=Path)
    parser.add_argument('--version', required=True, help='For example: 2026.12-rc1')
    parser.add_argument('--source-commit', required=True, help='Actual source commit used to build this ISO')
    parser.add_argument('--package-list', required=True, type=Path,
                        help='pkglist.x86_64.txt from the same ISO build')
    parser.add_argument('--output', required=True, type=Path, help='New output directory (must not exist)')
    parser.add_argument('--build-info', type=Path, help='Embedded build-info.json from the same ISO')
    parser.add_argument('--validation-report', type=Path, help='Completed exact-ISO release checklist')
    parser.add_argument('--signing-key', help='Existing full primary release-key fingerprint')
    args = parser.parse_args()
    try:
        prepare(args.iso, args.version, args.source_commit, args.output, args.package_list,
                args.build_info, args.validation_report, args.signing_key)
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
