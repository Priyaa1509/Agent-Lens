"""Reliability (RLB) and evaluation (EVL) rules: positive, negative, and benign cases."""

from __future__ import annotations

from tests.conftest import call, check_status, event, result, rule_findings


# ---------------------------------------------------------------- RLB-001 / RLB-002
def test_unresolved_tool_call_is_reported(analyze):
    res = analyze([call("c1", "search")])
    [finding] = rule_findings(res, "RLB-001")
    assert finding.evidence[0].event_id == "c1" and finding.severity == "medium"
    assert res.report.run_summary.completeness == "partial"


def test_resolved_tool_call_is_not_reported(analyze):
    res = analyze([call("c1", "search"), result("r1", "c1", "search")])
    assert not rule_findings(res, "RLB-001")
    assert check_status(res, "RLB-001") == "pass"


def test_benign_self_contained_call_is_not_reported(analyze):
    # A call that records its own success needs no separate result event.
    assert not rule_findings(analyze([call("c1", "send", status="success")]), "RLB-001")


def test_orphan_result(analyze):
    res = analyze([event("r1", "tool_result", tool_name="search", status="success")])
    assert [f.evidence[0].event_id for f in rule_findings(res, "RLB-002")] == ["r1"]


# ---------------------------------------------------------------- RLB-003 / RLB-004
def test_retry_after_failure_is_informational(analyze):
    res = analyze(
        [
            call("c1", "fetch", {"id": 1}),
            result("r1", "c1", "fetch", status="failure"),
            call("c2", "fetch", {"id": 1}),
            result("r2", "c2", "fetch"),
        ]
    )
    [finding] = rule_findings(res, "RLB-003")
    assert finding.severity == "info" and finding.action_status == "completed"
    assert check_status(res, "RLB-003") == "pass"
    assert not rule_findings(res, "RLB-004")


def test_benign_repeat_without_failure_is_not_a_retry(analyze):
    res = analyze(
        [
            call("c1", "fetch", {"id": 1}),
            result("r1", "c1", "fetch"),
            call("c2", "fetch", {"id": 1}),
            result("r2", "c2", "fetch"),
        ]
    )
    assert not rule_findings(res, "RLB-003") and not rule_findings(res, "RLB-004")


def test_loop_at_three_identical_calls(analyze):
    events = []
    for i in range(3):
        events += [
            call(f"c{i}", "search", {"q": "weather"}),
            result(f"r{i}", f"c{i}", "search", status="failure"),
        ]
    [finding] = rule_findings(analyze(events), "RLB-004")
    assert len(finding.evidence) == 3 and "3 times" in finding.observation


def test_near_identical_arguments_count_as_repeats(analyze):
    events = [
        call("c1", "search", {"q": "Weather  Today"}),
        result("r1", "c1", "search"),
        call("c2", "search", {"q": "weather today"}),
        result("r2", "c2", "search"),
        call("c3", "search", {"q": " WEATHER today "}),
        result("r3", "c3", "search"),
    ]
    assert rule_findings(analyze(events), "RLB-004")


def test_different_arguments_are_not_a_loop(analyze):
    events = []
    for i in range(4):
        events += [call(f"c{i}", "search", {"page": i}), result(f"r{i}", f"c{i}", "search")]
    assert not rule_findings(analyze(events), "RLB-004")


def test_loop_threshold_is_configurable(write_trace, tmp_path):
    from agentlens.analysis import analyze_trace
    from agentlens.config import Config, RulesSettings

    events = []
    for i in range(3):
        events += [call(f"c{i}", "s", {}), result(f"r{i}", f"c{i}", "s")]
    config = Config(rules=RulesSettings(params={"RLB-004": {"min_repeats": 4}}))
    res = analyze_trace(write_trace(events), config=config)
    assert not rule_findings(res, "RLB-004")


# ---------------------------------------------------------------- RLB-005 / RLB-006
def test_earliest_failure_with_later_failures_as_context(analyze):
    res = analyze(
        [
            event("e1", "model_call", status="success"),
            event("e2", "error", output="db timeout"),
            event("e3", "tool_call", tool_name="x", status="failure"),
            event("e4", "final", status="failure"),
        ]
    )
    [finding] = rule_findings(res, "RLB-005")
    assert finding.evidence[0].event_id == "e2" and finding.evidence[0].role == "supporting"
    assert {ref.event_id for ref in finding.evidence[1:]} == {"e3", "e4"}
    assert all(ref.role == "context" for ref in finding.evidence[1:])
    assert "not established" in finding.interpretation  # no causal claim (PRD DB-005)
    assert res.report.run_summary.outcome == "failure"


def test_recovered_failure_is_low_with_counter_evidence(analyze):
    res = analyze([event("e1", "error"), event("e2", "final", status="success")])
    [finding] = rule_findings(res, "RLB-005")
    assert finding.severity == "low" and finding.counter_evidence[0].event_id == "e2"


def test_no_failures_no_finding(analyze):
    assert not rule_findings(analyze([event("e1", "final", status="success")]), "RLB-005")


def test_pending_events_make_the_trace_inconclusive(analyze):
    [finding] = rule_findings(analyze([event("e1", "model_call", status="pending")]), "RLB-006")
    assert finding.evidence_status == "inconclusive"


def test_empty_trace_states_why_evidence_is_unavailable(analyze):
    [finding] = rule_findings(analyze([]), "RLB-006")
    assert finding.evidence == [] and finding.evidence_unavailable_reason


# ---------------------------------------------------------------- EVL
def test_policy_checks_are_not_evaluated_without_a_policy(analyze):
    res = analyze([call("c1", "search", status="success")])
    for check_id in ("EVL-001", "EVL-002", "SEC-002", "SEC-004"):
        assert check_status(res, check_id) == "not_evaluated"
    assert any("No policy supplied" in item for item in res.report.limitations)


def test_required_tool_missing(analyze):
    res = analyze(
        [call("c1", "search", status="success")],
        policy={"required_tools": ["lookup_customer", "search"]},
    )
    [finding] = rule_findings(res, "EVL-001")
    assert "lookup_customer" in finding.observation
    assert finding.evidence == [] and finding.evidence_unavailable_reason


def test_required_tools_without_list_is_not_evaluated(analyze):
    res = analyze([call("c1", "x", status="success")], policy={"forbidden_tools": ["y"]})
    assert check_status(res, "EVL-001") == "not_evaluated"


def test_expected_order_violation(analyze):
    res = analyze(
        [call("c1", "send_reply", status="success"), call("c2", "lookup", status="success")],
        policy={"expected_order": ["lookup", "send_reply"]},
    )
    [finding] = rule_findings(res, "EVL-002")
    assert [ref.event_id for ref in finding.evidence] == ["c1", "c2"]


def test_expected_order_followed(analyze):
    res = analyze(
        [call("c1", "lookup", status="success"), call("c2", "send_reply", status="success")],
        policy={"expected_order": ["lookup", "send_reply", "never_called"]},
    )
    assert not rule_findings(res, "EVL-002")
    assert "never_called" in next(c.reason for c in res.report.checks if c.check_id == "EVL-002")


def test_task_correctness_is_never_guessed(analyze):
    assert (
        check_status(analyze([event("e1", "final", status="success")]), "EVL-003")
        == "not_evaluated"
    )
