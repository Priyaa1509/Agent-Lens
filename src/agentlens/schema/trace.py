"""The normalized, framework-neutral trace (PRD Section 9).

Rule of thumb for this file: missing data stays missing. Every optional field
defaults to ``None`` and nothing here fills in guesses.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from agentlens.schema import TRACE_SCHEMA_VERSION

EventType = Literal[
    "user_input",
    "model_call",
    "tool_call",
    "tool_result",
    "retrieval",
    "handoff",
    "error",
    "retry",
    "final",
    "unknown",
]
Actor = Literal["agent", "tool", "user", "system", "unknown"]
Status = Literal["success", "failure", "pending", "unknown"]

EVENT_TYPES: tuple[str, ...] = EventType.__args__  # type: ignore[attr-defined]
ACTORS: tuple[str, ...] = Actor.__args__  # type: ignore[attr-defined]
STATUSES: tuple[str, ...] = Status.__args__  # type: ignore[attr-defined]


class Event(BaseModel):
    """One normalized event. `source_index` is its 0-based position in the input file."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    event_id: str
    source_index: int
    event_type: EventType
    parent_event_id: str | None = None
    timestamp: datetime | None = None
    raw_timestamp: str | None = None
    actor: Actor | None = None
    name: str | None = None
    input: Any = None
    output: Any = None
    tool_name: str | None = None
    tool_arguments: Any = None
    status: Status | None = None
    duration_ms: float | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)

    def label(self) -> str:
        """Short human label used in timelines: tool name, then name, then type."""
        return self.tool_name or self.name or self.event_type


class TraceSource(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    format: str
    framework: str = "unknown"
    file_name: str | None = None


class Trace(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: str = TRACE_SCHEMA_VERSION
    trace_id: str
    source: TraceSource
    metadata: dict[str, Any] = Field(default_factory=dict)
    events: list[Event]


class QualityIssue(BaseModel):
    """A trace-quality warning (AL-W codes). Not a finding: it describes the input itself."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    code: str
    message: str
    event_ids: list[str] = Field(default_factory=list)
    field: str | None = None
