"""Synthetic release records must not bypass exact-artifact acceptance gates."""
from datetime import datetime, timezone
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
import release_quality as quality


class ReleaseQuality(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.iso = Path(temporary.name) / 'orinos-desktop-fixture.iso'
        self.iso.write_bytes(b'fixture, not a real ISO')
        self.commit = 'a' * 40
        self.report = quality.template(self.iso, self.commit, 'desktop', 'candidate')

    def validate(self, **changes):
        return quality.validate_report(self.report, variant='desktop',
                                       iso_sha256=quality.file_digest(self.iso),
                                       source_commit=self.commit, **changes)

    def complete(self):
        for row in self.report['checks']:
            row.update(result='pass', profile='synthetic-fixture',
                       tested_at=datetime.now(timezone.utc).isoformat(),
                       evidence='Synthetic unit-test record, not release evidence')

    def test_template_is_pending_and_cannot_claim_a_pass(self):
        self.assertTrue(all(row['result'] == 'pending' for row in self.report['checks']))
        with self.assertRaisesRegex(ValueError, 'incomplete'):
            self.validate()

    def test_a_different_image_invalidates_previously_completed_evidence(self):
        self.complete()
        self.assertEqual(self.validate(), 'candidate')
        self.iso.write_bytes(b'changed fixture image')
        with self.assertRaisesRegex(ValueError, 'exact ISO'):
            self.validate()

    def test_missing_or_duplicate_check_ids_fail(self):
        self.complete()
        self.report['checks'].append(dict(self.report['checks'][0]))
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            self.validate()
        self.report['checks'] = self.report['checks'][1:-1]
        with self.assertRaisesRegex(ValueError, 'current release criteria'):
            self.validate()

    def test_candidate_evidence_cannot_authorize_a_daily_release(self):
        self.complete()
        with self.assertRaisesRegex(ValueError, 'daily'):
            self.validate(audience='daily')

    def test_passes_require_an_evidence_record_and_timezone(self):
        self.complete()
        self.report['checks'][0]['evidence'] = ''
        with self.assertRaisesRegex(ValueError, 'evidence'):
            self.validate()
        self.report['checks'][0]['evidence'] = 'Synthetic fixture'
        self.report['checks'][0]['tested_at'] = '2026-12-07T12:00:00'
        with self.assertRaisesRegex(ValueError, 'timezone'):
            self.validate()


if __name__ == '__main__':
    unittest.main(verbosity=2)
