"""Local transcript redaction. Never reads environment variables or sends data."""
from html import escape
import json
import re
import shlex

ANSI = re.compile(r'\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\))')
SECRET_KEYS = frozenset({'password', 'root_password', 'passphrase', 'secret', 'token'})


def plan_secrets(plan):
    values = []
    if isinstance(plan, dict):
        for key, value in plan.items():
            if key.lower() in SECRET_KEYS and isinstance(value, str) and value:
                values.append(value)
            elif isinstance(value, (dict, list)):
                values.extend(plan_secrets(value))
    elif isinstance(plan, list):
        for value in plan:
            values.extend(plan_secrets(value))
    return tuple(values)


def private_plan(plan):
    if isinstance(plan, dict):
        return {key: '<redacted>' if key.lower() in SECRET_KEYS else private_plan(value)
                for key, value in plan.items()}
    if isinstance(plan, list):
        return [private_plan(value) for value in plan]
    return plan


def redact_text(text, secrets=(), identities=()):
    variants = set()
    for value in secrets:
        if value:
            variants.update((value, shlex.quote(value), json.dumps(value)[1:-1], escape(value)))
    for value in sorted(variants, key=len, reverse=True):
        text = text.replace(value, '<redacted>')
    text = ANSI.sub('', text)
    # Strip terminal controls without removing Persian ZWNJ or ordinary UTF-8.
    text = re.sub(r'[\x00-\x08\x0b-\x1f\x7f]', '', text)
    for value in sorted(variants, key=len, reverse=True):
        cleaned = ANSI.sub('', value)
        if cleaned:
            text = text.replace(cleaned, '<redacted>')
    for value in sorted(set(identities), key=len, reverse=True):
        if value:
            text = re.sub(r'(?<![\w-])' + re.escape(value) + r'(?![\w-])', '<private>', text)
    return text
