"""Loading, format detection, and normalization (PRD 8.1)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from agentlens.errors import AgentLensError
from agentlens.ingestion.loader import Limits, load_raw
from agentlens.ingestion.normalize import normalize_generic
from agentlens.ingestion.sniff import detect_format


def load(path: Path, limits: Limits | None = None):
    raw = load_raw(path, limits)
    return detect_format(raw).normalize(raw)


def codes(normalized) -> list[str]:
    return [issue.code for issue in normalized.issues]


def error_code(excinfo: pytest.ExceptionInfo[AgentLensError]) -> str:
    return excinfo.value.code


# ---------------------------------------------------------------- loading
def test_loads_generic_json(write_trace):
    path = write_trace([{"event_id": "e1", "event_type": "model_call"}])
    normalized = load(path)
    assert normalized.trace.source.format == "generic-json"
    assert normalized.trace.events[0].event_id == "e1"


def test_loads_jsonl_with_blank_lines(tmp_path):
    path = tmp_path / "run.jsonl"
    path.write_text(
        '{"event_id": "a", "event_type": "tool_call", "tool_name": "x"}\n\n'
        '{"event_id": "b", "event_type": "final"}\n',
        encoding="utf-8",
    )
    normalized = load(path)
    assert normalized.trace.source.format == "generic-jsonl"
    assert [e.event_id for e in normalized.trace.events] == ["a", "b"]
    assert normalized.trace.trace_id == "run"  # from the file name, with a warning
    assert "AL-W015" in codes(normalized)


def test_jsonl_detected_without_extension(tmp_path):
    path = tmp_path / "run.log"
    path.write_text(
        '{"event_id": "a", "event_type": "final"}\n{"event_id": "b", "event_type": "final"}\n',
        encoding="utf-8",
    )
    assert load(path).trace.source.format == "generic-jsonl"


def test_utf8_bom_is_tolerated(tmp_path):
    path = tmp_path / "bom.json"
    path.write_bytes(b"\xef\xbb\xbf" + json.dumps({"events": []}).encode())
    assert load(path).trace.events == []


def test_top_level_list_of_events(tmp_path):
    path = tmp_path / "list.json"
    path.write_text(json.dumps([{"event_id": "a", "event_type": "final"}]), encoding="utf-8")
    assert load(path).trace.events[0].event_type == "final"


@pytest.mark.parametrize(
    ("content", "code", "where_fragment"),
    [
        (b"", "AL-E001", "bom"),
        (b'{"events": [', "AL-E001", "line 1"),
        (b'{"events": [}\n', "AL-E001", "column"),
        (b'{"events": [{"x": NaN}]}', "AL-E001", ""),
        (b"\xff\xfe\x00bad", "AL-E009", "byte offset"),
    ],
)
def test_bad_files_give_located_errors(tmp_path, content, code, where_fragment):
    path = tmp_path / "bom.json"
    path.write_bytes(content)
    with pytest.raises(AgentLensError) as excinfo:
        load_raw(path)
    assert error_code(excinfo) == code
    assert where_fragment in excinfo.value.where


def test_jsonl_error_reports_the_real_line(tmp_path):
    path = tmp_path / "run.jsonl"
    path.write_text('{"event_type": "final"}\n{"event_type": "final"}\n{oops}\n', encoding="utf-8")
    with pytest.raises(AgentLensError) as excinfo:
        load_raw(path)
    assert excinfo.value.code == "AL-E001"
    assert "line 3" in excinfo.value.where


def test_missing_file(tmp_path):
    with pytest.raises(AgentLensError) as excinfo:
        load_raw(tmp_path / "nope.json")
    assert excinfo.value.code == "AL-E002"


def test_size_limit_checked_before_reading(tmp_path):
    path = tmp_path / "big.json"
    path.write_text(json.dumps({"events": [], "pad": "x" * 2000}), encoding="utf-8")
    with pytest.raises(AgentLensError) as excinfo:
        load_raw(path, Limits(max_file_bytes=1000))
    assert excinfo.value.code == "AL-E003"


def test_event_count_limit(write_trace):
    path = write_trace([{"event_type": "final"}] * 5)
    with pytest.raises(AgentLensError) as excinfo:
        load_raw(path, Limits(max_events=3))
    assert excinfo.value.code == "AL-E004"


def test_field_length_limit(write_trace):
    path = write_trace([{"event_type": "final", "output": "x" * 50}])
    with pytest.raises(AgentLensError) as excinfo:
        load_raw(path, Limits(max_field_chars=20))  # field names are shorter than 20
    assert excinfo.value.code == "AL-E005"
    assert "output" in excinfo.value.where


def test_nesting_limit(tmp_path):
    nested: object = "leaf"
    for _ in range(20):
        nested = {"a": nested}
    path = tmp_path / "deep.json"
    path.write_text(
        json.dumps({"events": [{"event_type": "final", "attributes": nested}]}), encoding="utf-8"
    )
    with pytest.raises(AgentLensError) as excinfo:
        load_raw(path, Limits(max_depth=10))
    assert excinfo.value.code == "AL-E006"


@settings(max_examples=60, deadline=None)
@given(st.binary(max_size=200))
def test_arbitrary_bytes_never_crash(tmp_path_factory, data):
    """Fuzz: any input either loads or raises a project error, never an unhandled exception."""
    path = tmp_path_factory.mktemp("fuzz") / "f.json"
    path.write_bytes(data)
    try:
        load(path)
    except AgentLensError:
        pass


# ---------------------------------------------------------------- detection
def test_unrecognized_format_lists_every_format_tried(tmp_path):
    path = tmp_path / "other.json"
    path.write_text(json.dumps({"something": "else"}), encoding="utf-8")
    with pytest.raises(AgentLensError) as excinfo:
        load(path)
    assert excinfo.value.code == "AL-E007"
    assert "generic-json:" in excinfo.value.what and "generic-jsonl:" in excinfo.value.what


def test_forced_format_that_does_not_match(write_trace):
    raw = load_raw(write_trace([]))
    with pytest.raises(AgentLensError) as excinfo:
        detect_format(raw, "generic-jsonl")
    assert excinfo.value.code == "AL-E007"


def test_unknown_forced_format_name(write_trace):
    raw = load_raw(write_trace([]))
    with pytest.raises(AgentLensError) as excinfo:
        detect_format(raw, "langsmith")
    assert excinfo.value.code == "AL-E031"


# ---------------------------------------------------------------- normalization
def test_missing_event_type_is_an_error(write_trace):
    with pytest.raises(AgentLensError) as excinfo:
        load(write_trace([{"event_id": "e1"}]))
    assert excinfo.value.code == "AL-E008"
    assert "events[0]" in excinfo.value.where


def test_event_must_be_an_object(write_trace):
    with pytest.raises(AgentLensError) as excinfo:
        normalize_generic(load_raw(write_trace(["just text"])), "generic-json")
    assert excinfo.value.code == "AL-E008"


def test_unsupported_schema_version(write_trace):
    path = write_trace([], schema_version="2.0")
    with pytest.raises(AgentLensError) as excinfo:
        load(path)
    assert excinfo.value.code == "AL-E008"


def test_missing_values_stay_missing(write_trace):
    ev = load(
        write_trace([{"event_id": "e1", "event_type": "tool_call", "tool_name": "x"}])
    ).trace.events[0]
    assert (
        ev.timestamp is None and ev.status is None and ev.duration_ms is None and ev.actor is None
    )


def test_generated_ids_are_deterministic_and_disclosed(write_trace):
    normalized = load(write_trace([{"event_type": "final"}, {"event_type": "final"}]))
    assert [e.event_id for e in normalized.trace.events] == ["gen-0001", "gen-0002"]
    assert "AL-W015" in codes(normalized)


def test_duplicate_ids_are_renamed_and_disclosed(write_trace):
    normalized = load(
        write_trace(
            [{"event_id": "a", "event_type": "final"}, {"event_id": "a", "event_type": "final"}]
        )
    )
    second = normalized.trace.events[1]
    assert second.event_id == "a~2"
    assert second.attributes["original_event_id"] == "a"
    assert "AL-W011" in codes(normalized)


def test_unknown_fields_are_preserved_not_dropped(write_trace):
    normalized = load(
        write_trace([{"event_id": "a", "event_type": "final", "model": "m-1", "tokens": 12}])
    )
    ev = normalized.trace.events[0]
    assert ev.attributes["model"] == "m-1" and ev.attributes["tokens"] == 12
    unmapped = [i for i in normalized.issues if i.code == "AL-W014"]
    assert {i.field for i in unmapped} == {"model", "tokens"}


def test_unknown_enum_values_become_unknown_and_keep_the_original(write_trace):
    normalized = load(
        write_trace([{"event_id": "a", "event_type": "thinking", "status": "ok", "actor": "robot"}])
    )
    ev = normalized.trace.events[0]
    assert (ev.event_type, ev.status, ev.actor) == ("unknown", "unknown", "unknown")
    assert ev.attributes["original_event_type"] == "thinking"
    assert ev.attributes["original_status"] == "ok"
    assert codes(normalized).count("AL-W017") == 3


def test_numeric_timestamps_are_not_guessed(write_trace):
    normalized = load(
        write_trace([{"event_id": "a", "event_type": "final", "timestamp": 1765447200}])
    )
    ev = normalized.trace.events[0]
    assert ev.timestamp is None and ev.attributes["invalid_timestamp"] == 1765447200
    assert "AL-W010" in codes(normalized)


def test_wrongly_typed_optional_fields_are_moved_aside(write_trace):
    normalized = load(
        write_trace(
            [{"event_id": "a", "event_type": "tool_call", "tool_name": 5, "duration_ms": "fast"}]
        )
    )
    ev = normalized.trace.events[0]
    assert ev.tool_name is None and ev.duration_ms is None
    assert (
        ev.attributes["invalid_tool_name"] == 5 and ev.attributes["invalid_duration_ms"] == "fast"
    )
    assert "AL-W019" in codes(normalized) and "AL-W020" in codes(normalized)
