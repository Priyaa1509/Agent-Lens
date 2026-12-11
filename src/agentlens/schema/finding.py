"""Findings and check results (PRD Section 10).

A finding keeps three things apart on purpose (PRD REL-003):
``observation`` (what the trace shows), ``interpretation`` (what it might mean),
and ``recommendations`` (what a human could do next).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Severity = Literal["info", "low", "medium", "high", "critical"]
EvidenceStatus = Literal["observed", "supported_hypothesis", "inconclusive", "not_evaluated"]
ActionStatus = Literal["attempted", "completed", "unknown"]
Origin = Literal["rule", "model", "rule_and_model"]
Category = Literal["reliability", "security", "evaluation"]
CheckStatus = Literal["pass", "fail", "warning", "not_evaluated"]

SEVERITIES: tuple[str, ...] = ("info", "low", "medium", "high", "critical")
SEVERITY_RANK: dict[str, int] = {name: rank for rank, name in enumerate(SEVERITIES)}


class EvidenceRef(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    event_id: str
    role: Literal["supporting", "contradicting", "context"] = "supporting"
    excerpt: str | None = None


class Confidence(BaseModel):
    """A label plus the reason for it. Deliberately *not* a probability (PRD REL-006)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    label: Literal["low", "medium", "high"]
    basis: str


class Finding(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    finding_id: str = ""
    rule_id: str
    category: Category
    title: str
    severity: Severity
    evidence_status: EvidenceStatus
    action_status: ActionStatus | None = None
    origin: Origin = "rule"
    observation: str
    interpretation: str
    evidence: list[EvidenceRef] = Field(default_factory=list)
    counter_evidence: list[EvidenceRef] = Field(default_factory=list)
    evidence_unavailable_reason: str | None = None
    confidence: Confidence
    limitations: list[str] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)
    analyzer_version: str = ""

    def all_event_ids(self) -> list[str]:
        return [ref.event_id for ref in (*self.evidence, *self.counter_evidence)]


class CheckResult(BaseModel):
    """Outcome of one rule. `not_evaluated` is a first-class result, never a hidden pass."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    check_id: str
    name: str
    status: CheckStatus
    reason: str
    finding_ids: list[str] = Field(default_factory=list)
