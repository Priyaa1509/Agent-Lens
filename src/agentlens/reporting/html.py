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


def render_html(report: Report) -> str:
    pack = load_rule_pack()
    rules = {
        rule.id: {"name": rule.name, "explanation": " ".join(rule.explanation.split())}
        for rule in pack.rules
    }
    payload = {"report": report.model_dump(mode="json"), "rules": rules}
    template = (
        resources.files("agentlens.reporting").joinpath("viewer.html").read_text(encoding="utf-8")
    )
    # One substitution only; the page title is set from the data by JavaScript.
    before, marker, after = template.partition(_PLACEHOLDER)
    assert marker, "viewer.html is missing the data placeholder"
    return before + _safe_json(payload) + after
