"""Best-effort secret redaction with stable placeholders (PRD SEC-009, SAN-002).

How it works:
- Text is scanned with the regex patterns below, most specific first.
- In structured data, the *value* of any key named like a secret
  (``api_key``, ``password``, ...) is replaced as a whole.
- The same secret always maps to the same placeholder, for example
  ``[REDACTED:api_key:1]``, so a sanitized trace is still analyzable.

Redaction is best-effort: it cannot recognize every secret format. Every
command that relies on it says so to the user.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

PLACEHOLDER_RE = re.compile(r"\[REDACTED:([a-z0-9_]+):(\d+)\]")


@dataclass(frozen=True)
class SecretPattern:
    kind: str
    regex: re.Pattern[str]
    group: int = 0  # which regex group holds the secret itself


_NOT_PLACEHOLDER = r"(?!\[REDACTED:)"

SECRET_PATTERNS: list[SecretPattern] = [
    SecretPattern(
        "private_key",
        re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
    ),
    SecretPattern("aws_access_key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    SecretPattern("github_token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,255}\b")),
    SecretPattern("slack_token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    SecretPattern("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}")),
    SecretPattern("api_key", re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}")),
    SecretPattern(
        "jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")
    ),
    SecretPattern(
        "bearer_token",
        re.compile(r"(?i)\bbearer\s+" + _NOT_PLACEHOLDER + r"([A-Za-z0-9._~+/=-]{16,})"),
        group=1,
    ),
    SecretPattern(
        "credential",
        re.compile(
            r"(?i)\b(?:api[_-]?key|secret|password|passwd|pwd|access[_-]?token|auth[_-]?token|"
            r"client[_-]?secret)\b[\"']?\s*[:=]\s*[\"']?" + _NOT_PLACEHOLDER + r"([^\s\"',;}{]{6,})"
        ),
        group=1,
    ),
]

PII_PATTERNS: list[SecretPattern] = [
    SecretPattern("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    SecretPattern("phone", re.compile(r"(?<![\w-])\+?\d[\d ().-]{8,}\d(?![\w-])")),
]

DEFAULT_SENSITIVE_FIELDS = (
    "api_key",
    "apikey",
    "password",
    "passwd",
    "secret",
    "client_secret",
    "access_token",
    "refresh_token",
    "auth_token",
    "token",
    "authorization",
    "private_key",
)

# Structural fields are never rewritten, so event IDs and ordering survive sanitizing.
STRUCTURAL_FIELDS = frozenset(
    {
        "event_id",
        "parent_event_id",
        "timestamp",
        "event_type",
        "actor",
        "status",
        "tool_name",
        "name",
        "duration_ms",
        "trace_id",
        "schema_version",
        "call_id",
        "trust_level",
    }
)


def normalize_key(key: str) -> str:
    return key.strip().lower().replace("-", "_")


@dataclass(frozen=True)
class RedactionHit:
    """One thing that was (or would be) redacted. Never holds the secret value."""

    kind: str
    location: str
    length: int
    placeholder: str


class Redactor:
    """Stateful so the same secret gets the same placeholder across a whole trace."""

    def __init__(
        self,
        sensitive_fields: Iterable[str] = (),
        extra_patterns: Iterable[str] = (),
        include_pii: bool = False,
    ) -> None:
        self.sensitive_fields = {
            normalize_key(f) for f in (*DEFAULT_SENSITIVE_FIELDS, *sensitive_fields)
        }
        self.patterns = list(SECRET_PATTERNS)
        for index, pattern in enumerate(extra_patterns, start=1):
            self.patterns.append(SecretPattern(f"custom_{index}", re.compile(pattern)))
        if include_pii:
            self.patterns.extend(PII_PATTERNS)
        self._placeholders: dict[tuple[str, str], str] = {}
        self._counters: dict[str, int] = {}
        self.hits: list[RedactionHit] = []

    def _placeholder(self, kind: str, secret: str, location: str) -> str:
        key = (kind, secret)
        if key not in self._placeholders:
            self._counters[kind] = self._counters.get(kind, 0) + 1
            self._placeholders[key] = f"[REDACTED:{kind}:{self._counters[kind]}]"
        placeholder = self._placeholders[key]
        self.hits.append(RedactionHit(kind, location, len(secret), placeholder))
        return placeholder

    def redact_text(self, text: str, location: str = "text") -> str:
        for pattern in self.patterns:

            def replace(match: re.Match[str], pattern: SecretPattern = pattern) -> str:
                secret = match.group(pattern.group)
                if PLACEHOLDER_RE.fullmatch(secret):
                    return match.group(0)
                replacement = self._placeholder(pattern.kind, secret, location)
                if pattern.group == 0:
                    return replacement
                start, end = match.span(pattern.group)
                whole = match.group(0)
                offset = match.start(0)
                return whole[: start - offset] + replacement + whole[end - offset :]

            text = pattern.regex.sub(replace, text)
        return text

    def redact_value(self, value: Any, location: str = "$", key: str | None = None) -> Any:
        """Return a redacted deep copy of JSON-like data."""
        if key is not None and normalize_key(key) in STRUCTURAL_FIELDS:
            return value
        if (
            key is not None
            and normalize_key(key) in self.sensitive_fields
            and value not in (None, "")
        ):
            if isinstance(value, str) and PLACEHOLDER_RE.fullmatch(value):
                return value
            if isinstance(value, (str, int, float)) and not isinstance(value, bool):
                return self._placeholder(normalize_key(key), str(value), location)
        if isinstance(value, str):
            return self.redact_text(value, location)
        if isinstance(value, dict):
            return {
                k: self.redact_value(v, f"{location}.{k}", k if isinstance(k, str) else None)
                for k, v in value.items()
            }
        if isinstance(value, list):
            return [self.redact_value(v, f"{location}[{i}]") for i, v in enumerate(value)]
        return value


def contains_secret(value: Any, sensitive_fields: Iterable[str] = ()) -> list[str]:
    """Return the kinds of secrets found in `value` (including existing placeholders).

    Placeholders count, so a sanitized trace yields the same findings as the original.
    """
    probe = Redactor(sensitive_fields=sensitive_fields)
    probe.redact_value(value)  # called for its side effect: it records hits
    kinds = [hit.kind for hit in probe.hits]
    for text in _strings(value):
        kinds.extend(match.group(1) for match in PLACEHOLDER_RE.finditer(text))
    return sorted(set(kinds))


def _strings(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for child in value.values():
            yield from _strings(child)
    elif isinstance(value, list):
        for child in value:
            yield from _strings(child)
