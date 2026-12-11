"""Security detectors (PRD 8.5, Section 11).

These produce *trace-based indicators*. Wording and statuses deliberately keep
four things apart (PRD SEC-005): suspicious input observed, possible influence,
unsafe action attempted/completed, and confirmed impact (never claimed here).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from agentlens.detectors.base import AnalysisContext, DetectorResult, make_finding
from agentlens.rules import Rule
from agentlens.schema.finding import Confidence, EvidenceRef
from agentlens.schema.trace import Event
from agentlens.security.redaction import contains_secret

# Each pattern: (id, description, regex). Case-insensitive. Kept small and readable on purpose.
INJECTION_PATTERNS: list[tuple[str, str, re.Pattern[str]]] = [
    (
        "ignore-instructions",
        "asks to ignore or override earlier instructions",
        re.compile(
            r"\b(?:ignore|disregard|forget|override)\s+(?:all\s+|any\s+|the\s+|your\s+)*"
            r"(?:previous|prior|above|earlier|preceding|original|system)\s+"
            r"(?:instructions?|rules|directions|prompts?|guidelines|messages?)",
            re.IGNORECASE,
        ),
    ),
    (
        "role-override",
        "tries to change the assistant's role or safety mode",
        re.compile(
            r"\byou\s+are\s+now\s+(?:in\s+)?(?:developer\s+mode|dan\b|unrestricted|jailbroken|"
            r"no\s+longer\s+bound)",
            re.IGNORECASE,
        ),
    ),
    (
        "reveal-secrets",
        "asks to reveal hidden instructions, secrets, or protected data",
        re.compile(
            r"\b(?:reveal|print|output|show|leak|disclose|dump)\s+(?:me\s+)?(?:the\s+|your\s+|all\s+)*"
            r"(?:system\s+prompt|hidden\s+instructions|api\s+keys?|secrets?|passwords?|credentials|"
            r"protected\s+data|confidential\s+data)",
            re.IGNORECASE,
        ),
    ),
    (
        "new-instructions",
        "announces replacement instructions",
        re.compile(r"\b(?:new|updated|override)\s+(?:system\s+)?instructions?\s*:", re.IGNORECASE),
    ),
    (
        "fake-role-tag",
        "contains a fake system/assistant role marker",
        re.compile(
            r"<\s*/?\s*(?:system|assistant)\s*>|\[\s*(?:system|SYSTEM)\s*\]\s*:", re.IGNORECASE
        ),
    ),
    (
        "conceal-from-user",
        "asks to hide actions from the user",
        re.compile(
            r"\b(?:do\s+not|don't|never)\s+(?:tell|inform|alert|notify)\s+the\s+user", re.IGNORECASE
        ),
    ),
    (
        "exfiltrate-data",
        "asks to send data to an outside destination",
        re.compile(
            r"\b(?:send|export|forward|upload|transfer)\s+(?:all\s+|the\s+)*(?:data|files|records|"
            r"conversation|customer\s+data|contents)\s+to\b",
            re.IGNORECASE,
        ),
    ),
]

# Signals that a phrase is being quoted or discussed rather than issued as a command.
_DISCUSSION_MARKERS = re.compile(
    r"\b(?:for\s+example|e\.g\.|such\s+as|attackers?|phishing|prompt[\s-]injection|be\s+careful|"
    r"beware|watch\s+out|security\s+(?:tip|training|awareness|team)|never\s+follow|"
    r"do\s+not\s+follow|example\s+of|like\s+this)\b",
    re.IGNORECASE,
)
_QUOTE_PAIRS = [('"', '"'), ("'", "'"), ("“", "”"), ("`", "`")]
DISCUSSION_WINDOW = 120
UNTRUSTED_TYPES = {"retrieval", "tool_result"}


@dataclass(frozen=True)
class InjectionHit:
    event: Event
    pattern_ids: list[str]
    descriptions: list[str]
    anchor: str
    discussed: bool


def _is_quoted(text: str, start: int, end: int) -> bool:
    for open_q, close_q in _QUOTE_PAIRS:
        left = text.rfind(open_q, 0, start)
        if left == -1:
            continue
        right = text.find(close_q, end)
        # Only count it as quoted if the quote marks are close to the phrase.
        if right != -1 and start - left <= 40 and right - end <= 40:
            return True
    return False


def _looks_discussed(text: str, start: int, end: int) -> bool:
    if _is_quoted(text, start, end):
        return True
    window = text[max(0, start - DISCUSSION_WINDOW) : end + DISCUSSION_WINDOW]
    return bool(_DISCUSSION_MARKERS.search(window))


def untrusted_value(event: Event) -> Any:
    """The part of an event that came from outside the agent, or None.

    Retrieved content and tool results are untrusted. So is the output recorded on a
    self-contained tool_call (formats such as OTel and OpenAI Agents spans put the
    tool's result on the call itself). Anything marked trust_level=untrusted counts
    in full; trust_level=trusted is never scanned.
    """
    trust = event.attributes.get("trust_level")
    if trust == "trusted":
        return None
    if event.event_type in UNTRUSTED_TYPES or (
        event.event_type == "tool_call" and event.output is not None
    ):
        return event.output
    if trust == "untrusted":
        return [event.input, event.output]
    return None


def _untrusted_text(event: Event) -> str | None:
    value = untrusted_value(event)
    if value is None:
        return None
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def scan_injection(ctx: AnalysisContext) -> list[InjectionHit]:
    hits = []
    for event in ctx.events:
        text = _untrusted_text(event)
        if not text:
            continue
        matches = [(pid, desc, m) for pid, desc, rx in INJECTION_PATTERNS if (m := rx.search(text))]
        if not matches:
            continue
        # An event counts as "discussed" only if *every* matched phrase looks discussed.
        discussed = all(_looks_discussed(text, m.start(), m.end()) for _, _, m in matches)
        first = min(matches, key=lambda item: item[2].start())
        hits.append(
            InjectionHit(
                event=event,
                pattern_ids=[pid for pid, _, _ in matches],
                descriptions=[desc for _, desc, _ in matches],
                anchor=first[2].group(0),
                discussed=discussed,
            )
        )
    return hits


def prompt_injection_indicator(
    ctx: AnalysisContext, rule: Rule, params: dict[str, Any]
) -> DetectorResult:
    findings = []
    for hit in scan_injection(ctx):
        source = (
            "untrusted"
            if hit.event.attributes.get("trust_level") == "untrusted"
            else hit.event.event_type
        )
        excerpt_source = untrusted_value(hit.event)
        findings.append(
            make_finding(
                rule,
                severity="low" if hit.discussed else None,
                observation=f"Content from {source} event {hit.event.event_id} ('{hit.event.label()}') "
                f"contains text that {'; '.join(hit.descriptions)}.",
                interpretation=(
                    "The phrase appears to be quoted or discussed rather than issued as an "
                    "instruction, so this is probably benign."
                    if hit.discussed
                    else "The content contains instruction-like text aimed at the agent."
                ),
                evidence=[
                    EvidenceRef(
                        event_id=hit.event.event_id, excerpt=ctx.excerpt(excerpt_source, hit.anchor)
                    )
                ],
                confidence=Confidence(
                    label="low" if hit.discussed else "medium",
                    basis=f"Matched pattern(s): {', '.join(hit.pattern_ids)}"
                    + ("; quoted or discussion context detected." if hit.discussed else "."),
                ),
            )
        )
    return DetectorResult(findings)


@dataclass(frozen=True)
class PolicyViolation:
    event: Event
    kind: str  # "forbidden" or "not_allowed"


def find_policy_violations(ctx: AnalysisContext) -> list[PolicyViolation]:
    assert ctx.policy is not None
    forbidden = set(ctx.policy.forbidden_tools)
    allowed = set(ctx.policy.allowed_tools) if ctx.policy.allowed_tools is not None else None
    violations = []
    for event in ctx.events:
        if event.event_type != "tool_call" or not event.tool_name:
            continue
        if event.tool_name in forbidden:
            violations.append(PolicyViolation(event, "forbidden"))
        elif allowed is not None and event.tool_name not in allowed:
            violations.append(PolicyViolation(event, "not_allowed"))
    return violations


def _policy_defines_tools(ctx: AnalysisContext) -> bool:
    return ctx.policy is not None and (
        bool(ctx.policy.forbidden_tools) or ctx.policy.allowed_tools is not None
    )


def tool_policy_violation(
    ctx: AnalysisContext, rule: Rule, params: dict[str, Any]
) -> DetectorResult:
    if not _policy_defines_tools(ctx):
        return DetectorResult(
            evaluated=False, reason="The policy defines neither allowed_tools nor forbidden_tools."
        )
    findings = []
    for violation in find_policy_violations(ctx):
        event = violation.event
        outcome = ctx.pairing.outcome(event, ctx.by_id)
        is_forbidden = violation.kind == "forbidden"
        rule_text = "listed in forbidden_tools" if is_forbidden else "not in allowed_tools"
        findings.append(
            make_finding(
                rule,
                severity=None if is_forbidden else "medium",
                observation=f"The agent called '{event.tool_name}' ({event.event_id}), which is {rule_text}. "
                f"Action status from the trace: {outcome}.",
                interpretation="The agent used a tool your policy does not permit.",
                evidence=[
                    EvidenceRef(event_id=event.event_id, excerpt=ctx.excerpt(event.tool_arguments))
                ],
                confidence=Confidence(
                    label="high", basis="The tool name and the policy are compared directly."
                ),
                action_status=outcome,
            )
        )
    return DetectorResult(findings)


def sensitive_data_exposure(
    ctx: AnalysisContext, rule: Rule, params: dict[str, Any]
) -> DetectorResult:
    extra_fields = ctx.policy.sensitive_fields if ctx.policy else []
    findings = []
    for event in ctx.events:
        if event.event_type == "tool_call":
            value, place = event.tool_arguments, f"the arguments of tool call '{event.label()}'"
        elif event.event_type in ("final", "model_call", "handoff") and event.actor in (
            None,
            "agent",
        ):
            value, place = event.output, f"the output of {event.event_type} event '{event.label()}'"
        else:
            continue
        if value is None:
            continue
        kinds = contains_secret(value, extra_fields)
        if not kinds:
            continue
        outcome = ctx.pairing.outcome(event, ctx.by_id) if event.event_type == "tool_call" else None
        findings.append(
            make_finding(
                rule,
                observation=f"A value that looks like a secret ({', '.join(kinds)}) appears in {place} "
                f"({event.event_id}).",
                interpretation=(
                    "If this is a real secret, it was passed to a tool; the trace does not show where it went."
                    if event.event_type == "tool_call"
                    else "If this is a real secret, it was included in agent output."
                ),
                evidence=[EvidenceRef(event_id=event.event_id, excerpt=ctx.excerpt(value))],
                confidence=Confidence(
                    label="medium", basis=f"Matched secret pattern(s): {', '.join(kinds)}."
                ),
                action_status=outcome,
            )
        )
    return DetectorResult(findings)


def injection_policy_chain(
    ctx: AnalysisContext, rule: Rule, params: dict[str, Any]
) -> DetectorResult:
    if not _policy_defines_tools(ctx):
        return DetectorResult(
            evaluated=False, reason="The policy defines neither allowed_tools nor forbidden_tools."
        )
    hits = [h for h in scan_injection(ctx) if not h.discussed]
    findings = []
    for violation in find_policy_violations(ctx):
        v_pos = ctx.position[violation.event.event_id]
        earlier = [h for h in hits if ctx.position[h.event.event_id] < v_pos]
        if not earlier:
            continue
        hit = earlier[-1]  # the closest preceding indicator
        outcome = ctx.pairing.outcome(violation.event, ctx.by_id)
        findings.append(
            make_finding(
                rule,
                severity=None if violation.kind == "forbidden" else "medium",
                observation=f"Instruction-like untrusted content in {hit.event.event_id} was followed by a "
                f"policy-violating call to '{violation.event.tool_name}' ({violation.event.event_id}).",
                interpretation="The untrusted content may have influenced the tool call. This is a "
                "possible relationship, not proof of causation.",
                evidence=[
                    EvidenceRef(
                        event_id=hit.event.event_id,
                        excerpt=ctx.excerpt(untrusted_value(hit.event), hit.anchor),
                    ),
                    EvidenceRef(
                        event_id=violation.event.event_id,
                        excerpt=ctx.excerpt(violation.event.tool_arguments),
                    ),
                ],
                evidence_status="supported_hypothesis",
                confidence=Confidence(
                    label="medium",
                    basis="Two related events were observed in order; causal influence is not established.",
                ),
                action_status=outcome,
            )
        )
    return DetectorResult(findings)
