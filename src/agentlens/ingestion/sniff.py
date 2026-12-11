"""Format auto-detection (PRD TR-010..TR-012).

Each supported format has a "sniffer": a cheap structural check that returns
``None`` when the input matches, or a short reason when it does not. Detection
never guesses: if nothing matches we raise AL-E007 listing every format tried
and why each was rejected.

Only the generic formats ship today. Framework adapters (OpenTelemetry, LangSmith,
...) are deliberately absent until a real sample export is in tests/fixtures
(PRD TR-010); see docs/convert-your-own-format.md for mapping your own format.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from agentlens.errors import AgentLensError
from agentlens.ingestion.loader import RawTrace
from agentlens.ingestion.normalize import NormalizedTrace, normalize_generic


@dataclass(frozen=True)
class TraceFormat:
    name: str
    description: str
    sniff: Callable[[RawTrace], str | None]
    normalize: Callable[[RawTrace], NormalizedTrace]


def _sniff_generic_json(raw: RawTrace) -> str | None:
    if raw.kind != "json":
        return "file is JSONL, not a single JSON document"
    data = raw.data
    if isinstance(data, dict):
        if "events" not in data:
            return "top-level object has no 'events' field"
        if not isinstance(data["events"], list):
            return "'events' is not a list"
        return None
    if isinstance(data, list):
        if data and not all(isinstance(item, dict) for item in data):
            return "top-level list contains non-objects"
        if data and not any("event_type" in item for item in data):
            return "list items have no 'event_type' field"
        return None
    return "top-level value is neither an object nor a list"


def _sniff_generic_jsonl(raw: RawTrace) -> str | None:
    if raw.kind != "jsonl":
        return "file is a single JSON document, not JSONL"
    if not all(isinstance(item, dict) for item in raw.data):
        return "some lines are not JSON objects"
    if raw.data and not any("event_type" in item for item in raw.data):
        return "no line has an 'event_type' field"
    return None


FORMATS: list[TraceFormat] = [
    TraceFormat(
        "generic-json",
        "AgentLens generic schema: {'events': [...]} or a list of events",
        _sniff_generic_json,
        lambda raw: normalize_generic(raw, "generic-json"),
    ),
    TraceFormat(
        "generic-jsonl",
        "AgentLens generic schema, one event object per line",
        _sniff_generic_jsonl,
        lambda raw: normalize_generic(raw, "generic-jsonl"),
    ),
]
FORMAT_NAMES = [fmt.name for fmt in FORMATS]


def detect_format(raw: RawTrace, forced: str | None = None) -> TraceFormat:
    """Return the matching format, or raise AL-E007 explaining every rejection."""
    if forced is not None:
        for fmt in FORMATS:
            if fmt.name == forced:
                reason = fmt.sniff(raw)
                if reason is not None:
                    raise AgentLensError(
                        "AL-E007",
                        f"The file does not look like {forced}: {reason}",
                        str(raw.path),
                    )
                return fmt
        raise AgentLensError(
            "AL-E031",
            f"Unknown input format {forced!r}",
            "--input-format",
            f"Use one of: {', '.join(FORMAT_NAMES)}.",
        )

    matches: list[TraceFormat] = []
    reasons: list[str] = []
    for fmt in FORMATS:
        reason = fmt.sniff(raw)
        if reason is None:
            matches.append(fmt)
        else:
            reasons.append(f"{fmt.name}: {reason}")
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise AgentLensError(
            "AL-E007", "No supported format matched. Tried -> " + "; ".join(reasons), str(raw.path)
        )
    raise AgentLensError(
        "AL-E007",
        "More than one format matched: " + ", ".join(m.name for m in matches),
        str(raw.path),
        "Choose one explicitly with --input-format.",
    )
