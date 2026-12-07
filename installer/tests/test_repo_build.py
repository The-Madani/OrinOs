"""Build publication failures must preserve the previously published repo."""
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    packages = root / 'packages'
    packages.mkdir()
    shutil.copy2(ROOT / 'packages/build-repo.sh', packages)
    pkg = packages / 'orinos-test'
    pkg.mkdir()
    (pkg / 'PKGBUILD').write_text('source=()\n')
    published = packages / 'os/x86_64'
    published.mkdir(parents=True)
    marker = published / 'previous'
    marker.write_text('previous repository')
    tools = root / 'bin'
    tools.mkdir()
    makepkg = tools / 'makepkg'
    makepkg.write_text('#!/bin/sh\nexit 1\n')
    makepkg.chmod(0o755)
    env = dict(os.environ, PATH=f'{tools}:{os.environ["PATH"]}')
    result = subprocess.run(['bash', 'build-repo.sh'], cwd=packages,
                            env=env, capture_output=True, text=True)
    assert result.returncode != 0, result.stdout
    assert marker.read_text() == 'previous repository'
    assert not list(packages.glob('.orinos-build.*'))
    print('PASS  failed package build preserves published repository')
    makepkg.write_text('#!/bin/sh\ntouch orinos-test.pkg.tar.zst\n')
    repoadd = tools / 'repo-add'
    repoadd.write_text('#!/bin/sh\nexit 1\n')
    repoadd.chmod(0o755)
    result = subprocess.run(['bash', 'build-repo.sh'], cwd=packages,
                            env=env, capture_output=True, text=True)
    assert result.returncode != 0
    assert marker.read_text() == 'previous repository'
    print('PASS  failed database build preserves published repository')
    repoadd.write_text('#!/bin/sh\ntouch "$1"\n')
    result = subprocess.run(['bash', 'build-repo.sh'], cwd=packages,
                            env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert (published / 'orinos.db.tar.gz').exists()
    assert not marker.exists()
    print('PASS  successful build publishes new repository')

    # Fail both the publication move and its rollback. The EXIT trap must
    # retain the staged previous repository instead of deleting its only copy.
    (published / 'rollback-marker').write_text('preserve after failed rollback')
    real_mv = shutil.which('mv')
    assert real_mv
    move = tools / 'mv'
    move.write_text('#!/bin/sh\n'
                    'if [ "$3" != "os/x86_64" ]; then exit 1; fi\n'
                    f'exec {shlex.quote(real_mv)} "$@"\n')
    move.chmod(0o755)
    result = subprocess.run(['bash', 'build-repo.sh'], cwd=packages,
                            env=env, capture_output=True, text=True)
    assert result.returncode != 0
    preserved = list(packages.glob('.orinos-build.*/previous/rollback-marker'))
    assert len(preserved) == 1
    assert preserved[0].read_text() == 'preserve after failed rollback'
    assert 'previous repository preserved at' in result.stderr
    print('PASS  failed publication and rollback preserve the previous repository')

    pkexec = tools / 'pkexec'
    pkexec.write_text('#!/bin/sh\nexit 0\n')
    pkexec.chmod(0o755)
    env['TMPDIR'] = str(root)
    launcher = ROOT / 'packages/orinos-installer/orinos-installer'
    if os.geteuid() != 0:
        for _ in range(2):
            subprocess.run(['bash', str(launcher)], env=env, check=True)
        logs = list(root.glob('orinos-installer-launch.*.log'))
        assert len(logs) == 2
        assert all(p.stat().st_mode & 0o777 == 0o600 for p in logs)
        print('PASS  launcher creates unique private log files')
