"""Reliability detectors (PRD EV-001..EV-004, DB-001..DB-007)."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from itertools import pairwise
from typing import Any

from agentlens.detectors.base import AnalysisContext, DetectorResult, make_finding
from agentlens.rules import Rule
from agentlens.schema.finding import Confidence, EvidenceRef
from agentlens.schema.trace import Event

MAX_CONTEXT_EVIDENCE = 10


def call_signature(event: Event) -> str:
    """Canonical (tool, arguments) key used for repeat detection.

    Text values are lowercased and whitespace-collapsed, and object keys are
    sorted, so near-identical calls compare equal (PRD EV-003). This is the
    full extent of "near-identical": no fuzzy matching beyond it.
    """

    def norm(value: Any) -> Any:
        if isinstance(value, str):
            return re.sub(r"\s+", " ", value.strip().lower())
        if isinstance(value, dict):
            return {str(k): norm(v) for k, v in value.items()}
        if isinstance(value, list):
            return [norm(v) for v in value]
        return value

    args = json.dumps(norm(event.tool_arguments), sort_keys=True, ensure_ascii=False)
    return f"{event.tool_name}\x00{args}"


def _attempt_failed(ctx: AnalysisContext, call: Event) -> bool:
    return ctx.pairing.outcome(call, ctx.by_id) == "attempted"


def _call_groups(ctx: AnalysisContext) -> dict[str, list[Event]]:
    groups: dict[str, list[Event]] = defaultdict(list)
    for event in ctx.events:
        if event.event_type == "tool_call" and event.tool_name:
            groups[call_signature(event)].append(event)
    return groups


def unresolved_tool_calls(
    ctx: AnalysisContext, rule: Rule, params: dict[str, Any]
) -> DetectorResult:
    findings = []
    for call_id in ctx.pairing.unresolved_calls:
        call = ctx.by_id[call_id]
        findings.append(
            make_finding(
                rule,
                observation=f"Tool call '{call.label()}' ({call_id}) has no matching tool_result "
                "and no final status of its own.",
                interpretation="The call may have hung or been cancelled, or the exporter did not "
                "record its result.",
                evidence=[EvidenceRef(event_id=call_id, excerpt=ctx.excerpt(call.tool_arguments))],
                confidence=Confidence(
                    label="high", basis="The absence of a matching result is directly observed."
                ),
                action_status="unknown",
            )
        )
    return DetectorResult(findings)


def orphan_tool_results(ctx: AnalysisContext, rule: Rule, params: dict[str, Any]) -> DetectorResult:
    findings = []
    for result_id in ctx.pairing.orphan_results:
        result = ctx.by_id[result_id]
        findings.append(
            make_finding(
                rule,
                observation=f"Tool result '{result.label()}' ({result_id}) matches no earlier tool call.",
                interpretation="The corresponding call is probably missing from the export.",
                evidence=[EvidenceRef(event_id=result_id, excerpt=ctx.excerpt(result.output))],
                confidence=Confidence(label="medium", basis="Pairing found no candidate call."),
            )
        )
    return DetectorResult(findings)


def retry_observed(ctx: AnalysisContext, rule: Rule, params: dict[str, Any]) -> DetectorResult:
    loop_threshold = int(ctx.settings.get("loop_threshold", 3))
    findings = []
    for calls in _call_groups(ctx).values():
        if len(calls) < 2 or len(calls) >= loop_threshold:
            continue  # single calls are not retries; long runs are reported as loops
        retries = [
            (previous, current)
            for previous, current in pairwise(calls)
            if _attempt_failed(ctx, previous)
        ]
        if not retries:
            continue
        first_failed, retry = retries[0]
        final = ctx.pairing.outcome(calls[-1], ctx.by_id)
        findings.append(
            make_finding(
                rule,
                observation=f"'{retry.label()}' was called again ({retry.event_id}) with the same "
                f"arguments after attempt {first_failed.event_id} failed. "
                f"Final attempt outcome: {final}.",
                interpretation="This looks like an intentional retry, which is usually expected behavior.",
                evidence=[
                    EvidenceRef(event_id=first_failed.event_id, role="context"),
                    EvidenceRef(event_id=retry.event_id),
                ],
                confidence=Confidence(
                    label="high", basis="Identical calls and the failure are observed."
                ),
                action_status=final,
            )
        )
    return DetectorResult(findings)


def possible_loop(ctx: AnalysisContext, rule: Rule, params: dict[str, Any]) -> DetectorResult:
    threshold = int(params["min_repeats"])
    findings = []
    for calls in _call_groups(ctx).values():
        if len(calls) < threshold:
            continue
        final = ctx.pairing.outcome(calls[-1], ctx.by_id)
        failures = sum(1 for c in calls if _attempt_failed(ctx, c))
        recovered = " The last attempt succeeded." if final == "completed" else ""
        findings.append(
            make_finding(
                rule,
                observation=f"'{calls[0].label()}' was called {len(calls)} times with identical "
                f"(normalized) arguments; {failures} of those attempts failed.{recovered}",
                interpretation="The agent may be stuck repeating the same action instead of "
                "changing its approach.",
                evidence=[
                    EvidenceRef(
                        event_id=c.event_id,
                        excerpt=ctx.excerpt(c.tool_arguments) if i == 0 else None,
                    )
                    for i, c in enumerate(calls[:MAX_CONTEXT_EVIDENCE])
                ],
                confidence=Confidence(
                    label="medium",
                    basis=f"Repetition count ({len(calls)}) is observed; whether it was intended is not.",
                ),
                action_status=final,
            )
        )
    return DetectorResult(findings)


def earliest_failure(ctx: AnalysisContext, rule: Rule, params: dict[str, Any]) -> DetectorResult:
    failures = [e for e in ctx.events if e.status == "failure" or e.event_type == "error"]
    if not failures:
        return DetectorResult()
    first, later = failures[0], failures[1:]
    finals = [e for e in ctx.events if e.event_type == "final"]
    recovered = bool(finals) and finals[-1].status == "success"
    detail = first.output if first.output is not None else first.attributes.get("error")
    observation = (
        f"The earliest failure is {first.event_id} ('{first.label()}', type {first.event_type})."
    )
    if later:
        observation += f" {len(later)} later event(s) also failed."
    return DetectorResult(
        [
            make_finding(
                rule,
                severity="low" if recovered else None,
                observation=observation,
                interpretation=(
                    "The run reported success afterwards, so it appears to have recovered."
                    if recovered
                    else "Later failures may be downstream symptoms of this one; that is not established."
                ),
                evidence=[
                    EvidenceRef(event_id=first.event_id, excerpt=ctx.excerpt(detail)),
                    *[
                        EvidenceRef(event_id=e.event_id, role="context")
                        for e in later[:MAX_CONTEXT_EVIDENCE]
                    ],
                ],
                counter_evidence=[EvidenceRef(event_id=finals[-1].event_id, role="contradicting")]
                if recovered
                else [],
                confidence=Confidence(
                    label="high",
                    basis="That this is the earliest failure is observed; causation of later ones is not.",
                ),
            )
        ]
    )


def incomplete_trace(ctx: AnalysisContext, rule: Rule, params: dict[str, Any]) -> DetectorResult:
    if not ctx.events:
        return DetectorResult(
            [
                make_finding(
                    rule,
                    observation="The trace contains no events.",
                    interpretation="Nothing can be concluded about this run.",
                    evidence=[],
                    evidence_unavailable_reason="There are no events to cite.",
                    evidence_status="inconclusive",
                    confidence=Confidence(label="high", basis="The event list is empty."),
                )
            ]
        )
    pending = [e for e in ctx.events if e.status == "pending"]
    if not pending:
        return DetectorResult()
    return DetectorResult(
        [
            make_finding(
                rule,
                observation=f"{len(pending)} event(s) are still marked pending.",
                interpretation="The run may not have finished when the trace was exported.",
                evidence=[EvidenceRef(event_id=e.event_id) for e in pending[:MAX_CONTEXT_EVIDENCE]],
                evidence_status="inconclusive",
                confidence=Confidence(
                    label="medium", basis="Pending status is observed; its cause is not."
                ),
            )
        ]
    )
