"""Detector test set for secret and PII redaction (ADR 0029).

Token-shaped values are assembled at run time from fragments, so this file never
contains a string that secret scanners would treat as a leaked credential. The AWS
values are the documented AWS example keys.
"""

import random
import string

import pytest

from provena.core.redaction import redact_text, redact_value

rng = random.Random(29)


def chars(n: int, alphabet: str = string.ascii_letters + string.digits) -> str:
    return "".join(rng.choice(alphabet) for _ in range(n))


UPPER = string.ascii_uppercase + string.digits
AWS_ID = "AKIA" + "IOSFODNN7EXAMPLE"
AWS_SECRET = "wJalrXUtnFEMI/K7MDENG/" + "bPxRfiCYEXAMPLEKEY"
JWT = "eyJ" + chars(30) + ".eyJ" + chars(40) + "." + chars(43)
KEY_BLOCK = "-----BEGIN " + "RSA PRIVATE KEY-----\n" + chars(64) + "\n" + chars(64) + "\n-----END RSA " + "PRIVATE KEY-----"

# (text, kinds that must be redacted)
POSITIVE = [
    (f"my aws key is {AWS_ID}", {"aws_access_key_id"}),
    (f"export AWS_ACCESS_KEY_ID={AWS_ID}", {"aws_access_key_id"}),
    (f"aws_secret_access_key = {AWS_SECRET}", {"aws_secret_access_key"}),
    (f"AWS_SECRET_ACCESS_KEY=\"{AWS_SECRET}\"", {"aws_secret_access_key"}),
    ("ASIA" + chars(16, UPPER) + " is the temporary key id", {"aws_access_key_id"}),
    ("use token " + "ghp_" + chars(36) + " for the CI", {"github_token"}),
    ("gho_" + chars(36), {"github_token"}),
    ("the fine-grained PAT is " + "github_pat_" + chars(82, string.ascii_letters + string.digits + "_"), {"github_token"}),
    ("glpat-" + chars(20) + " works for gitlab", {"gitlab_token"}),
    ("OPENAI_API_KEY=" + "sk-proj-" + chars(48), {"openai_key"}),
    ("my openai key: " + "sk-" + chars(48), {"openai_key"}),
    ("ANTHROPIC_API_KEY=" + "sk-ant-api03-" + chars(80), {"anthropic_key"}),
    ("slack bot token " + "xoxb-" + chars(12, string.digits) + "-" + chars(24), {"slack_token"}),
    ("xoxp-" + chars(40), {"slack_token"}),
    ("post alerts to https://hooks.slack.com/services/" + chars(9, UPPER) + "/" + chars(11, UPPER) + "/" + chars(24), {"slack_webhook"}),
    ("stripe live key " + "sk_" + "live_" + chars(24), {"stripe_key"}),
    ("rk_" + "live_" + chars(24) + " is restricted", {"stripe_key"}),
    ("test mode key " + "sk_" + "test_" + chars(24), {"stripe_key"}),
    ("maps key AIza" + chars(35, string.ascii_letters + string.digits + "_-"), {"google_api_key"}),
    ("//registry.npmjs.org/:_authToken=" + "npm_" + chars(36), {"npm_token"}),
    ("HF_TOKEN=" + "hf_" + chars(34), {"huggingface_token"}),
    (f"session cookie {JWT}", {"jwt"}),
    (f"Authorization: Bearer {chars(40)}", {"bearer_token"}),
    (f"curl -H 'authorization: token {chars(32)}' https://api.example.invalid", {"bearer_token"}),
    (KEY_BLOCK, {"private_key"}),
    ("-----BEGIN OPENSSH " + "PRIVATE KEY-----\n" + chars(70) + "\n-----END OPENSSH " + "PRIVATE KEY-----", {"private_key"}),
    ("-----BEGIN " + "PRIVATE KEY-----\n" + chars(64) + " (truncated paste)", {"private_key"}),
    ("DATABASE_URL=postgresql://app:" + chars(18) + "@db.internal:5432/app", {"url_credentials"}),
    ("redis://default:" + chars(24) + "@cache.internal:6379", {"url_credentials"}),
    ("mongodb+srv://admin:" + chars(16) + "@cluster0.example.invalid/test", {"url_credentials"}),
    ("password = " + chars(14), {"password_assignment"}),
    ("the db password: " + chars(12) + " (do not share)", {"password_assignment"}),
    ('{"api_key": "' + chars(32) + '"}', {"password_assignment"}),
    ("SECRET=" + chars(20), {"password_assignment"}),
    ("access_token=" + chars(30) + "&scope=read", {"password_assignment"}),
    ("email me at priya.sharma@example.com", {"email"}),
    ("Contact: ops-team+alerts@company.co.uk", {"email"}),
    ("send the invoice to j.doe@mail.example.org please", {"email"}),
    ("my card is 4242 4242 4242 4242", {"credit_card"}),
    ("charged 5555-5555-5555-4444 yesterday", {"credit_card"}),
    ("amex 378282246310005 on file", {"credit_card"}),
    (f"two keys: {AWS_ID} and " + "ghp_" + chars(36), {"aws_access_key_id", "github_token"}),
    ("from ana@example.com: password: " + chars(10), {"email", "password_assignment"}),
    ("deploy with STRIPE_SECRET_KEY=" + "sk_" + "live_" + chars(30), {"stripe_key"}),
    ("I pasted " + "sk-ant-" + chars(40) + " by mistake", {"anthropic_key"}),
]

# Text that looks technical but holds no secret and must survive unchanged.
NEGATIVE = [
    "commit 3f9a1c2e7b4d5a6f8e9c0b1a2d3e4f5a6b7c8d9e fixed the bug",
    "the claim id is 8b1d5e2a-4c3f-4a9e-9d7b-2f6e1c0a3b5d",
    "run sk-learn's fit before predict",
    "the task-runner-config lives in tools/",
    "set PASSWORD_MIN_LENGTH to 12 in the policy",
    "password: required",
    "api_key = ${OPENAI_API_KEY}",
    "token=<your token here>",
    "visit https://docs.example.com/guide for setup",
    "postgresql://localhost:5432/provena has no credentials",
    "the order number is 1234 5678",
    "call 4242 extension in the office",
    "use the @types/node package and @scope/pkg",
    "AKIA is the prefix of AWS access key ids",
    "sha256 e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
]


def test_detector_set_is_the_documented_size():
    assert len(POSITIVE) + len(NEGATIVE) == 60


@pytest.mark.parametrize("text,kinds", POSITIVE, ids=[f"pos{i}" for i in range(len(POSITIVE))])
def test_secrets_and_pii_are_redacted(text, kinds):
    cleaned, counts = redact_text(text)
    assert set(counts) == kinds
    assert "[REDACTED:" in cleaned


@pytest.mark.parametrize("text", NEGATIVE, ids=[f"neg{i}" for i in range(len(NEGATIVE))])
def test_ordinary_technical_text_is_untouched(text):
    cleaned, counts = redact_text(text)
    assert cleaned == text and not counts


def test_redaction_keeps_labels_and_surrounding_words():
    cleaned, _ = redact_text("the db password: hunter2hunter2 (rotate monthly)")
    assert cleaned == "the db password: [REDACTED:password_assignment] (rotate monthly)"
    cleaned, _ = redact_text("postgresql://app:s3cretpass@db.internal/app")
    assert cleaned == "postgresql://app:[REDACTED:url_credentials]@db.internal/app"


def test_secrets_level_keeps_pii_and_off_changes_nothing():
    text = f"ana@example.com uses {AWS_ID}"
    cleaned, counts = redact_text(text, "secrets")
    assert "ana@example.com" in cleaned and set(counts) == {"aws_access_key_id"}
    assert redact_text(text, "off") == (text, {})


def test_nested_values_and_keys_are_redacted():
    value = {"creds": [{"token": "ghp_" + chars(36)}], "owner": "ana@example.com", "n": 3, f"{AWS_ID}": True}
    cleaned, counts = redact_value(value)
    flat = str(cleaned)
    assert "ghp_" not in flat and "ana@example.com" not in flat and AWS_ID not in flat
    assert cleaned["n"] == 3
    assert counts == {"github_token": 1, "email": 1, "aws_access_key_id": 1}
