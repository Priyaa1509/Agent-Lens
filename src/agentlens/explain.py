"""Plain-language explanations for rule, finding, warning, and error codes (`agentlens explain`)."""

from __future__ import annotations

import re

from agentlens.errors import ERROR_CATALOG, WARNING_CATALOG, AgentLensError
from agentlens.rules import RulePack

_FINDING_ID = re.compile(r"^([A-Z]{3}-\d{3})\.(\d+)$")


def explain_code(code: str, pack: RulePack) -> str:
    key = code.strip().upper()
    finding_match = _FINDING_ID.match(key)
    rule_id = finding_match.group(1) if finding_match else key

    rule = pack.get(rule_id)
    if rule is not None:
        lines = []
        if finding_match:
            lines.append(
                f"{key} is finding #{finding_match.group(2)} of rule {rule.id} in a report.\n"
            )
        lines += [
            f"{rule.id}: {rule.name}",
            f"Category: {rule.category}   Default severity: {rule.severity}"
            + ("   Needs a policy: yes" if rule.requires_policy else ""),
            "",
            " ".join(rule.explanation.split()),
            "",
            "Evidence it needs: " + ", ".join(rule.evidence_requirements),
            "Limitations:",
            *[f"  - {item}" for item in rule.limitations],
            "What to do:",
            *[f"  - {item}" for item in rule.recommendations],
        ]
        return "\n".join(lines)

    if key in ERROR_CATALOG:
        spec = ERROR_CATALOG[key]
        return (
            f"{spec.code}: {spec.title}  (exit code {int(spec.exit_code)})\n\n"
            f"Why it matters: {spec.why}\nWhat to try: {spec.next_step}"
        )
    if key in WARNING_CATALOG:
        title, text = WARNING_CATALOG[key]
        return f"{key}: {title}  (trace-quality warning; analysis continues)\n\n{text}"

    raise AgentLensError(
        "AL-E051", f"No rule, finding, warning, or error code {code!r}", "agentlens explain"
    )
