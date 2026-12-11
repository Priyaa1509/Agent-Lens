"""Map the generic JSON/JSONL format onto the normalized schema (PRD TR-004..TR-013).

Principles applied here:
- Missing stays missing: no field is filled with a guess.
- Nothing is dropped: unknown fields move to ``attributes`` (AL-W014), and bad
  values are moved aside with a warning (AL-W019) instead of being discarded.
- Problems that make the data unusable (no event_type, events not objects) are
  errors (AL-E008), because analysis on top of them would be meaningless.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from agentlens.errors import AgentLensError
from agentlens.ingestion.loader import RawTrace
from agentlens.schema import TRACE_SCHEMA_VERSION
from agentlens.schema.trace import (
    ACTORS,
    EVENT_TYPES,
    STATUSES,
    Event,
    QualityIssue,
    Trace,
    TraceSource,
)

KNOWN_EVENT_FIELDS = {
    "event_id",
    "parent_event_id",
    "timestamp",
    "event_type",
    "actor",
    "name",
    "input",
    "output",
    "tool_name",
    "tool_arguments",
    "status",
    "duration_ms",
    "attributes",
}
KNOWN_TRACE_FIELDS = {"schema_version", "trace_id", "source", "metadata", "events"}


@dataclass
class NormalizedTrace:
    """A normalized trace plus everything we noticed about the input's quality."""

    trace: Trace
    issues: list[QualityIssue] = field(default_factory=list)
    # Filled by format detection: chosen adapter and every candidate's score/reason.
    detection: dict[str, Any] | None = None


def parse_timestamp(value: str) -> datetime | None:
    """Parse ISO 8601 (Python 3.11 accepts a trailing Z). Returns None if unreadable."""
    try:
        return datetime.fromisoformat(value.strip())
    except ValueError:
        return None


class _Collector:
    """Accumulates per-code issues so one warning lists every affected event."""

    def __init__(self) -> None:
        self._grouped: dict[tuple[str, str | None, str], list[str]] = defaultdict(list)
        self._order: list[tuple[str, str | None, str]] = []

    def add(
        self, code: str, message: str, event_id: str | None, field_name: str | None = None
    ) -> None:
        key = (code, field_name, message)
        if key not in self._grouped:
            self._order.append(key)
        if event_id is not None:
            self._grouped[key].append(event_id)

    def issues(self) -> list[QualityIssue]:
        return [
            QualityIssue(code=code, field=field_name, message=message, event_ids=self._grouped[key])
            for key in self._order
            for code, field_name, message in [key]
        ]


def _as_id(value: Any) -> str | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, str) and value.strip():
        return value
    if isinstance(value, int):
        return str(value)
    return None


def _event_where(raw: RawTrace, index: int) -> str:
    if raw.line_numbers is not None:
        return f"{raw.path} line {raw.line_numbers[index]}"
    return f"{raw.path} at $.events[{index}]"


def _normalize_event(
    raw: RawTrace, index: int, record: Any, seen_ids: dict[str, int], notes: _Collector
) -> Event:
    where = _event_where(raw, index)
    if not isinstance(record, dict):
        raise AgentLensError(
            "AL-E008", f"Event {index + 1} is a {type(record).__name__}, not a JSON object", where
        )
    attributes: dict[str, Any] = {}
    raw_attributes = record.get("attributes", {})
    if isinstance(raw_attributes, dict):
        attributes.update(raw_attributes)

    # --- identity ---
    event_id = _as_id(record.get("event_id"))
    if event_id is None:
        if "event_id" in record:
            attributes["invalid_event_id"] = record["event_id"]
        event_id = f"gen-{index + 1:04d}"
        notes.add(
            "AL-W015", "Missing event_id; a deterministic ID was generated", event_id, "event_id"
        )
    if event_id in seen_ids:
        seen_ids[event_id] += 1
        attributes["original_event_id"] = event_id
        event_id = f"{event_id}~{seen_ids[event_id]}"
        notes.add("AL-W011", "Duplicate event_id renamed", event_id, "event_id")
    seen_ids.setdefault(event_id, 1)

    if not isinstance(raw_attributes, dict):
        attributes["invalid_attributes"] = raw_attributes
        notes.add("AL-W019", "attributes must be an object", event_id, "attributes")

    # --- event_type (required) ---
    if "event_type" not in record:
        raise AgentLensError(
            "AL-E008",
            f"Event {index + 1} (id {event_id}) has no event_type",
            where,
            f"Add an event_type, one of: {', '.join(EVENT_TYPES)}.",
        )
    event_type = record["event_type"]
    if event_type not in EVENT_TYPES:
        attributes["original_event_type"] = event_type
        notes.add(
            "AL-W017",
            f"Unrecognized event_type {event_type!r} treated as 'unknown'",
            event_id,
            "event_type",
        )
        event_type = "unknown"

    # --- enums that may be unknown ---
    def enum_field(name: str, allowed: tuple[str, ...]) -> str | None:
        value = record.get(name)
        if value is None:
            return None
        if value in allowed:
            return str(value)
        attributes[f"original_{name}"] = value
        notes.add(
            "AL-W017",
            f"Unrecognized {name} {value!r} treated as 'unknown' (expected one of {', '.join(allowed)})",
            event_id,
            name,
        )
        return "unknown"

    actor = enum_field("actor", ACTORS)
    status = enum_field("status", STATUSES)

    # --- typed optional fields ---
    def text_field(name: str) -> str | None:
        value = record.get(name)
        if value is None or isinstance(value, str):
            return value
        attributes[f"invalid_{name}"] = value
        notes.add("AL-W019", f"{name} must be text", event_id, name)
        return None

    name = text_field("name")
    tool_name = text_field("tool_name")

    parent = record.get("parent_event_id")
    parent_id = _as_id(parent)
    if parent is not None and parent_id is None:
        attributes["invalid_parent_event_id"] = parent
        notes.add(
            "AL-W019", "parent_event_id must be text or an integer", event_id, "parent_event_id"
        )

    timestamp: datetime | None = None
    raw_ts = record.get("timestamp")
    raw_timestamp: str | None = None
    if isinstance(raw_ts, str):
        raw_timestamp = raw_ts
        timestamp = parse_timestamp(raw_ts)
        if timestamp is None:
            notes.add("AL-W010", "Timestamp is not ISO 8601", event_id, "timestamp")
    elif raw_ts is not None:
        # Numbers are ambiguous (seconds? milliseconds?) so we refuse to guess.
        attributes["invalid_timestamp"] = raw_ts
        notes.add(
            "AL-W010",
            "Timestamp is not an ISO 8601 string (numeric epochs are ambiguous)",
            event_id,
            "timestamp",
        )

    duration = record.get("duration_ms")
    duration_ms: float | None = None
    if isinstance(duration, (int, float)) and not isinstance(duration, bool) and duration >= 0:
        duration_ms = float(duration)
    elif duration is not None:
        attributes["invalid_duration_ms"] = duration
        notes.add("AL-W019", "duration_ms must be a non-negative number", event_id, "duration_ms")

    # --- preserve unknown fields ---
    for key in sorted(set(record) - KNOWN_EVENT_FIELDS):
        target = key if key not in attributes else f"source.{key}"
        attributes[target] = record[key]
        notes.add("AL-W014", f"Unmapped field '{key}' preserved under attributes", event_id, key)

    if event_type == "tool_call" and not tool_name:
        notes.add("AL-W020", "tool_call event has no tool_name", event_id, "tool_name")

    return Event(
        event_id=event_id,
        source_index=index,
        event_type=event_type,
        parent_event_id=parent_id,
        timestamp=timestamp,
        raw_timestamp=raw_timestamp,
        actor=actor,
        name=name,
        input=record.get("input"),
        output=record.get("output"),
        tool_name=tool_name,
        tool_arguments=record.get("tool_arguments"),
        status=status,
        duration_ms=duration_ms,
        attributes=attributes,
    )


def normalize_generic(raw: RawTrace, format_name: str) -> NormalizedTrace:
    """Normalize the generic format: an object with an `events` list, a bare list, or JSONL."""
    notes = _Collector()
    metadata: dict[str, Any] = {}
    framework = "unknown"
    trace_id: str | None = None

    if isinstance(raw.data, dict):
        top = raw.data
        records = top.get("events")
        if not isinstance(records, list):
            raise AgentLensError("AL-E008", "'events' must be a list", f"{raw.path} at $.events")
        version = top.get("schema_version")
        if version is not None and not str(version).startswith("1."):
            raise AgentLensError(
                "AL-E008",
                f"schema_version {version!r} is not supported (this AgentLens reads 1.x)",
                f"{raw.path} at $.schema_version",
            )
        trace_id = _as_id(top.get("trace_id"))
        source = top.get("source")
        if isinstance(source, dict) and isinstance(source.get("framework"), str):
            framework = source["framework"]
        if isinstance(top.get("metadata"), dict):
            metadata.update(top["metadata"])
        for key in sorted(set(top) - KNOWN_TRACE_FIELDS):
            metadata[key] = top[key]
            notes.add(
                "AL-W014", f"Unmapped top-level field '{key}' preserved under metadata", None, key
            )
    elif isinstance(raw.data, list):
        records = raw.data
    else:
        raise AgentLensError("AL-E008", "The trace must be a JSON object or list", str(raw.path))

    if trace_id is None:
        trace_id = raw.path.stem
        notes.add(
            "AL-W015",
            f"No trace_id in the file; using the file name '{trace_id}'",
            None,
            "trace_id",
        )

    seen_ids: dict[str, int] = {}
    events = [_normalize_event(raw, i, record, seen_ids, notes) for i, record in enumerate(records)]

    trace = Trace(
        schema_version=TRACE_SCHEMA_VERSION,
        trace_id=trace_id,
        source=TraceSource(format=format_name, framework=framework, file_name=raw.path.name),
        metadata=metadata,
        events=events,
    )
    return NormalizedTrace(trace=trace, issues=notes.issues())
