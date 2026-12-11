"""The analysis pipeline: file -> normalized trace -> checks -> report (PRD 7.2).

    load_raw -> detect_format -> normalize -> build_timeline -> pair_tool_calls
             -> run_rules -> build_report

Each step is a plain function in its own module; this file only wires them together.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agentlens import __version__
from agentlens.config import Config
from agentlens.detectors.base import AnalysisContext
from agentlens.errors import AgentLensError
from agentlens.evaluation.pairing import Pairing, pair_tool_calls
from agentlens.fileio import write_text_safely
from agentlens.ingestion.loader import RawTrace, load_raw, load_raw_bytes
from agentlens.ingestion.normalize import NormalizedTrace
from agentlens.ingestion.sniff import detect_format
from agentlens.observability.timeline import (
    Timeline,
    build_timeline,
    compute_duration,
    event_type_counts,
)
from agentlens.policy import Policy, load_policy
from agentlens.rules import RulePack, load_rule_pack
from agentlens.rules.engine import run_rules
from agentlens.schema import POLICY_FORMAT_VERSION, TRACE_SCHEMA_VERSION
from agentlens.schema.finding import SEVERITIES, SEVERITY_RANK, Finding
from agentlens.schema.report import (
    AnalysisInfo,
    AtAGlance,
    DetectionInfo,
    PolicyInfo,
    Report,
    RunSummary,
    TimelineEntry,
    ToolInfo,
    TraceInfo,
    TraceQuality,
    Versions,
)
from agentlens.schema.trace import Event
from agentlens.security.redaction import Redactor

TIMELINE_EXCERPT_CHARS = 500


def load_trace(
    path: Path, config: Config | None = None, input_format: str | None = None
) -> NormalizedTrace:
    """Load, detect, and normalize a trace file. Raises AgentLensError on bad input."""
    config = config or Config()
    return _detect_and_normalize(load_raw(path, config.limits.to_limits()), config, input_format)


def load_trace_bytes(
    content: bytes, name: str, config: Config | None = None, input_format: str | None = None
) -> NormalizedTrace:
    """Same as `load_trace`, for content already in memory (an upload). Nothing touches disk."""
    config = config or Config()
    return _detect_and_normalize(
        load_raw_bytes(content, name, config.limits.to_limits()), config, input_format
    )


def _detect_and_normalize(
    raw: RawTrace, config: Config, input_format: str | None
) -> NormalizedTrace:
    detection = detect_format(raw, input_format or config.analysis.input_format)
    normalized = detection.normalize(raw)
    normalized.detection = detection.to_dict()
    return normalized


def _outcome(timeline: Timeline) -> tuple[str, str]:
    finals = [e for e in timeline.events if e.event_type == "final"]
    if finals:
        status = finals[-1].status
        if status == "success":
            return "success", f"The final event {finals[-1].event_id} has status success."
        if status == "failure":
            return "failure", f"The final event {finals[-1].event_id} has status failure."
        return "unknown", f"The final event {finals[-1].event_id} has no success/failure status."
    if timeline.events:
        last = timeline.events[-1]
        if last.event_type == "error" or last.status == "failure":
            return "failure", f"No final event; the last event {last.event_id} failed."
    return "unknown", "No final event, and the last event did not fail."


def _completeness(timeline: Timeline, pairing: Pairing) -> tuple[str, str]:
    pending = [e.event_id for e in timeline.events if e.status == "pending"]
    if pending or pairing.unresolved_calls:
        parts = []
        if pending:
            parts.append(f"{len(pending)} pending event(s)")
        if pairing.unresolved_calls:
            parts.append(f"{len(pairing.unresolved_calls)} tool call(s) without a result")
        return "partial", "Has " + " and ".join(parts) + "."
    if any(e.event_type == "final" for e in timeline.events):
        return "complete", "Has a final event, no pending events, and every tool call is resolved."
    return "unknown", "No gaps were found, but there is no final event to confirm the run ended."


def _excerpt(redactor: Redactor, value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        text = redactor.redact_text(value, "timeline")
    else:
        text = json.dumps(
            redactor.redact_value(value, "timeline"), sort_keys=True, ensure_ascii=False
        )
        text = redactor.redact_text(text, "timeline")
    return text if len(text) <= TIMELINE_EXCERPT_CHARS else text[:TIMELINE_EXCERPT_CHARS] + "..."


def _timeline_entries(
    events: list[Event], findings: list[Finding], redactor: Redactor
) -> list[TimelineEntry]:
    by_event: dict[str, list[str]] = {}
    for finding in findings:
        for event_id in dict.fromkeys(finding.all_event_ids()):
            by_event.setdefault(event_id, []).append(finding.finding_id)
    return [
        TimelineEntry(
            position=i,
            event_id=e.event_id,
            event_type=e.event_type,
            label=e.label(),
            timestamp=e.timestamp.isoformat() if e.timestamp else e.raw_timestamp,
            actor=e.actor,
            status=e.status,
            parent_event_id=e.parent_event_id,
            duration_ms=e.duration_ms,
            input_excerpt=_excerpt(redactor, e.input),
            output_excerpt=_excerpt(redactor, e.output),
            arguments_excerpt=_excerpt(redactor, e.tool_arguments),
            finding_ids=sorted(by_event.get(e.event_id, [])),
        )
        for i, e in enumerate(events)
    ]


def _at_a_glance(findings: list[Finding], completeness: str, policy: Policy | None) -> AtAGlance:
    counts = {sev: sum(1 for f in findings if f.severity == sev) for sev in reversed(SEVERITIES)}
    if findings:
        by_sev = ", ".join(f"{n} {sev}" for sev, n in counts.items() if n)
        categories: dict[str, int] = {}
        for f in findings:
            categories[f.category] = categories.get(f.category, 0) + 1
        by_cat = ", ".join(f"{n} {cat}" for cat, n in sorted(categories.items()))
        result = f"{len(findings)} finding(s) ({by_sev}): {by_cat}"
        top = findings[0]
        target = f"review {top.evidence[0].event_id}" if top.evidence else "review"
        action = top.recommendations[0] if top.recommendations else ""
        next_step = f"{target} ({top.title}, {top.finding_id}). {action}".strip()
        next_step = next_step[0].upper() + next_step[1:]
    else:
        result = "No findings from the checks that ran"
        next_step = (
            "Add a policy to enable policy checks: agentlens init --template minimal"
            if policy is None
            else "No action needed for the checks that ran; see Checks for anything not evaluated."
        )
    return AtAGlance(
        result=result, severity_counts=counts, completeness=completeness, next_step=next_step
    )


def build_report(
    normalized: NormalizedTrace,
    *,
    policy: Policy | None = None,
    policy_path: Path | None = None,
    config: Config | None = None,
    pack: RulePack | None = None,
) -> Report:
    config = config or Config()
    pack = pack or load_rule_pack()
    trace = normalized.trace
    timeline = build_timeline(trace)
    pairing = pair_tool_calls(timeline.events)
    redactor = Redactor(
        sensitive_fields=[
            *config.redaction.sensitive_fields,
            *(policy.sensitive_fields if policy else []),
        ],
        extra_patterns=config.redaction.extra_patterns,
        include_pii=config.redaction.include_pii,
    )
    ctx = AnalysisContext(
        trace=trace, timeline=timeline, pairing=pairing, policy=policy, redactor=redactor
    )
    output = run_rules(ctx, pack, config.rules.disabled, config.rules.params)

    outcome, outcome_basis = _outcome(timeline)
    completeness, completeness_basis = _completeness(timeline, pairing)
    duration, duration_basis = compute_duration(trace, timeline)
    issues = [*normalized.issues, *timeline.issues]

    limitations = [
        "Model-assisted analysis is disabled; every finding comes from a deterministic rule.",
        "Security findings are trace-based indicators, not proof of an attack or of impact.",
        "Redaction is best-effort. Review this report before sharing it.",
    ]
    if policy is None:
        not_run = [c.check_id for c in output.checks if c.reason.startswith("No policy supplied")]
        limitations.append(
            f"No policy supplied, so these checks were not evaluated: {', '.join(not_run)}."
        )
    limitations.append("Task correctness was not evaluated: no expected outcome was supplied.")
    if issues:
        limitations.append(
            f"The trace has {len(issues)} quality issue(s) that may limit conclusions."
        )
    if not timeline.ordering_basis.startswith("Sorted"):
        limitations.append(timeline.ordering_basis)

    return Report(
        tool=ToolInfo(version=__version__),
        versions=Versions(
            trace_schema=TRACE_SCHEMA_VERSION,
            rule_pack=f"{pack.pack_id}@{pack.pack_version}",
            policy_format=POLICY_FORMAT_VERSION,
        ),
        analysis=AnalysisInfo(
            detected_format=trace.source.format,
            detection=DetectionInfo.model_validate(normalized.detection)
            if normalized.detection
            else None,
            policy=PolicyInfo(
                policy_id=policy.policy_id, file_name=policy_path.name if policy_path else ""
            )
            if policy
            else None,
            settings={
                "disabled_rules": sorted(config.rules.disabled),
                "rule_params": config.rules.params,
                "include_pii": config.redaction.include_pii,
            },
        ),
        trace=TraceInfo(
            trace_id=trace.trace_id,
            file_name=trace.source.file_name,
            source_format=trace.source.format,
            framework=trace.source.framework,
            event_count=len(trace.events),
        ),
        at_a_glance=_at_a_glance(output.findings, completeness, policy),
        run_summary=RunSummary(
            outcome=outcome,
            outcome_basis=outcome_basis,
            completeness=completeness,
            completeness_basis=completeness_basis,
            duration_ms=duration,
            duration_basis=duration_basis,
            ordering_basis=timeline.ordering_basis,
            event_type_counts=event_type_counts(timeline.events),
        ),
        trace_quality=TraceQuality(issues=issues),
        checks=output.checks,
        findings=output.findings,
        timeline=_timeline_entries(timeline.events, output.findings, redactor),
        limitations=limitations,
    )


@dataclass
class AnalysisResult:
    """What `analyze_trace` returns: the report plus small convenience helpers."""

    report: Report
    source_path: Path

    @property
    def findings(self) -> list[Finding]:
        return self.report.findings

    @property
    def summary(self) -> str:
        glance = self.report.at_a_glance
        return f"Result: {glance.result}\nTrace completeness: {glance.completeness}\nNext step: {glance.next_step}"

    def findings_at_or_above(
        self, min_severity: str = "info", category: str | None = None
    ) -> list[Finding]:
        if min_severity not in SEVERITY_RANK:
            raise ValueError(
                f"Unknown severity {min_severity!r}; use one of {', '.join(SEVERITIES)}"
            )
        return [
            f
            for f in self.findings
            if SEVERITY_RANK[f.severity] >= SEVERITY_RANK[min_severity]
            and (category is None or f.category == category)
        ]

    def assert_no_findings(self, category: str | None = None, min_severity: str = "info") -> None:
        """Raise AssertionError listing matching findings. Used by the pytest plugin."""
        matching = self.findings_at_or_above(min_severity, category)
        if matching:
            lines = [
                f"  {f.finding_id} [{f.severity}] {f.title}: {f.observation}" for f in matching
            ]
            raise AssertionError(
                f"{len(matching)} finding(s) at or above '{min_severity}':\n" + "\n".join(lines)
            )

    def render(self, fmt: str) -> str:
        from agentlens.reporting import render_report

        return render_report(self.report, fmt)

    def write_report(self, path: str | Path, *, force: bool = False) -> Path:
        """Write the report; the format comes from the extension (.md, .json, .html)."""
        target = Path(path)
        fmt = {".md": "md", ".json": "json", ".html": "html", ".htm": "html"}.get(
            target.suffix.lower()
        )
        if fmt is None:
            raise AgentLensError(
                "AL-E031",
                f"Cannot tell the report format from {target.name!r}",
                str(target),
                "Use a .md, .json, or .html file name.",
            )
        write_text_safely(target, self.render(fmt), force=force, protected=(self.source_path,))
        return target


def analyze_trace(
    trace: str | Path,
    policy: str | Path | None = None,
    *,
    config: Config | None = None,
    use_llm: bool = False,
    input_format: str | None = None,
    rule_pack: str | Path | None = None,
) -> AnalysisResult:
    """Analyze one trace file. Deterministic; no network access; nothing in the trace is executed."""
    if use_llm:
        raise AgentLensError(
            "AL-E031",
            "Model-assisted analysis is not available in this version",
            "use_llm / --llm",
            "Run without it; deterministic analysis is the default.",
        )
    config = config or Config()
    trace_path = Path(trace)
    policy_value = policy if policy is not None else config.analysis.policy
    policy_path = Path(policy_value) if policy_value is not None else None
    loaded_policy = load_policy(policy_path) if policy_path else None
    normalized = load_trace(trace_path, config, input_format)
    pack = load_rule_pack(Path(rule_pack)) if rule_pack else load_rule_pack()
    report = build_report(
        normalized, policy=loaded_policy, policy_path=policy_path, config=config, pack=pack
    )
    return AnalysisResult(report=report, source_path=trace_path)


def analyze_bytes(
    content: bytes,
    filename: str,
    *,
    policy: Policy | None = None,
    policy_name: str | None = None,
    config: Config | None = None,
    input_format: str | None = None,
) -> AnalysisResult:
    """Analyze an in-memory trace (used by the HTTP API). Nothing is written to disk."""
    config = config or Config()
    normalized = load_trace_bytes(content, filename, config, input_format)
    report = build_report(
        normalized,
        policy=policy,
        policy_path=Path(policy_name) if policy is not None and policy_name else None,
        config=config,
    )
    return AnalysisResult(report=report, source_path=Path(filename))


def threshold_breached(findings: Iterable[Finding], fail_on: str | None) -> bool:
    if fail_on is None:
        return False
    return any(SEVERITY_RANK[f.severity] >= SEVERITY_RANK[fail_on] for f in findings)
