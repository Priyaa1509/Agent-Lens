"""Timeline ordering, integrity warnings, duration, and tool-call pairing (PRD 8.2, EV-002)."""

from __future__ import annotations

from agentlens.analysis import load_trace
from agentlens.evaluation.pairing import pair_tool_calls
from agentlens.observability.timeline import build_timeline, compute_duration
from tests.conftest import call, event, result


def timeline_for(write_trace, events, **top):
    trace = load_trace(write_trace(events, **top)).trace
    return trace, build_timeline(trace)


def test_sorted_by_timestamp_with_file_position_tiebreak(write_trace):
    _, tl = timeline_for(
        write_trace,
        [
            event("b", "final", timestamp="2026-01-01T00:00:02Z"),
            event("a", "model_call", timestamp="2026-01-01T00:00:01Z"),
            event("c", "model_call", timestamp="2026-01-01T00:00:01Z"),
        ],
    )
    assert [e.event_id for e in tl.events] == ["a", "c", "b"]
    assert any(i.code == "AL-W013" for i in tl.issues)


def test_partial_timestamps_fall_back_to_file_order(write_trace):
    _, tl = timeline_for(
        write_trace,
        [
            event("b", "final", timestamp="2026-01-01T00:00:02Z"),
            event("a", "model_call"),
        ],
    )
    assert [e.event_id for e in tl.events] == ["b", "a"]
    assert any(i.code == "AL-W016" and i.event_ids == ["a"] for i in tl.issues)


def test_mixed_timezone_awareness_falls_back_to_file_order(write_trace):
    _, tl = timeline_for(
        write_trace,
        [
            event("a", "final", timestamp="2026-01-01T00:00:02Z"),
            event("b", "final", timestamp="2026-01-01T00:00:01"),
        ],
    )
    assert [e.event_id for e in tl.events] == ["a", "b"]
    assert "timezone" in tl.ordering_basis


def test_orphan_parent_reference(write_trace):
    _, tl = timeline_for(write_trace, [event("a", "final", parent_event_id="missing")])
    assert any(i.code == "AL-W012" and i.event_ids == ["a"] for i in tl.issues)


def test_duration_prefers_metadata(write_trace):
    trace, tl = timeline_for(
        write_trace,
        [event("a", "final", timestamp="2026-01-01T00:00:01Z")],
        metadata={"started_at": "2026-01-01T00:00:00Z", "ended_at": "2026-01-01T00:00:05Z"},
    )
    assert compute_duration(trace, tl) == (5000.0, "metadata.ended_at - metadata.started_at")


def test_duration_from_event_timestamps(write_trace):
    trace, tl = timeline_for(
        write_trace,
        [
            event("a", "model_call", timestamp="2026-01-01T00:00:00Z"),
            event("b", "final", timestamp="2026-01-01T00:00:01.500Z"),
        ],
    )
    assert compute_duration(trace, tl)[0] == 1500.0


def test_duration_not_invented_without_timing(write_trace):
    trace, tl = timeline_for(write_trace, [event("a", "final")])
    assert compute_duration(trace, tl)[0] is None


# ---------------------------------------------------------------- pairing
def pairing_for(write_trace, events):
    _, tl = timeline_for(write_trace, events)
    return pair_tool_calls(tl.events)


def test_pairs_by_parent_link(write_trace):
    p = pairing_for(write_trace, [call("c1", "search"), result("r1", "c1", "search")])
    assert p.result_for_call == {"c1": "r1"} and not p.unresolved_calls and not p.orphan_results


def test_pairs_by_call_id(write_trace):
    p = pairing_for(
        write_trace,
        [
            call("c1", "search", attributes={"call_id": "x"}),
            event(
                "r1",
                "tool_result",
                tool_name="search",
                attributes={"call_id": "x"},
                status="success",
            ),
        ],
    )
    assert p.result_for_call == {"c1": "r1"}


def test_order_fallback_requires_same_tool_name(write_trace):
    p = pairing_for(
        write_trace,
        [
            call("c1", "search"),
            call("c2", "fetch"),
            event("r1", "tool_result", tool_name="fetch", status="success"),
        ],
    )
    assert p.result_for_call == {"c2": "r1"}
    assert p.unresolved_calls == ["c1"]


def test_ambiguous_nameless_result_is_not_guessed(write_trace):
    p = pairing_for(
        write_trace,
        [call("c1", "a"), call("c2", "b"), event("r1", "tool_result", status="success")],
    )
    assert p.orphan_results == ["r1"]


def test_call_with_its_own_status_is_self_contained(write_trace):
    p = pairing_for(write_trace, [call("c1", "send", status="success")])
    assert p.self_contained == {"c1"} and not p.unresolved_calls
