"""The report contract. Its JSON Schema is published in ``schemas/report.schema.json``.

Downstream tools (CI, the pytest plugin, the HTML viewer) depend on these field
names. Removing or renaming a field requires bumping REPORT_SCHEMA_VERSION and a
CHANGELOG entry (PRD STB-003).
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from agentlens.schema import REPORT_SCHEMA_VERSION
from agentlens.schema.finding import CheckResult, Finding
from agentlens.schema.trace import QualityIssue


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ToolInfo(_Strict):
    name: str = "agentlens"
    version: str


class Versions(_Strict):
    trace_schema: str
    report_schema: str = REPORT_SCHEMA_VERSION
    rule_pack: str
    policy_format: str


class PolicyInfo(_Strict):
    policy_id: str
    file_name: str


class AdapterInfo(_Strict):
    name: str
    title: str
    framework: str
    description: str
    origin: Literal["agentlens", "agentdebugx"]
    provenance: str


class DetectionCandidate(_Strict):
    adapter: str
    title: str
    score: int
    matched: bool
    reason: str


class DetectionInfo(_Strict):
    """Which adapter read the file and why: every format's score and reason."""

    adapter: AdapterInfo
    forced: bool
    candidates: list[DetectionCandidate]


class AnalysisInfo(_Strict):
    detected_format: str
    detection: DetectionInfo | None = None
    model_assisted: Literal["disabled", "not_run", "enabled"] = "disabled"
    model_id: str | None = None
    policy: PolicyInfo | None = None
    settings: dict[str, Any] = Field(default_factory=dict)


class TraceInfo(_Strict):
    trace_id: str
    file_name: str | None
    source_format: str
    framework: str
    event_count: int


class AtAGlance(_Strict):
    result: str
    severity_counts: dict[str, int]
    completeness: str
    next_step: str


class RunSummary(_Strict):
    outcome: Literal["success", "failure", "unknown"]
    outcome_basis: str
    completeness: Literal["complete", "partial", "unknown"]
    completeness_basis: str
    duration_ms: float | None
    duration_basis: str
    ordering_basis: str
    event_type_counts: dict[str, int]


class TimelineEntry(_Strict):
    """A redacted, length-bounded view of one event, for humans and the HTML viewer."""

    position: int
    event_id: str
    event_type: str
    label: str
    timestamp: str | None
    actor: str | None
    status: str | None
    parent_event_id: str | None
    duration_ms: float | None
    input_excerpt: str | None
    output_excerpt: str | None
    arguments_excerpt: str | None
    finding_ids: list[str]


class TraceQuality(_Strict):
    issues: list[QualityIssue]


class Report(_Strict):
    report_schema_version: str = REPORT_SCHEMA_VERSION
    tool: ToolInfo
    versions: Versions
    analysis: AnalysisInfo
    trace: TraceInfo
    at_a_glance: AtAGlance
    run_summary: RunSummary
    trace_quality: TraceQuality
    checks: list[CheckResult]
    findings: list[Finding]
    timeline: list[TimelineEntry]
    limitations: list[str]
