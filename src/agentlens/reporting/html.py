"""Interactive single-file HTML report (PRD REP-010).

Security design, because trace content is attacker-controllable:
- Report data is embedded as JSON inside <script type="application/json">,
  with <, >, & and line separators escaped, so it cannot close the tag.
- The page's JavaScript renders text only with `textContent`, never innerHTML.
- A Content-Security-Policy forbids every network request; the file works offline.
"""

from __future__ import annotations

import json
from importlib import resources

from agentlens.rules import load_rule_pack
from agentlens.schema.report import Report

_PLACEHOLDER = "/*__AGENTLENS_DATA__*/"


def _safe_json(data: object) -> str:
    text = json.dumps(data, ensure_ascii=False, sort_keys=False)
    return (
        text.replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def report_rules_payload() -> dict[str, dict[str, str]]:
    """Rule names and plain-language explanations, shown next to findings."""
    pack = load_rule_pack()
    return {
        rule.id: {"name": rule.name, "explanation": " ".join(rule.explanation.split())}
        for rule in pack.rules
    }


def render_html(report: Report) -> str:
    webui = resources.files("agentlens.webui")
    css = webui.joinpath("report-view.css").read_text(encoding="utf-8")
    js = "\n".join(
        webui.joinpath(name).read_text(encoding="utf-8") for name in ("charts.js", "report-view.js")
    )
    assert "</script" not in js.lower() and "</style" not in css.lower()
    payload = {"report": report.model_dump(mode="json"), "rules": report_rules_payload()}
    template = (
        resources.files("agentlens.reporting").joinpath("viewer.html").read_text(encoding="utf-8")
    )
    # Trusted code first; the (escaped) data last, with exactly one substitution.
    page = template.replace("/*__AGENTLENS_CSS__*/", css).replace("/*__AGENTLENS_JS__*/", js)
    before, marker, after = page.partition(_PLACEHOLDER)
    assert marker, "viewer.html is missing the data placeholder"
    return before + _safe_json(payload) + after
