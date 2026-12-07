#!/usr/bin/env python3
"""Static source and packaging checks; no regression, package build or host changes."""
import ast
import os
from pathlib import Path
import re
from string import Formatter
import subprocess

ROOT = Path(__file__).resolve().parents[1]
CANONICAL = {
    'orinos-installer': {
        'install.py': ROOT / 'installer/install.py',
        'orinos_installer.py': ROOT / 'installer/gui/orinos_installer.py',
        'offline_repo.py': ROOT / 'installer/offline_repo.py',
        'repository_trust.py': ROOT / 'installer/repository_trust.py',
        'privacy.py': ROOT / 'installer/privacy.py',
    },
    'orinos-system': {
        'repository_trust.py': ROOT / 'installer/repository_trust.py',
        **{name: ROOT / 'docs' / name for name in
           ('RECOVERY.md', 'RECOVERY.fa.md', 'PRIVACY.md', 'PRIVACY.fa.md')},
    },
}


def main():
    python_count = 0
    shells = {ROOT / name for name in ('build-iso.sh', 'build/build-iso.sh',
                                      'packages/build-repo.sh', 'installer/tests/run-tests.sh')}
    for directory in ('installer', 'scripts', 'packages', 'profiles'):
        paths = []
        for parent, directories, files in os.walk(ROOT / directory):
            directories[:] = [name for name in directories if name not in
                              ('src', 'pkg', '__pycache__', 'offline', 'os')]
            paths.extend(Path(parent) / name for name in files)
        for path in paths:
            relative = path.relative_to(ROOT)
            if not path.is_file() or path.is_symlink():
                continue
            with path.open('rb') as stream:
                first = stream.readline(256).strip()
            if path.suffix == '.py' or first.startswith(b'#!/usr/bin/python'):
                compile(path.read_text(), str(relative), 'exec')
                python_count += 1
            if path.suffix == '.sh' or path.name == 'PKGBUILD' or first in (
                    b'#!/usr/bin/env bash', b'#!/bin/bash', b'#!/bin/sh'):
                shells.add(path)
    for path in shells:
        subprocess.run(['bash', '-n', str(path)], check=True)
    for block in re.findall(r"<<'PY'\n(.*?)\nPY", (ROOT / 'build-iso.sh').read_text(), re.S):
        compile(block, 'build-iso.sh embedded Python', 'exec')
    for package in (ROOT / 'packages').glob('orinos-*'):
        if not (package / 'PKGBUILD').is_file():
            continue
        result = subprocess.run(
            ['bash', '-c', 'source "$1"; printf "%s\\n" "${#source[@]}" "${#sha256sums[@]}" "${source[@]}"',
             'metadata', str(package / 'PKGBUILD')], check=True, capture_output=True, text=True)
        sources, checksums, *names = result.stdout.splitlines()
        if sources != checksums:
            raise ValueError(f'{package.name}: source/checksum count mismatch')
        for name in names:
            path = CANONICAL.get(package.name, {}).get(name, package / name)
            if not path.is_file():
                raise ValueError(f'Missing package source: {path}')
    gui = ast.parse((ROOT / 'installer/gui/orinos_installer.py').read_text())
    languages = next(ast.literal_eval(node.value) for node in gui.body if isinstance(node, ast.Assign)
                     and any(isinstance(target, ast.Name) and target.id == 'LANGUAGES'
                             for target in node.targets))
    if languages['en'].keys() != languages['fa'].keys():
        raise ValueError('English/Persian translation keys differ')
    def fields(text):
        return sorted(value for _, value, _, _ in Formatter().parse(text) if value is not None)
    for key, value in languages['en'].items():
        if isinstance(value, str) and fields(value) != fields(languages['fa'][key]):
            raise ValueError(f'Translation placeholders differ: {key}')
    subprocess.run(['git', '-C', str(ROOT), 'diff', '--check'], check=True)
    print(f'Static checks passed: {python_count} Python files, {len(shells)} shell files, '
          'embedded Python, package sources and EN/FA translations.')


if __name__ == '__main__':
    main()
