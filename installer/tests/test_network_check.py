"""Checks for the installer's connectivity probe.

Run with:  python3 installer/tests/test_network_check.py

The bug this guards against: the probe used a single Arch mirror. When that
mirror was unreachable (timeout, DNS, IPv6-only route) the installer showed
"No internet connection detected" and disabled Next, even though the machine
was online and other mirrors worked. The probe must treat one bad endpoint as
a failed candidate, not as proof that the machine is offline.

PySide6 and archinstall are not needed here: the functions and their URL
lists are extracted with ast. Every request is mocked; no network is used.
"""
import ast
import ssl
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

GUI = Path(__file__).resolve().parent.parent / 'gui' / 'orinos_installer.py'
BACKEND = Path(__file__).resolve().parent.parent / 'install.py'
failures = []


def assigned_list(path, name):
    """Read a top-level list assignment from a source file."""
    tree = ast.parse(path.read_text())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == name
                for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError(f'{name} not found in {path}')


def check(label, condition, detail=''):
    print(f'{"PASS" if condition else "FAIL"}  {label}'
          + (f'   {detail}' if detail and not condition else ''))
    if not condition:
        failures.append(label)


def load_probe(path, urls_name, function_name):
    """Load one probe without importing Qt or the installation backend."""
    tree = ast.parse(path.read_text())
    wanted = []
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == urls_name
                for t in node.targets):
            wanted.append(node)
        elif isinstance(node, ast.FunctionDef) and node.name == function_name:
            wanted.append(node)
    if len(wanted) != 2:
        raise AssertionError(f'could not find {urls_name} and {function_name}')
    module = ast.Module(body=wanted, type_ignores=[])
    namespace = {'urllib': urllib}
    exec(compile(module, str(path), 'exec'), namespace)
    return namespace


class FakeResponse:
    def __init__(self, status):
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def probe_with(probe, outcomes):
    """Return the probe result and recorded requests for synthetic outcomes."""
    calls = []

    def fake_urlopen(request, timeout=None):
        calls.append((request.full_url, request.get_method(), timeout))
        outcome = outcomes[len(calls) - 1]
        if isinstance(outcome, Exception):
            raise outcome
        return FakeResponse(outcome)

    with patch.object(urllib.request, 'urlopen', side_effect=fake_urlopen):
        result = probe()
    return result, calls

# --- the URL list itself -----------------------------------------------------
urls = assigned_list(GUI, 'NETWORK_CHECK_URLS')
check('more than one endpoint is probed', len(urls) > 1, repr(urls))
check('every endpoint is https', all(u.startswith('https://') for u in urls),
      repr(urls))
check('an Arch repository mirror is still probed first',
      'geo.mirror.pkgbuild.com' in urls[0], urls[0])

# The backend has the same problem and must not drift from the frontend.
backend_urls = assigned_list(BACKEND, 'ARCH_REPO_CHECK_URLS')
check('backend probes the same endpoints as the frontend',
      backend_urls == urls, f'{backend_urls!r} != {urls!r}')

for label, path, urls_name, function_name in (
        ('frontend', GUI, 'NETWORK_CHECK_URLS', 'network_online'),
        ('backend', BACKEND, 'ARCH_REPO_CHECK_URLS',
         'arch_repositories_reachable')):
    namespace = load_probe(path, urls_name, function_name)
    probe = namespace[function_name]
    endpoints = namespace[urls_name]

    result, calls = probe_with(probe, [200])
    check(f'{label}: a working first mirror stops retries',
          result is True and len(calls) == 1)

    for error in (OSError('timeout'), urllib.error.URLError('DNS failure'),
                  urllib.error.HTTPError(endpoints[0], 503, 'unavailable',
                                         None, None),
                  ssl.SSLCertVerificationError('untrusted certificate'),
                  ValueError('bad URL')):
        result, calls = probe_with(probe, [error, 200])
        check(f'{label}: {type(error).__name__} falls back to the next mirror',
              result is True and [c[0] for c in calls] == endpoints[:2])

    result, calls = probe_with(probe, [OSError('timeout')] * len(endpoints))
    check(f'{label}: offline only when every endpoint fails', result is False)
    check(f'{label}: every endpoint was tried before giving up',
          [c[0] for c in calls] == endpoints)
    check(f'{label}: connectivity requests use HEAD with a bounded timeout',
          all(method == 'HEAD' and 0 < timeout <= 3
              for _, method, timeout in calls))

    result, _ = probe_with(probe, [503, 200])
    check(f'{label}: a non-200 answer falls back to the next mirror',
          result is True)
    result, _ = probe_with(probe, [503] * len(endpoints))
    check(f'{label}: non-200 answers are not treated as online', result is False)

print()
if failures:
    print(f'{len(failures)} FAILED: {failures}')
    raise SystemExit(1)
print('ALL NETWORK CHECK TESTS PASS')
