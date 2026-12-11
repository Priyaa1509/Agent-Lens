"""Markdown report (PRD REP-001, REP-003, REP-007, REP-008).

Every piece of text that may come from the trace goes through `_text` or
`_code`, so a hostile trace cannot inject links, HTML, or table breaks.
"""

from __future__ import annotations

import re

from agentlens.schema.finding import Finding
from agentlens.schema.report import Report

_MD_SPECIAL = re.compile(r"([\\`*_\[\]<>|#])")


def _text(value: object) -> str:
    """Escape Markdown control characters and flatten newlines."""
    return _MD_SPECIAL.sub(r"\\\1", " ".join(str(value).split()))


def _code(value: str) -> str:
    """An inline code span that cannot be broken out of."""
    flat = " ".join(value.split()).replace("|", "\\|")
    longest = max((len(m) for m in re.findall(r"`+", flat)), default=0)
    fence = "`" * (longest + 1)
    pad = " " if flat.startswith("`") or flat.endswith("`") else ""
    return f"{fence}{pad}{flat}{pad}{fence}"


def _finding_block(f: Finding) -> list[str]:
    meta = [
        f"category: {f.category}",
        f"evidence status: {f.evidence_status}",
        f"origin: {f.origin}",
    ]
    if f.action_status:
        meta.append(f"action: {f.action_status}")
    lines = [
        f"### [{f.severity.upper()}] {f.finding_id}: {_text(f.title)}",
        "",
        f"*{' | '.join(meta)}*  ",
        f"**Confidence:** {f.confidence.label} ({_text(f.confidence.basis)})",
        "",
        f"**Observed:** {_text(f.observation)}",
        "",
        f"**Interpretation (hypothesis):** {_text(f.interpretation)}",
        "",
        "**Evidence:**",
    ]
    if f.evidence:
        for ref in f.evidence:
            excerpt = f": {_code(ref.excerpt)}" if ref.excerpt else ""
            lines.append(f"- {_code(ref.event_id)} ({ref.role}){excerpt}")
    else:
        lines.append(
            f"- Evidence unavailable: {_text(f.evidence_unavailable_reason or 'not stated')}"
        )
    if f.counter_evidence:
        lines += ["", "**Counter-evidence:**"]
        lines += [f"- {_code(ref.event_id)} ({ref.role})" for ref in f.counter_evidence]
    if f.limitations:
        lines += ["", "**Limitations:**"] + [f"- {_text(item)}" for item in f.limitations]
    if f.recommendations:
        lines += ["", "**Recommended next steps:**"] + [
            f"- {_text(item)}" for item in f.recommendations
        ]
    lines += ["", f"Learn more: `agentlens explain {f.finding_id}`", ""]
    return lines


def render_markdown(report: Report) -> str:
    glance = report.at_a_glance
    summary = report.run_summary
    policy = report.analysis.policy
    lines = [
        f"# AgentLens report: {_text(report.trace.trace_id)}",
        "",
        "## At a glance",
        "",
        f"- **Result:** {_text(glance.result)}",
        f"- **Trace completeness:** {glance.completeness}",
        f"- **Next step:** {_text(glance.next_step)}",
        "",
        "## Run summary",
        "",
        f"- **Trace:** {_text(report.trace.trace_id)} ({_text(report.trace.file_name or 'unknown file')}, "
        f"format {report.trace.source_format}, {report.trace.event_count} events)",
        f"- **Outcome:** {summary.outcome} ({_text(summary.outcome_basis)})",
        f"- **Completeness:** {summary.completeness} ({_text(summary.completeness_basis)})",
        "- **Duration:** "
        + (f"{summary.duration_ms:.0f} ms" if summary.duration_ms is not None else "not calculated")
        + f" ({_text(summary.duration_basis)})",
        f"- **Ordering:** {_text(summary.ordering_basis)}",
        "- **Event types:** "
        + (", ".join(f"{k} {v}" for k, v in summary.event_type_counts.items()) or "none"),
        f"- **Policy:** {_text(policy.policy_id) + ' (' + _text(policy.file_name) + ')' if policy else 'none supplied'}",
        f"- **Model-assisted analysis:** {report.analysis.model_assisted}",
        "",
        f"## Findings ({len(report.findings)})",
        "",
    ]
    if report.findings:
        for finding in report.findings:
            lines += _finding_block(finding)
    else:
        lines += [
            "No findings from the checks that ran. See **Checks** for anything not evaluated.",
            "",
        ]

    lines += ["## Checks", "", "| Check | Name | Status | Reason |", "|---|---|---|---|"]
    for check in report.checks:
        lines.append(
            f"| {check.check_id} | {_text(check.name)} | {check.status} | {_text(check.reason)} |"
        )
    lines.append("")

    lines += ["## Trace quality", ""]
    if report.trace_quality.issues:
        lines += ["| Code | Issue | Events |", "|---|---|---|"]
        for issue in report.trace_quality.issues:
            ids = ", ".join(issue.event_ids[:8]) + (" ..." if len(issue.event_ids) > 8 else "")
            lines.append(f"| {issue.code} | {_text(issue.message)} | {_text(ids) or '-'} |")
    else:
        lines.append("No trace-quality issues detected.")
    lines.append("")

    lines += [
        "## Timeline",
        "",
        "| # | Event | Type | Name | Status | Findings |",
        "|---|---|---|---|---|---|",
    ]
    for entry in report.timeline:
        lines.append(
            f"| {entry.position} | {_code(entry.event_id)} | {entry.event_type} | {_text(entry.label)} | "
            f"{entry.status or '-'} | {', '.join(entry.finding_ids) or '-'} |"
        )
    lines += ["", "## Limitations", ""]
    lines += [f"- {_text(item)}" for item in report.limitations]
    v = report.versions
    lines += [
        "",
        "## Reproducibility",
        "",
        f"- AgentLens {report.tool.version}; trace schema {v.trace_schema}; report schema {v.report_schema}; "
        f"rule pack {v.rule_pack}; policy format {v.policy_format}",
        f"- Detected input format: {report.analysis.detected_format}",
        "",
    ]
    return "\n".join(lines)
