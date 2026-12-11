"""The AgentLens generic format (docs/trace-schema.md). No conversion needed."""

from __future__ import annotations

from typing import Any

from agentlens.adapters.base import Adapter, Sniff, no, yes
from agentlens.ingestion.loader import RawTrace
from agentlens.schema.trace import EVENT_TYPES


def _score_events(events: list[Any], container: str) -> Sniff:
    if not events:
        return yes(50, f"{container} is empty (any generic trace)")
    if not all(isinstance(e, dict) for e in events):
        return no(f"{container} contains non-objects")
    typed = [e for e in events if "event_type" in e]
    if not typed:
        # Still claim it weakly, so normalization can name exactly which event lacks event_type.
        return yes(
            20, f"objects in {container}, but none has 'event_type' (the report will say which)"
        )
    known = [e for e in typed if e["event_type"] in EVENT_TYPES]
    if len(known) == len(events):
        return yes(90, f"every item has an AgentLens event_type ({len(events)} events)")
    if len(typed) == len(events):
        return yes(
            40,
            f"every item has event_type, but {len(events) - len(known)} use values AgentLens does not know",
        )
    return yes(35, f"{len(typed)} of {len(events)} items have an event_type")


def sniff_generic_json(raw: RawTrace) -> Sniff:
    if raw.kind != "json":
        return no("file is JSONL, not a single JSON document")
    if isinstance(raw.data, dict):
        events = raw.data.get("events")
        if not isinstance(events, list):
            return no("no top-level 'events' list")
        return _score_events(events, "'events'")
    if isinstance(raw.data, list):
        return _score_events(raw.data, "the top-level list")
    return no("top-level value is neither an object nor a list")


def sniff_generic_jsonl(raw: RawTrace) -> Sniff:
    if raw.kind != "jsonl":
        return no("file is a single JSON document, not JSONL")
    return _score_events(raw.data, "the JSONL lines")


GENERIC_JSON = Adapter(
    name="generic-json",
    title="AgentLens generic JSON",
    framework="any",
    description="The native AgentLens schema: {'events': [...]} or a list of events, each with an event_type.",
    origin="agentlens",
    provenance="AgentLens trace schema 1.0 (docs/trace-schema.md)",
    sniff=sniff_generic_json,
)
GENERIC_JSONL = Adapter(
    name="generic-jsonl",
    title="AgentLens generic JSONL",
    framework="any",
    description="The native AgentLens schema with one event object per line.",
    origin="agentlens",
    provenance="AgentLens trace schema 1.0 (docs/trace-schema.md)",
    sniff=sniff_generic_jsonl,
)
