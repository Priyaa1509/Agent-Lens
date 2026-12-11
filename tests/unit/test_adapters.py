"""Adapters and automatic format detection."""

from __future__ import annotations

import json
from importlib import resources

import jsonschema
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from agentlens import adapters as adapter_registry
from agentlens import service
from agentlens.adapters import ADAPTERS, detect_format
from agentlens.adapters.base import Adapter, yes
from agentlens.analysis import analyze_bytes, load_trace_bytes
from agentlens.errors import AgentLensError
from agentlens.ingestion.loader import load_raw_bytes
from agentlens.policy import load_policy_text
from agentlens.schemas_export import schema_for

SAMPLES = service.list_samples()
SAMPLE_POLICY = load_policy_text(
    service.get_sample("sample-policy.yaml").decode(), "sample-policy.yaml"
)


def detected(payload, name="t.json"):
    data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    return detect_format(load_raw_bytes(data, name)).adapter.name


def jsonl(records):
    return ("\n".join(json.dumps(r) for r in records) + "\n").encode()


def events_of(payload, name="t.json"):
    data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    return load_trace_bytes(data, name).trace.events


def analyze(payload, name="t.json", policy=None):
    data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    return analyze_bytes(data, name, policy=policy, policy_name="p.yaml" if policy else None)


# ---------------------------------------------------------------- every bundled sample
def test_every_adapter_has_a_sample():
    assert {s["adapter"] for s in SAMPLES} == {a.name for a in ADAPTERS}


@pytest.mark.parametrize("sample", SAMPLES, ids=lambda s: s["adapter"])
def test_sample_is_detected_as_its_own_format(sample):
    content = service.get_sample(sample["file"])
    assert detected(content, sample["file"]) == sample["adapter"]


@pytest.mark.parametrize("sample", SAMPLES, ids=lambda s: s["adapter"])
def test_sample_analyzes_and_report_validates(sample):
    result = analyze_bytes(
        service.get_sample(sample["file"]),
        sample["file"],
        policy=SAMPLE_POLICY,
        policy_name="p.yaml",
    )
    report = json.loads(result.report.model_dump_json())
    jsonschema.validate(report, schema_for("report"))
    detection = report["analysis"]["detection"]
    assert detection["adapter"]["name"] == sample["adapter"] and not detection["forced"]
    assert len(detection["candidates"]) == len(ADAPTERS)
    ids = {e["event_id"] for e in report["timeline"]}
    assert all(eid in ids for f in result.findings for eid in f.all_event_ids())


def test_samples_are_packaged_with_attribution():
    names = {p.name for p in resources.files("agentlens.samples").iterdir()}
    assert {s["file"] for s in SAMPLES} <= names
    assert all(s["provenance"] for s in SAMPLES)


# ---------------------------------------------------------------- detection rules (AgentDebugX test shapes)
@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        ({"messages": [{"role": "user", "content": "hello"}]}, "chat-messages"),
        ({"conversations": [{"from": "human", "value": "hello"}]}, "conversations"),
        ({"events": [{"event_type": "plan", "output": "hello"}]}, "event-list"),
        ({"spans": [{"span_id": "span-1", "type": "tool"}]}, "openai-agents-spans"),
        ([{"role": "user", "content": "hello"}], "chat-messages"),
        ([{"url": "/search", "content": "page"}], "webshop-pages"),
        ({"events": [{"event": "tool_usage_error", "error": "boom"}]}, "crewai-events"),
        (
            {"events": [{"event": "on_chain_start", "run_id": "r1", "name": "planner"}]},
            "langchain-callbacks",
        ),
        (
            {"trace_id": "t", "events": [{"event_type": "tool.call", "agent_name": "search"}]},
            "agentdebugx-trajectory",
        ),
        ({"events": [{"event_type": "tool_call", "tool_name": "x"}]}, "generic-json"),
        ({"resourceSpans": []}, "otlp-json"),
        ({"task_id": "g1", "task": {"Question": "What?"}, "status": "ok"}, "gaia-odr"),
    ],
)
def test_detection_matches_expected_format(payload, expected):
    assert detected(payload) == expected


def test_trajdebug_beats_plain_messages_and_hermes_beats_messages():
    traj = {
        "messages": [{"step": 0, "role": "user", "content": "x"}],
        "metadata": {"dataset": "d", "reward": 1},
    }
    hermes = {
        "id": "h",
        "source": "cli",
        "started_at": 1,
        "message_count": 1,
        "messages": [{"role": "user", "content": "x"}],
    }
    assert detected(traj) == "trajdebug" and detected(hermes) == "hermes"


def test_tie_is_never_guessed(monkeypatch):
    def same(raw):
        return yes(50, "always")

    fake = [
        Adapter("a", "A", "x", "", "agentlens", "", same),
        Adapter("b", "B", "x", "", "agentlens", "", same),
    ]
    monkeypatch.setattr(adapter_registry, "ADAPTERS", fake)
    with pytest.raises(AgentLensError) as excinfo:
        detect_format(load_raw_bytes(b"{}", "t.json"))
    assert excinfo.value.code == "AL-E007" and "a, b" in excinfo.value.what


def test_forced_format_must_match_and_exist():
    raw = load_raw_bytes(json.dumps({"messages": []}).encode(), "t.json")
    assert detect_format(raw, "chat-messages").forced
    with pytest.raises(AgentLensError) as excinfo:
        detect_format(raw, "claude-code")
    assert excinfo.value.code == "AL-E007"
    with pytest.raises(AgentLensError) as excinfo:
        detect_format(raw, "langsmith")
    assert excinfo.value.code == "AL-E031"


json_values = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(max_size=12),
    lambda children: (
        st.lists(children, max_size=4) | st.dictionaries(st.text(max_size=10), children, max_size=4)
    ),
    max_leaves=25,
)


@settings(max_examples=150, deadline=None)
@given(json_values)
def test_detection_and_conversion_never_crash(value):
    """Fuzz: any JSON value either loads through some adapter or raises a project error."""
    try:
        load_trace_bytes(json.dumps(value).encode(), "fuzz.json")
    except AgentLensError:
        pass


@settings(max_examples=80, deadline=None)
@given(
    st.lists(
        st.dictionaries(
            st.sampled_from(
                [
                    "type",
                    "message",
                    "sessionId",
                    "uuid",
                    "payload",
                    "role",
                    "content",
                    "events",
                    "spans",
                    "traceSchema",
                ]
            ),
            json_values,
            max_size=5,
        ),
        min_size=1,
        max_size=5,
    )
)
def test_adapter_shaped_noise_never_crashes(records):
    try:
        load_trace_bytes(jsonl(records), "fuzz.jsonl")
    except AgentLensError:
        pass


# ---------------------------------------------------------------- conversions
def test_openai_tool_calls_are_linked_to_tool_messages():
    res = analyze(
        {
            "messages": [
                {"role": "user", "content": "go"},
                {
                    "role": "assistant",
                    "tool_calls": [
                        {"id": "c1", "function": {"name": "search", "arguments": '{"q": "x"}'}}
                    ],
                },
                {"role": "tool", "tool_call_id": "c1", "content": "result"},
            ]
        }
    )
    call = next(e for e in res.report.timeline if e.event_type == "tool_call")
    assert call.label == "search" and '"q": "x"' in (call.arguments_excerpt or "")
    assert not [f for f in res.findings if f.rule_id in ("RLB-001", "RLB-002")]


def test_claude_code_tool_pair_and_explicit_error():
    records = [
        {
            "type": "assistant",
            "sessionId": "s",
            "uuid": "a1",
            "message": {
                "role": "assistant",
                "content": [
                    {"type": "tool_use", "id": "call-1", "name": "search", "input": {"q": "x"}}
                ],
            },
        },
        {
            "type": "user",
            "sessionId": "s",
            "uuid": "u1",
            "parentUuid": "a1",
            "message": {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": "call-1",
                        "content": "boom",
                        "is_error": True,
                    }
                ],
            },
        },
    ]
    events = events_of(jsonl(records), "s.jsonl")
    assert [e.event_type for e in events] == ["tool_call", "tool_result"]
    assert events[1].tool_name == "search" and events[1].status == "failure"
    assert events[1].parent_event_id == events[0].event_id


def test_hermes_error_heuristic_is_disclosed_not_applied():
    normalized = load_trace_bytes(
        json.dumps(
            {
                "id": "hermes-1",
                "source": "cli",
                "started_at": 1,
                "message_count": 2,
                "messages": [
                    {
                        "role": "assistant",
                        "tool_calls": [
                            {"id": "c1", "function": {"name": "search", "arguments": "{}"}}
                        ],
                    },
                    {"role": "tool", "tool_call_id": "c1", "content": "Error: unavailable"},
                ],
            }
        ).encode(),
        "h.json",
    )
    result_event = normalized.trace.events[-1]
    assert normalized.trace.trace_id == "hermes-1" and result_event.tool_name == "search"
    assert result_event.status is None and result_event.attributes["error_heuristic"] is True
    assert any(i.code == "AL-W021" and "error_heuristic" in i.message for i in normalized.issues)


def test_codex_skips_injected_context_and_parses_arguments():
    normalized = load_trace_bytes(service.get_sample("codex-rollout.jsonl"), "codex-rollout.jsonl")
    events = normalized.trace.events
    assert normalized.trace.trace_id == "codex-session-1"
    assert [e.event_type for e in events] == [
        "user_input",
        "tool_call",
        "tool_result",
        "model_call",
    ]
    assert events[1].tool_arguments == {"cmd": "pwd"}
    assert any("injected context message" in i.message for i in normalized.issues)


def test_langchain_start_and_end_share_a_call():
    res = analyze(
        {
            "events": [
                {"event": "on_tool_start", "run_id": "r1", "name": "calc", "inputs": {"x": 1}},
                {"event": "on_tool_end", "run_id": "r1", "name": "calc", "outputs": "1"},
            ]
        }
    )
    assert not [f for f in res.findings if f.rule_id in ("RLB-001", "RLB-002")]


def test_otlp_status_duration_and_untrusted_tool_output():
    res = analyze_bytes(
        service.get_sample("otlp-genai.json"),
        "otlp.json",
        policy=SAMPLE_POLICY,
        policy_name="p.yaml",
    )
    timeline = {e.event_id: e for e in res.report.timeline}
    assert timeline["a000000000000004"].status == "failure"
    assert timeline["a000000000000003"].duration_ms == pytest.approx(500.0)
    assert {f.rule_id for f in res.findings} >= {"SEC-001", "SEC-002", "SEC-004"}


def test_gaia_never_evaluates_trace_text():
    hostile = (
        "ChatMessage(role=<MessageRole.USER: 'user'>, content=[{'type': 'text', 'text': "
        "__import__('os').system('echo pwned')}], tool_calls=None)"
    )
    events = events_of(
        {"task_id": "g", "task": {"Question": "Q"}, "intermediate_steps": [hostile], "status": "ok"}
    )
    assert events[0].event_type == "user_input"
    assert all(
        "pwned" not in str(e.input) or e.input is None for e in events
    )  # parsed as text, never executed


def test_trajdebug_ground_truth_is_metadata_not_a_finding():
    normalized = load_trace_bytes(service.get_sample("trajdebug-alfworld.json"), "t.json")
    assert normalized.trace.metadata["trajdebug_critical_error_step"] == 3
    assert [e.event_id for e in normalized.trace.events][:2] == ["step0", "step1"]


def test_converted_trace_round_trips_as_generic_json():
    content = service.get_sample("openai-chat-tools.json")
    converted = service.convert(content, "chat.json")
    again = json.dumps(converted).encode()
    assert detected(again) == "generic-json"
    before = analyze_bytes(content, "chat.json", policy=SAMPLE_POLICY, policy_name="p")
    after = analyze_bytes(again, "chat.json", policy=SAMPLE_POLICY, policy_name="p")
    assert [f.finding_id for f in before.findings] == [f.finding_id for f in after.findings]
