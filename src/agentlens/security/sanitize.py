"""Produce a shareable copy of a trace (PRD 8.12, SAN-001..SAN-007).

The *raw* file is redacted, not the normalized trace, so the output keeps the
original format, event IDs, order, and structure, and still analyzes the same way.
"""

from __future__ import annotations

import json

from agentlens.ingestion.loader import RawTrace
from agentlens.security.redaction import RedactionHit, Redactor

SANITIZE_NOTICE = (
    "Automated redaction is best-effort and can miss secrets in unusual formats. "
    "Review the output file yourself before sharing it."
)


def sanitize_raw(raw: RawTrace, redactor: Redactor) -> str:
    """Return the sanitized file content in the same format (JSON or JSONL) as the input."""
    if raw.kind == "jsonl":
        lines = []
        for index, record in enumerate(raw.data):
            line_no = raw.line_numbers[index] if raw.line_numbers else index + 1
            lines.append(
                json.dumps(redactor.redact_value(record, f"line {line_no}"), ensure_ascii=False)
            )
        return "\n".join(lines) + "\n"
    return json.dumps(redactor.redact_value(raw.data, "$"), indent=2, ensure_ascii=False) + "\n"


def preview_redactions(raw: RawTrace, redactor: Redactor) -> list[RedactionHit]:
    """What `sanitize` would replace. Hits record kind, location, and length, never the value."""
    sanitize_raw(raw, redactor)
    return list(redactor.hits)
