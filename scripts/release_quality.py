"""Release evidence is an operator record tied to the exact ISO, never inferred."""
import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]


def file_digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def criteria(variant, audience):
    data = json.loads((ROOT / 'docs/release-criteria.json').read_text())
    return [row for row in data['checks'] if variant in row['variants'] and
            (audience == 'daily' or not row.get('daily_only'))]


def template(iso, commit, variant, audience):
    if not re.fullmatch(r'(?:[0-9a-f]{40}|[0-9a-f]{64})', commit):
        raise ValueError('Record the full actual build commit')
    return {'format': 1, 'variant': variant, 'audience': audience,
            'iso_sha256': file_digest(iso), 'source_commit': commit,
            'checks': [{'id': row['id'], 'result': 'pending', 'profile': '',
                        'tested_at': '', 'evidence': ''} for row in criteria(variant, audience)]}


def validate_report(report, *, variant, iso_sha256, source_commit, audience=None):
    if (variant not in ('desktop', 'terminal') or
            not isinstance(iso_sha256, str) or not re.fullmatch(r'[0-9a-f]{64}', iso_sha256) or
            not isinstance(source_commit, str) or
            not re.fullmatch(r'(?:[0-9a-f]{40}|[0-9a-f]{64})', source_commit) or
            not isinstance(report, dict) or type(report.get('format')) is not int or report['format'] != 1 or
            report.get('variant') != variant or report.get('iso_sha256') != iso_sha256 or
            report.get('source_commit') != source_commit):
        raise ValueError('Validation report does not identify this exact ISO, variant and source commit')
    level = report.get('audience')
    if level not in ('candidate', 'daily') or (audience == 'daily' and level != 'daily'):
        raise ValueError('A daily-use release requires a daily validation report')
    checks = report.get('checks')
    if not isinstance(checks, list) or any(not isinstance(row, dict) for row in checks):
        raise ValueError('Validation checks must be a list of records')
    ids = [row.get('id') for row in checks]
    if any(not isinstance(value, str) for value in ids) or len(set(ids)) != len(ids):
        raise ValueError('Validation checks have invalid or duplicate IDs')
    required = criteria(variant, level)
    if set(ids) != {row['id'] for row in required}:
        raise ValueError('Validation checks do not match the current release criteria')
    by_id = {row['id']: row for row in checks}
    for requirement in required:
        row = by_id[requirement['id']]
        allowed = {'pass'}
        if level == 'candidate' and requirement.get('allow_na_candidate'):
            allowed.add('not-applicable')
        if row.get('result') not in allowed:
            raise ValueError(f'Release check is incomplete or failed: {row["id"]}')
        if not all(isinstance(row.get(key), str) and row[key].strip()
                   for key in ('profile', 'tested_at', 'evidence')):
            raise ValueError(f'Release check needs profile, timestamp and evidence: {row["id"]}')
        try:
            tested_at = datetime.fromisoformat(row['tested_at'].replace('Z', '+00:00'))
        except ValueError as exc:
            raise ValueError(f'Invalid validation timestamp: {row["id"]}') from exc
        if tested_at.tzinfo is None:
            raise ValueError('Validation timestamps must include their timezone')
    return level


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    init = sub.add_parser('init', help='Create a pending checklist; no checks are run')
    init.add_argument('--iso', type=Path, required=True)
    init.add_argument('--source-commit', required=True)
    init.add_argument('--variant', choices=('desktop', 'terminal'), required=True)
    init.add_argument('--audience', choices=('candidate', 'daily'), default='candidate')
    init.add_argument('--output', type=Path, required=True)
    check = sub.add_parser('check', help='Validate evidence for the exact ISO')
    check.add_argument('report', type=Path)
    check.add_argument('--iso', type=Path, required=True)
    check.add_argument('--audience', choices=('candidate', 'daily'))
    args = parser.parse_args()
    try:
        if args.action == 'init':
            report = template(args.iso, args.source_commit, args.variant, args.audience)
            fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, 'w') as stream:
                json.dump(report, stream, indent=2)
                stream.write('\n')
            print(f'Pending checklist created at {args.output}; no result is marked passed.')
        else:
            report = json.loads(args.report.read_text())
            if not isinstance(report, dict):
                raise ValueError('Validation report must be an object')
            level = validate_report(report, variant=report.get('variant'),
                                    iso_sha256=file_digest(args.iso),
                                    source_commit=report.get('source_commit'), audience=args.audience)
            print(f'Complete {level} evidence for {args.iso.name}; results are operator assertions.')
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
