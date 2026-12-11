"""Match tool calls with their results (PRD EV-002).

Matching criteria, in priority order (documented in docs/trace-schema.md):
1. Explicit link: the result's ``parent_event_id`` is the call's ``event_id``,
   or both carry the same ``attributes.call_id``.
2. Order fallback: an unmatched result is paired with the earliest preceding
   unmatched call that has the *same tool_name*. If the result has no
   tool_name, it is paired only when exactly one earlier call is unmatched,
   because choosing between several would be a guess.

A call counts as *self-contained* (no separate result needed) when the call
event itself records an ``output`` or a final ``status`` of success/failure.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from agentlens.schema.trace import Event


@dataclass
class Pairing:
    result_for_call: dict[str, str] = field(default_factory=dict)
    call_for_result: dict[str, str] = field(default_factory=dict)
    self_contained: set[str] = field(default_factory=set)
    unresolved_calls: list[str] = field(default_factory=list)
    orphan_results: list[str] = field(default_factory=list)

    def outcome(self, call: Event, by_id: dict[str, Event]) -> str:
        """Return 'completed', 'attempted', or 'unknown' for a call, from trace evidence only."""
        result_id = self.result_for_call.get(call.event_id)
        status = by_id[result_id].status if result_id else call.status
        if status == "success":
            return "completed"
        if status == "failure":
            return "attempted"
        return "unknown"


def _call_key(event: Event) -> str | None:
    value = event.attributes.get("call_id")
    return str(value) if isinstance(value, (str, int)) and not isinstance(value, bool) else None


def pair_tool_calls(ordered: list[Event]) -> Pairing:
    pairing = Pairing()
    calls = [e for e in ordered if e.event_type == "tool_call"]
    results = [e for e in ordered if e.event_type == "tool_result"]
    call_ids = {c.event_id for c in calls}
    calls_by_key = {key: c.event_id for c in calls if (key := _call_key(c))}

    def link(call_id: str, result_id: str) -> None:
        pairing.result_for_call[call_id] = result_id
        pairing.call_for_result[result_id] = call_id

    # 1. explicit links
    for result in results:
        if (
            result.parent_event_id in call_ids
            and result.parent_event_id not in pairing.result_for_call
        ):
            link(result.parent_event_id, result.event_id)
            continue
        key = _call_key(result)
        if key and key in calls_by_key and calls_by_key[key] not in pairing.result_for_call:
            link(calls_by_key[key], result.event_id)

    # 2. order fallback
    position = {e.event_id: i for i, e in enumerate(ordered)}
    for result in results:
        if result.event_id in pairing.call_for_result:
            continue
        earlier = [
            c
            for c in calls
            if c.event_id not in pairing.result_for_call
            and position[c.event_id] < position[result.event_id]
        ]
        if result.tool_name:
            same = [c for c in earlier if c.tool_name == result.tool_name]
            if same:
                link(same[0].event_id, result.event_id)
                continue
        elif len(earlier) == 1:
            link(earlier[0].event_id, result.event_id)
            continue
        pairing.orphan_results.append(result.event_id)

    for call in calls:
        if call.event_id in pairing.result_for_call:
            continue
        if call.output is not None or call.status in ("success", "failure"):
            pairing.self_contained.add(call.event_id)
        else:
            pairing.unresolved_calls.append(call.event_id)
    return pairing
