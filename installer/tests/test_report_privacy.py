"""Passwords stay out of report representations without damaging Persian text."""
import json
from pathlib import Path
import shlex
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from privacy import plan_secrets, private_plan, redact_text


class ReportPrivacy(unittest.TestCase):
    def test_nested_secrets_are_removed_from_plan_and_quoted_transcripts(self):
        password = "fixture'p@ssword"
        plan = {'user': 'fixture', 'password': password, 'root_password': 'root-fixture-secret',
                'encryption': {'password': 'encryption-fixture-secret'}}
        text = ' '.join((password, shlex.quote(password), json.dumps(password),
                         plan['root_password'], plan['encryption']['password']))
        cleaned = redact_text(text, plan_secrets(plan))
        self.assertNotIn(password, cleaned)
        self.assertNotIn(plan['root_password'], cleaned)
        self.assertNotIn(plan['encryption']['password'], cleaned)
        self.assertNotIn(password, json.dumps(private_plan(plan)))

    def test_personal_identities_are_removed_only_at_identifier_boundaries(self):
        cleaned = redact_text('/home/fixture fixture-host fixture-tools می‌روم',
                              identities=('fixture', 'fixture-host'))
        self.assertNotIn('/home/fixture ', cleaned)
        self.assertNotIn('fixture-host', cleaned)
        self.assertIn('fixture-tools', cleaned)
        self.assertIn('می‌روم', cleaned)

    def test_ansi_controls_cannot_hide_a_literal_password(self):
        cleaned = redact_text('sec\x1b[31mret-fixture', secrets=('secret-fixture',))
        self.assertNotIn('secret-fixture', cleaned)
        self.assertIn('<redacted>', cleaned)


if __name__ == '__main__':
    unittest.main(verbosity=2)
