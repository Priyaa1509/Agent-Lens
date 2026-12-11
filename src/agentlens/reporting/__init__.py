"""Report renderers: Markdown (humans), JSON (machines), HTML (interactive viewer)."""

from __future__ import annotations

from agentlens.errors import AgentLensError
from agentlens.schema.report import Report

REPORT_FORMATS = ("md", "json", "html")


def render_json(report: Report) -> str:
    return report.model_dump_json(indent=2) + "\n"


def render_report(report: Report, fmt: str) -> str:
    if fmt == "json":
        return render_json(report)
    if fmt == "md":
        from agentlens.reporting.markdown import render_markdown

        return render_markdown(report)
    if fmt == "html":
        from agentlens.reporting.html import render_html

        return render_html(report)
    raise AgentLensError(
        "AL-E031",
        f"Unknown report format {fmt!r}",
        "--format",
        f"Use one of: {', '.join(REPORT_FORMATS)}.",
    )
