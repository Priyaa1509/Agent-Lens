"""Small helpers shared by adapters. Several are ported from AgentDebugX (MIT); see
THIRD_PARTY_NOTICES.md."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from agentlens.ingestion.loader import RawTrace


def records(raw: RawTrace) -> list[Any]:
    """The input as a list of records: JSONL lines, a top-level JSON list, or [object]."""
    if isinstance(raw.data, list):
        return raw.data
    return [raw.data]


def dict_records(raw: RawTrace) -> list[dict[str, Any]] | None:
    """Records if every one is an object, else None."""
    items = records(raw)
    if items and all(isinstance(item, dict) for item in items):
        return items
    return None


def top(raw: RawTrace) -> dict[str, Any] | None:
    """The single top-level object (a JSON object, or a one-line JSONL file)."""
    if isinstance(raw.data, dict):
        return raw.data
    if isinstance(raw.data, list) and len(raw.data) == 1 and isinstance(raw.data[0], dict):
        return raw.data[0]
    return None


def as_dict(value: Any, default: dict[str, Any] | None = None) -> dict[str, Any]:
    """`value` if it is an object, else `default` (or an empty dict)."""
    if isinstance(value, dict):
        return value
    return default if default is not None else {}


def as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def opt_str(value: Any) -> str | None:
    if value is None or isinstance(value, bool):
        return None
    text = str(value)
    return text or None


def iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt is not None else None


def parse_iso(value: Any) -> str | None:
    """Return an ISO string if `value` is a readable ISO 8601 timestamp, else None."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        datetime.fromisoformat(text)
    except ValueError:
        return None
    return value.strip()


def epoch_seconds(value: Any) -> str | None:
    """Convert a Unix epoch in *seconds* (used where the format documents it) to ISO."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        return iso(datetime.fromtimestamp(float(value), tz=UTC))
    except (OverflowError, OSError, ValueError):
        return None


def epoch_auto_ms(value: Any) -> str | None:
    """OpenClaw convention: values above 1e12 are milliseconds, else seconds."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return parse_iso(value)
    seconds = float(value) / 1000.0 if float(value) > 1_000_000_000_000 else float(value)
    return epoch_seconds(seconds)


def content_text(content: Any) -> str | None:
    """Flatten chat content (string, or a list of text blocks) into text."""
    if content is None:
        return None
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict):
                text = item.get("text") if item.get("text") is not None else item.get("content")
                if isinstance(text, str):
                    parts.append(text)
                elif text is not None:
                    parts.append(json.dumps(text, ensure_ascii=False))
            elif isinstance(item, str):
                parts.append(item)
        return "\n".join(parts) if parts else None
    return json.dumps(content, ensure_ascii=False)


def json_arguments(value: Any) -> Any:
    """Tool arguments often arrive as a JSON string; return the parsed object when possible."""
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value
    return value


class EventBuilder:
    """Collects generic events and generates position-based IDs when the source has none."""

    def __init__(self, prefix: str = "evt") -> None:
        self.events: list[dict[str, Any]] = []
        self.prefix = prefix
        self.generated_ids = False

    def add(self, event_type: str, *, event_id: str | None = None, **fields: Any) -> str:
        if event_id is None:
            event_id = f"{self.prefix}-{len(self.events) + 1:04d}"
            self.generated_ids = True
        attributes = {k: v for k, v in fields.pop("attributes", {}).items() if v is not None}
        event: dict[str, Any] = {"event_id": event_id, "event_type": event_type}
        event.update({k: v for k, v in fields.items() if v is not None})
        if attributes:
            event["attributes"] = attributes
        self.events.append(event)
        return event_id

    def notes(self) -> list[str]:
        if self.generated_ids:
            return ["some events had no ID in the source; IDs were generated from their position"]
        return []


# AgentDebugX event types -> AgentLens event types. `observation` depends on who spoke.
ADX_EVENT_TYPES = {
    "run.start": "unknown",
    "run.end": "final",
    "agent.step": "model_call",
    "llm.call": "model_call",
    "llm.response": "model_call",
    "tool.call": "tool_call",
    "tool.result": "tool_result",
    "memory.read": "retrieval",
    "memory.write": "unknown",
    "reflection": "model_call",
    "plan": "model_call",
    "handoff": "handoff",
    "guardrail": "unknown",
    "observation": "user_input",
    "error": "error",
    "human.feedback": "user_input",
}
