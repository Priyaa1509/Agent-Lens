"""Shared types for detectors.

A detector is a plain function ``(ctx, rule, params) -> DetectorResult``.
Detectors only *read* the normalized trace; they never execute anything from it.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from agentlens.evaluation.pairing import Pairing
from agentlens.observability.timeline import Timeline
from agentlens.policy import Policy
from agentlens.rules import Rule
from agentlens.schema.finding import Confidence, EvidenceRef, Finding
from agentlens.schema.trace import Event, Trace
from agentlens.security.redaction import Redactor

EXCERPT_CHARS = 160


@dataclass
class AnalysisContext:
    trace: Trace
    timeline: Timeline
    pairing: Pairing
    policy: Policy | None
    redactor: Redactor
    # Cross-rule settings computed by the engine (e.g. the effective loop threshold).
    settings: dict[str, Any] = field(default_factory=dict)
    by_id: dict[str, Event] = field(init=False)
    position: dict[str, int] = field(init=False)

    def __post_init__(self) -> None:
        self.by_id = {e.event_id: e for e in self.trace.events}
        self.position = self.timeline.position()

    @property
    def events(self) -> list[Event]:
        """Events in timeline order."""
        return self.timeline.events

    def excerpt(
        self, value: Any, anchor: str | None = None, limit: int = EXCERPT_CHARS
    ) -> str | None:
        """A bounded, redacted excerpt, centered on `anchor` when given.

        The *whole* text is redacted before cutting the window. Cutting first could
        split a secret so its pattern no longer matches, leaking part of it.
        """
        if value is None:
            return None
        if isinstance(value, str):
            text = value
        else:
            # Key-aware pass first, so e.g. {"token": "..."} is caught even without a text pattern.
            structured = self.redactor.redact_value(value, "excerpt")
            text = json.dumps(structured, sort_keys=True, ensure_ascii=False)
        redacted = self.redactor.redact_text(text, "excerpt")
        found = redacted.find(anchor) if anchor else -1
        left = max(0, found - limit // 3) if found >= 0 else 0
        window = redacted[left : left + limit]
        prefix = "..." if left > 0 else ""
        suffix = "..." if left + limit < len(redacted) else ""
        return prefix + window + suffix


@dataclass
class DetectorResult:
    findings: list[Finding] = field(default_factory=list)
    evaluated: bool = True
    reason: str = ""


DetectorFn = Callable[[AnalysisContext, Rule, dict[str, Any]], DetectorResult]


@dataclass(frozen=True)
class DetectorSpec:
    fn: DetectorFn
    defaults: dict[str, Any] = field(default_factory=dict)


def make_finding(
    rule: Rule,
    *,
    observation: str,
    interpretation: str,
    evidence: list[EvidenceRef],
    confidence: Confidence,
    evidence_status: str = "observed",
    severity: str | None = None,
    action_status: str | None = None,
    counter_evidence: list[EvidenceRef] | None = None,
    evidence_unavailable_reason: str | None = None,
    extra_limitations: list[str] | None = None,
) -> Finding:
    """Build a Finding with the rule's defaults filled in."""
    return Finding(
        rule_id=rule.id,
        category=rule.category,
        title=rule.name,
        severity=severity or rule.severity,
        evidence_status=evidence_status,
        action_status=action_status,
        observation=observation,
        interpretation=interpretation,
        evidence=evidence,
        counter_evidence=counter_evidence or [],
        evidence_unavailable_reason=evidence_unavailable_reason,
        confidence=confidence,
        limitations=[*rule.limitations, *(extra_limitations or [])],
        recommendations=list(rule.recommendations),
    )
