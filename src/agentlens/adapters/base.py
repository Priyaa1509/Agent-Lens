"""Adapter building blocks.

An adapter turns one trace format into the AgentLens generic trace. It has two
plain functions:

- ``sniff(raw) -> Sniff``: a cheap structural check. ``score`` is 0 when the
  input does not match (``reason`` says why) and 1-100 when it does (``reason``
  says what matched). Higher scores mean "more specific", so a format with a
  distinctive signature beats a loose fallback.
- ``convert(raw) -> Converted``: map records to generic events. It must not
  invent values. Anything it skipped or inferred is listed in ``notes``, and
  those notes become AL-W021 trace-quality warnings.

After conversion, every adapter goes through the same `normalize_generic`, so all
validation, limits, and warnings apply equally to every format.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from agentlens.ingestion.loader import RawTrace
from agentlens.ingestion.normalize import NormalizedTrace, normalize_generic
from agentlens.schema.trace import QualityIssue

Origin = Literal["agentlens", "agentdebugx"]


@dataclass(frozen=True)
class Sniff:
    score: int
    reason: str

    @property
    def matched(self) -> bool:
        return self.score > 0


def no(reason: str) -> Sniff:
    return Sniff(0, reason)


def yes(score: int, reason: str) -> Sniff:
    assert 1 <= score <= 100, "sniff scores are 1..100"
    return Sniff(score, reason)


@dataclass
class Converted:
    """Generic-format payload produced by an adapter, plus what it could not map."""

    events: list[dict[str, Any]]
    trace_id: str | None = None
    framework: str = "unknown"
    metadata: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Adapter:
    name: str
    title: str
    framework: str
    description: str
    origin: Origin
    provenance: str
    sniff: Callable[[RawTrace], Sniff]
    convert: Callable[[RawTrace], Converted] | None = None  # None = already generic

    def normalize(self, raw: RawTrace) -> NormalizedTrace:
        if self.convert is None:
            return normalize_generic(raw, self.name)
        converted = self.convert(raw)
        payload: dict[str, Any] = {
            "schema_version": "1.0",
            "source": {"framework": converted.framework},
            "metadata": {**converted.metadata, "adapter": self.name},
            "events": converted.events,
        }
        if converted.trace_id:
            payload["trace_id"] = converted.trace_id
        result = normalize_generic(
            RawTrace(path=raw.path, kind="json", data=payload, line_numbers=None), self.name
        )
        notes = [
            QualityIssue(code="AL-W021", message=f"{self.title}: {note}", field=None)
            for note in converted.notes
        ]
        return NormalizedTrace(trace=result.trace, issues=[*notes, *result.issues])

    def describe(self) -> dict[str, str]:
        return {
            "name": self.name,
            "title": self.title,
            "framework": self.framework,
            "description": self.description,
            "origin": self.origin,
            "provenance": self.provenance,
        }
