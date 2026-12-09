"""Remove secrets and personal data from memory before it is stored (ADR 0029).

Detected spans are replaced with ``[REDACTED:<kind>]`` so the surrounding words stay
readable and searchable. Only the kinds and counts are recorded, never the values.
Detectors favour precision: a pattern must be specific enough that ordinary prose,
hashes, UUIDs and file paths do not match.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from typing import Any, Literal

RedactionLevel = Literal["secrets_and_pii", "secrets", "off"]


@dataclass(frozen=True)
class Detector:
    kind: str
    pattern: re.Pattern[str]
    pii: bool = False
    group: int = 0  # replace only this group, keeping labels such as "password="


def _rx(pattern: str, flags: int = 0) -> re.Pattern[str]:
    return re.compile(pattern, flags)


DETECTORS: tuple[Detector, ...] = (
    Detector("private_key", _rx(r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----[\s\S]*?(?:-----END (?:[A-Z]+ )*PRIVATE KEY-----|$)")),
    Detector("anthropic_key", _rx(r"\bsk-ant-[A-Za-z0-9_-]{20,}")),
    Detector("openai_key", _rx(r"\bsk-(?:proj-|svcacct-|admin-)?[A-Za-z0-9_-]{20,}")),
    Detector("github_token", _rx(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{60,})")),
    Detector("gitlab_token", _rx(r"\bglpat-[A-Za-z0-9_-]{20,}")),
    Detector("aws_access_key_id", _rx(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")),
    Detector("aws_secret_access_key", _rx(r"(?i)\baws_?secret_?(?:access_?)?key\b[\"']?\s*[:=]\s*[\"']?([A-Za-z0-9/+]{40})\b"), group=1),
    Detector("slack_token", _rx(r"\bxox[abposr]-[A-Za-z0-9-]{10,}")),
    Detector("slack_webhook", _rx(r"https://hooks\.slack\.com/services/[A-Za-z0-9/]+")),
    Detector("stripe_key", _rx(r"\b(?:sk|rk|pk)_(?:live|test)_[A-Za-z0-9]{16,}")),
    Detector("google_api_key", _rx(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    Detector("npm_token", _rx(r"\bnpm_[A-Za-z0-9]{36}\b")),
    Detector("huggingface_token", _rx(r"\bhf_[A-Za-z0-9]{34,}\b")),
    Detector("jwt", _rx(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")),
    Detector("bearer_token", _rx(r"(?i)\bauthorization\s*:\s*(?:bearer|token)\s+([A-Za-z0-9._~+/=-]{16,})"), group=1),
    Detector("url_credentials", _rx(r"\b[a-z][a-z0-9+.-]*://[^\s:/@]+:([^\s@/]{3,})@"), group=1),
    Detector("password_assignment", _rx(r"(?i)\b(?:password|passwd|pwd|secret|api_?key|access_?token)\b[\"']?\s*[:=]\s*[\"']?([^\s\"',;]{6,})"), group=1),
    Detector("email", _rx(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b"), pii=True),
    Detector("credit_card", _rx(r"\b(?:\d[ -]?){12,18}\d\b"), pii=True),
)


def _luhn(digits: str) -> bool:
    total = 0
    for index, char in enumerate(reversed(digits)):
        value = int(char)
        if index % 2:
            value *= 2
            if value > 9:
                value -= 9
        total += value
    return total % 10 == 0


def _real_match(detector: Detector, match: re.Match[str]) -> bool:
    if detector.kind == "credit_card":
        digits = re.sub(r"\D", "", match.group(0))
        return 13 <= len(digits) <= 19 and _luhn(digits)
    if detector.kind == "password_assignment":
        value = match.group(1)
        return not value.startswith("[REDACTED") and not value.startswith(("$", "{", "<", "%")) and value.lower() not in {"none", "null", "true", "false", "required", "optional"}
    return True


def redact_text(text: str, level: RedactionLevel = "secrets_and_pii") -> tuple[str, Counter[str]]:
    counts: Counter[str] = Counter()
    if level == "off" or not text:
        return text, counts
    for detector in DETECTORS:
        if detector.pii and level != "secrets_and_pii":
            continue

        def replace(match: re.Match[str], detector: Detector = detector) -> str:
            if not _real_match(detector, match):
                return match.group(0)
            counts[detector.kind] += 1
            whole, start, end = match.group(0), match.start(detector.group) - match.start(), match.end(detector.group) - match.start()
            return whole[:start] + f"[REDACTED:{detector.kind}]" + whole[end:]

        text = detector.pattern.sub(replace, text)
    return text, counts


def redact_value(value: Any, level: RedactionLevel = "secrets_and_pii") -> tuple[Any, Counter[str]]:
    """Redact every string inside a JSON-compatible value, keys included."""
    counts: Counter[str] = Counter()
    if isinstance(value, str):
        return redact_text(value, level)
    if isinstance(value, list):
        out = []
        for item in value:
            cleaned, found = redact_value(item, level)
            out.append(cleaned)
            counts += found
        return out, counts
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            clean_key, key_found = redact_text(key, level) if isinstance(key, str) else (key, Counter())
            cleaned, found = redact_value(item, level)
            result[clean_key] = cleaned
            counts += key_found + found
        return result, counts
    return value, counts


def summary(counts: Counter[str]) -> list[dict[str, Any]]:
    return [{"kind": kind, "count": counts[kind]} for kind in sorted(counts)]
