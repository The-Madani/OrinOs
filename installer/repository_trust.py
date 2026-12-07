"""Pinned public-key trust for OrinOs repositories; never trust a downloaded key."""
from dataclasses import dataclass
import os
from pathlib import Path
import re
import subprocess
import tempfile
import urllib.request
from urllib.parse import urlsplit

TRUST_DIRECTORY = Path('/etc/orinos')
KEY_NAME = 'repository-key.asc'
FINGERPRINT_NAME = 'repository-key.fingerprint'
SIGNED_POLICY = 'Required TrustedOnly'
FINGERPRINT_RE = re.compile(r'(?:[0-9A-F]{40}|[0-9A-F]{64})')


@dataclass(frozen=True)
class RepositoryTrust:
    fingerprint: str
    public_key: bytes


def fingerprint(value):
    value = value.strip().upper()
    if not FINGERPRINT_RE.fullmatch(value):
        raise ValueError('Use the complete signing-key fingerprint (40 or 64 hexadecimal characters)')
    return value


def _gpg(directory, *args, input=None):
    return subprocess.run(
        ['gpg', '--homedir', str(directory), '--batch', '--no-tty',
         '--no-autostart', '--no-auto-key-retrieve', *args], input=input, capture_output=True,
        check=True, timeout=60)


def validate_public_key(public_key, expected):
    """Inspect in an isolated keyring, including the primary key of signing subkeys."""
    expected = fingerprint(expected)
    if not public_key or len(public_key) > 1024 * 1024:
        raise ValueError('The repository public key is missing or too large')
    with tempfile.TemporaryDirectory(prefix='orinos-key-') as directory:
        result = _gpg(directory, '--with-colons', '--import-options', 'show-only',
                      '--dry-run', '--import', input=public_key)
    primary = []
    want_fingerprint = False
    for row in result.stdout.decode('utf-8', errors='replace').splitlines():
        fields = row.split(':')
        if fields[0] in ('sec', 'ssb'):
            raise ValueError('A repository trust bundle must contain only public keys')
        if fields[0] == 'pub':
            if fields[1] in ('r', 'e', 'd'):
                raise ValueError('The repository key is revoked, expired or disabled')
            want_fingerprint = True
        elif fields[0] == 'fpr' and want_fingerprint:
            primary.append(fields[9].upper())
            want_fingerprint = False
    if primary != [expected]:
        raise ValueError('The public key does not match the single pinned primary fingerprint')
    return RepositoryTrust(expected, public_key)


def load_trust(directory=TRUST_DIRECTORY):
    directory = Path(directory)
    key = directory / KEY_NAME
    pin = directory / FINGERPRINT_NAME
    for path in (key, pin):
        if path.is_symlink() or not path.is_file():
            raise ValueError(f'Missing regular repository trust file: {path}')
    if pin.stat().st_size > 256 or key.stat().st_size > 1024 * 1024:
        raise ValueError('Repository trust files exceed their size limits')
    return validate_public_key(key.read_bytes(), pin.read_text())


def verify_detached(path, signature, trust):
    """Verify authenticity and reject expired/revoked signatures without network I/O."""
    with tempfile.TemporaryDirectory(prefix='orinos-verify-') as directory:
        _gpg(directory, '--import', input=trust.public_key)
        result = _gpg(directory, '--status-fd=1', '--verify', str(signature), str(path))
    statuses = result.stdout.decode('utf-8', errors='replace').splitlines()
    rejected = {'EXPKEYSIG', 'EXPSIG', 'REVKEYSIG', 'KEYEXPIRED', 'SIGEXPIRED'}
    if any(len(row) > 1 and row[1] in rejected for row in (line.split() for line in statuses)):
        raise ValueError('The repository signature or signing key is expired or revoked')
    valid = [line.split() for line in statuses if line.startswith('[GNUPG:] VALIDSIG ')]
    if not any(row[2] == trust.fingerprint or row[-1] == trust.fingerprint for row in valid):
        raise ValueError('Signature was not made by the pinned repository key')


def validate_https_url(url):
    if not isinstance(url, str) or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in url):
        raise ValueError('A repository needs a credential-free HTTPS directory URL')
    try:
        parsed = urlsplit(url)
        valid = (parsed.scheme == 'https' and parsed.hostname and
                 parsed.username is None and parsed.password is None and
                 not parsed.query and not parsed.fragment)
        _ = parsed.port
    except ValueError:
        valid = False
    if not valid:
        raise ValueError('A repository needs a credential-free HTTPS directory URL')
    return url.rstrip('/').replace('$arch', 'x86_64').replace('$repo', 'orinos')


class HTTPSRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        if urlsplit(new_url).scheme != 'https':
            raise ValueError('Repository redirected to an insecure URL')
        return super().redirect_request(request, response, code, message, headers, new_url)


def https_open(request):
    return urllib.request.build_opener(HTTPSRedirectHandler()).open(request, timeout=15)


def verify_remote_database(url, trust):
    """Bound downloads; verify before partitioning or enabling a remote repository."""
    base = validate_https_url(url)
    with tempfile.TemporaryDirectory(prefix='orinos-repository-') as directory:
        paths = []
        for name, limit in (('orinos.db', 32 * 1024 * 1024), ('orinos.db.sig', 256 * 1024)):
            request = urllib.request.Request(f'{base}/{name}')
            with https_open(request) as response:
                if urlsplit(response.geturl()).scheme != 'https':
                    raise ValueError('Repository redirected to an insecure URL')
                data = response.read(limit + 1)
            if not data or len(data) > limit:
                raise ValueError(f'Repository file is empty or exceeds its limit: {name}')
            path = Path(directory) / name
            path.write_bytes(data)
            paths.append(path)
        verify_detached(*paths, trust)


def install_pacman_trust(trust, target=Path('/')):
    """Install only a previously pinned key into the live or mounted target keyring."""
    target = Path(target)
    directory = target / TRUST_DIRECTORY.relative_to('/')
    directory.mkdir(parents=True, exist_ok=True)
    for name, content in ((KEY_NAME, trust.public_key),
                          (FINGERPRINT_NAME, (trust.fingerprint + '\n').encode())):
        fd, temporary = tempfile.mkstemp(prefix='.trust-', dir=directory)
        try:
            with os.fdopen(fd, 'wb') as stream:
                stream.write(content)
            os.chmod(temporary, 0o644)
            os.replace(temporary, directory / name)
        finally:
            Path(temporary).unlink(missing_ok=True)
    prefix = [] if target == Path('/') else ['arch-chroot', '-S', str(target)]
    for args in (['--init'], ['--populate', 'archlinux'],
                 ['--add', str(TRUST_DIRECTORY / KEY_NAME)], ['--lsign-key', trust.fingerprint]):
        subprocess.run([*prefix, 'pacman-key', *args], check=True, timeout=120)
