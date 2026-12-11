"""AgentDebugX trajectory IR and loose event lists.

Ported from AgentDebugX ``ingest/adapters/importers.py`` (``agenttrajectory`` and
``event_list`` formats), MIT License, Copyright (c) 2024 Haofei Yu. See
THIRD_PARTY_NOTICES.md.
"""

from __future__ import annotations

from typing import Any

from agentlens.adapters._util import ADX_EVENT_TYPES, EventBuilder, as_list, opt_str, parse_iso, top
from agentlens.adapters.base import Adapter, Converted, Sniff, no, yes
from agentlens.ingestion.loader import RawTrace
from agentlens.schema.trace import EVENT_TYPES

ADX_ONLY_TYPES = set(ADX_EVENT_TYPES) - set(EVENT_TYPES)
ADX_ALIASES = {
    "message": "agent.step",
    "assistant": "agent.step",
    "user": "observation",
    "tool": "tool.call",
    "tool_result": "tool.result",
}


def _adx_type(value: Any) -> str | None:
    text = str(value or "").lower().replace("_", ".")
    if text in ADX_EVENT_TYPES:
        return text
    return ADX_ALIASES.get(str(value or "").lower())


def _map_event(builder: EventBuilder, item: dict[str, Any], source_format: str) -> None:
    """Map one AgentDebugX-style event onto the generic schema."""
    original_type = item.get("event_type", item.get("type"))
    adx_type = _adx_type(original_type)
    agent = opt_str(item.get("agent_name") or item.get("agent") or item.get("role"))
    if adx_type is None:
        event_type = "unknown"
    elif adx_type == "observation":
        # A user's message is the principal speaking; anything else is content the agent read.
        event_type = "user_input" if (agent or "").lower() in {"user", "human"} else "retrieval"
    else:
        event_type = ADX_EVENT_TYPES[adx_type]
    error = opt_str(item.get("error"))
    output = item.get("output") if "output" in item else item.get("content")
    is_tool = event_type in {"tool_call", "tool_result"}
    builder.add(
        event_type,
        event_id=opt_str(item.get("event_id") or item.get("id")),
        parent_event_id=opt_str(item.get("parent_event_id") or item.get("parent_id")),
        timestamp=parse_iso(item.get("timestamp")),
        actor="tool"
        if event_type == "tool_result"
        else ("user" if event_type == "user_input" else "agent"),
        name=None if is_tool else agent,
        # AgentDebugX puts the tool's name in agent_name for tool events.
        tool_name=agent if is_tool else None,
        tool_arguments=item.get("input") if event_type == "tool_call" else None,
        input=None if event_type == "tool_call" else item.get("input"),
        output=output if output is not None else error,
        status="failure" if error else None,
        duration_ms=item.get("duration_ms")
        if isinstance(item.get("duration_ms"), (int, float))
        else None,
        attributes={
            "source_format": source_format,
            "original_event_type": original_type,
            "error": error,
            "module": item.get("module"),
            "step_index": item.get("step_index", item.get("step")),
            "source_metadata": item.get("metadata") or None,
        },
    )


# ---------------------------------------------------------------- AgentTrajectory IR
def sniff_trajectory(raw: RawTrace) -> Sniff:
    data = top(raw)
    if data is None or not isinstance(data.get("events"), list) or "trace_id" not in data:
        return no("needs a top-level object with 'trace_id' and an 'events' list")
    events = [e for e in data["events"] if isinstance(e, dict)]
    if not events:
        return no("'events' is empty, so the AgentDebugX event vocabulary cannot be confirmed")
    adx = [e for e in events if str(e.get("event_type", "")).lower() in ADX_ONLY_TYPES]
    if not adx:
        return no("no event uses an AgentDebugX-only event_type (such as tool.call or agent.step)")
    return yes(
        95,
        f"{len(adx)} of {len(events)} events use AgentDebugX event types such as '{adx[0]['event_type']}'",
    )


def convert_trajectory(raw: RawTrace) -> Converted:
    data = top(raw) or {}
    builder = EventBuilder()
    for item in data.get("events", []):
        if isinstance(item, dict):
            _map_event(builder, item, "agentdebugx-trajectory")
    metadata = {
        k: data.get(k)
        for k in ("task_id", "goal", "started_at", "ended_at")
        if data.get(k) is not None
    }
    if isinstance(data.get("metadata"), dict) and data["metadata"]:
        metadata["source_metadata"] = data["metadata"]
    return Converted(
        events=builder.events,
        trace_id=opt_str(data.get("trace_id")),
        framework=opt_str(data.get("framework")) or "agentdebugx",
        metadata=metadata,
        notes=builder.notes(),
    )


# ---------------------------------------------------------------- loose event lists
def _event_items(raw: RawTrace) -> list[Any] | None:
    data = top(raw)
    if data is not None and isinstance(data.get("events"), list):
        return as_list(data["events"])
    if isinstance(raw.data, list):
        return raw.data
    return None


def sniff_event_list(raw: RawTrace) -> Sniff:
    items = _event_items(raw)
    if not items:
        return no("needs an 'events' list or a list of event objects")
    if not all(isinstance(i, dict) for i in items):
        return no("event list contains non-objects")
    if not all("type" in i or "event_type" in i for i in items):
        return no("not every item has 'type' or 'event_type'")
    # Only exact AgentDebugX names count here, not loose aliases such as "user".
    adx = [
        i
        for i in items
        if str(i.get("event_type", i.get("type", ""))).lower().replace("_", ".") in ADX_ONLY_TYPES
    ]
    if adx:
        # Beats the generic adapter's "unknown event_type" score (40), so 'plan' maps to model_call.
        return yes(
            45,
            f"{len(adx)} item(s) use AgentDebugX event names such as '{adx[0].get('event_type', adx[0].get('type'))}'",
        )
    return yes(30, "a list of objects with 'type'/'event_type' (loose fallback)")


def convert_event_list(raw: RawTrace) -> Converted:
    data = top(raw) or {}
    builder = EventBuilder()
    for item in _event_items(raw) or []:
        if isinstance(item, dict):
            _map_event(builder, item, "event-list")
    return Converted(
        events=builder.events,
        trace_id=opt_str(data.get("trace_id")),
        framework=opt_str(data.get("framework")) or "event-list",
        notes=[
            *builder.notes(),
            "event types were mapped from loose 'type' values; unknown ones became 'unknown'",
        ],
    )


AGENTDEBUGX_TRAJECTORY = Adapter(
    name="agentdebugx-trajectory",
    title="AgentDebugX trajectory",
    framework="agentdebugx",
    description="AgentDebugX's portable AgentTrajectory JSON (events with types like tool.call, agent.step, llm.response).",
    origin="agentdebugx",
    provenance="AgentDebugX schema (agentdebug.schema.AgentTrajectory) and examples/sample_trace.json",
    sniff=sniff_trajectory,
    convert=convert_trajectory,
)
EVENT_LIST = Adapter(
    name="event-list",
    title="Loose event list",
    framework="unknown",
    description="Fallback for lists of events that use 'type' or 'event_type' with framework-specific names.",
    origin="agentdebugx",
    provenance="AgentDebugX 'event_list' importer",
    sniff=sniff_event_list,
    convert=convert_event_list,
)
