"""Policy-based evaluation detectors (PRD EV-005..EV-007)."""

from __future__ import annotations

from typing import Any

from agentlens.detectors.base import AnalysisContext, DetectorResult, make_finding
from agentlens.rules import Rule
from agentlens.schema.finding import Confidence, EvidenceRef
from agentlens.schema.trace import Event


def _first_calls(ctx: AnalysisContext) -> dict[str, Event]:
    first: dict[str, Event] = {}
    for event in ctx.events:
        if event.event_type == "tool_call" and event.tool_name and event.tool_name not in first:
            first[event.tool_name] = event
    return first


def required_tools_called(
    ctx: AnalysisContext, rule: Rule, params: dict[str, Any]
) -> DetectorResult:
    assert ctx.policy is not None  # the engine skips requires_policy rules without a policy
    if not ctx.policy.required_tools:
        return DetectorResult(evaluated=False, reason="The policy defines no required_tools.")
    called = _first_calls(ctx)
    findings = [
        make_finding(
            rule,
            observation=f"Required tool '{tool}' was never called.",
            interpretation="The agent may have skipped a mandatory step.",
            evidence=[],
            evidence_unavailable_reason="The finding is about a missing call, so there is no event to cite.",
            confidence=Confidence(
                label="high", basis="No tool_call with this name exists in the trace."
            ),
        )
        for tool in ctx.policy.required_tools
        if tool not in called
    ]
    return DetectorResult(findings)


def expected_order(ctx: AnalysisContext, rule: Rule, params: dict[str, Any]) -> DetectorResult:
    assert ctx.policy is not None
    order = ctx.policy.expected_order
    if len(order) < 2:
        return DetectorResult(
            evaluated=False, reason="The policy's expected_order lists fewer than 2 tools."
        )
    first = _first_calls(ctx)
    present = [tool for tool in order if tool in first]
    findings = []
    for i, earlier_tool in enumerate(present):
        for later_tool in present[i + 1 :]:
            a, b = first[earlier_tool], first[later_tool]
            if ctx.position[b.event_id] < ctx.position[a.event_id]:
                findings.append(
                    make_finding(
                        rule,
                        observation=f"'{later_tool}' ({b.event_id}) was first called before "
                        f"'{earlier_tool}' ({a.event_id}), but expected_order puts '{earlier_tool}' first.",
                        interpretation="The agent may have skipped or reordered a step in its plan.",
                        evidence=[
                            EvidenceRef(event_id=b.event_id),
                            EvidenceRef(event_id=a.event_id),
                        ],
                        confidence=Confidence(
                            label="high", basis="First-call positions are observed."
                        ),
                    )
                )
    missing = [tool for tool in order if tool not in first]
    reason = f"Not called, so not compared: {', '.join(missing)}." if missing else ""
    return DetectorResult(findings, reason=reason)


def task_correctness(ctx: AnalysisContext, rule: Rule, params: dict[str, Any]) -> DetectorResult:
    return DetectorResult(
        evaluated=False,
        reason="No expected answer or success condition was supplied; correctness is not judged "
        "from the trace alone.",
    )
