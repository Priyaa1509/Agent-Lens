"""Run a rule pack over an analysis context and collect findings and checks."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from agentlens import __version__
from agentlens.detectors import DETECTORS
from agentlens.detectors.base import AnalysisContext, DetectorResult
from agentlens.errors import AgentLensError
from agentlens.rules import Rule, RulePack, check_params
from agentlens.schema.finding import SEVERITY_RANK, CheckResult, Finding

NO_POLICY_REASON = "No policy supplied. Add one with: agentlens init --template minimal"


@dataclass
class EngineOutput:
    findings: list[Finding]
    checks: list[CheckResult]


def _effective_params(rule: Rule, overrides: dict[str, dict[str, Any]]) -> dict[str, Any]:
    spec = DETECTORS[rule.detector]
    params = {**spec.defaults, **rule.params}
    if rule.id in overrides:
        check_params(
            rule.id, overrides[rule.id], spec.defaults, f"agentlens.toml [rules.params.{rule.id}]"
        )
        params.update(overrides[rule.id])
    return params


def _check_status(result: DetectorResult) -> tuple[str, str]:
    if not result.evaluated:
        return "not_evaluated", result.reason
    if not result.findings:
        return "pass", result.reason or "No issues found."
    worst = max(SEVERITY_RANK[f.severity] for f in result.findings)
    count = f"{len(result.findings)} finding(s)."
    if worst >= SEVERITY_RANK["medium"]:
        return "fail", count
    if worst >= SEVERITY_RANK["low"]:
        return "warning", count
    return "pass", f"{count} Informational only."


def _first_position(finding: Finding, ctx: AnalysisContext) -> int:
    positions = [
        ctx.position[ref.event_id] for ref in finding.evidence if ref.event_id in ctx.position
    ]
    return min(positions) if positions else len(ctx.position)


def validate_evidence(findings: Iterable[Finding], known_ids: set[str]) -> None:
    """Reject any finding that cites a nonexistent event or cites nothing without saying why.

    A failure here is a bug in a detector, so it stops the analysis (AL-E090)
    instead of emitting a report with fabricated evidence (PRD REL-001).
    """
    for finding in findings:
        unknown = [eid for eid in finding.all_event_ids() if eid not in known_ids]
        if unknown:
            raise AgentLensError(
                "AL-E090",
                f"Finding {finding.finding_id or finding.rule_id} cites unknown event(s): {', '.join(unknown)}",
                f"rule {finding.rule_id}",
            )
        if not finding.evidence and not finding.evidence_unavailable_reason:
            raise AgentLensError(
                "AL-E090",
                f"Finding {finding.finding_id or finding.rule_id} has no evidence and no reason why",
                f"rule {finding.rule_id}",
            )


def run_rules(
    ctx: AnalysisContext,
    pack: RulePack,
    disabled: Iterable[str] = (),
    param_overrides: dict[str, dict[str, Any]] | None = None,
) -> EngineOutput:
    overrides = param_overrides or {}
    disabled_ids = set(disabled)
    unknown = sorted(disabled_ids - {rule.id for rule in pack.rules})
    if unknown:
        raise AgentLensError(
            "AL-E030",
            f"Unknown rule id(s) in [rules] disabled: {', '.join(unknown)}",
            "agentlens.toml",
        )
    unknown_overrides = sorted(set(overrides) - {rule.id for rule in pack.rules})
    if unknown_overrides:
        raise AgentLensError(
            "AL-E030",
            f"Unknown rule id(s) in [rules.params]: {', '.join(unknown_overrides)}",
            "agentlens.toml",
        )

    loop_rule = next((r for r in pack.rules if r.detector == "possible_loop"), None)
    if loop_rule is not None:
        ctx.settings["loop_threshold"] = _effective_params(loop_rule, overrides)["min_repeats"]

    findings: list[Finding] = []
    checks: list[CheckResult] = []
    for rule in pack.rules:
        if not rule.enabled_by_default or rule.id in disabled_ids:
            checks.append(
                CheckResult(
                    check_id=rule.id,
                    name=rule.name,
                    status="not_evaluated",
                    reason="Rule disabled.",
                )
            )
            continue
        if rule.requires_policy and ctx.policy is None:
            checks.append(
                CheckResult(
                    check_id=rule.id,
                    name=rule.name,
                    status="not_evaluated",
                    reason=NO_POLICY_REASON,
                )
            )
            continue
        result = DETECTORS[rule.detector].fn(ctx, rule, _effective_params(rule, overrides))
        ordered = sorted(result.findings, key=lambda f: (_first_position(f, ctx), f.observation))
        numbered = [
            f.model_copy(update={"finding_id": f"{rule.id}.{n}", "analyzer_version": __version__})
            for n, f in enumerate(ordered, start=1)
        ]
        status, reason = _check_status(DetectorResult(numbered, result.evaluated, result.reason))
        checks.append(
            CheckResult(
                check_id=rule.id,
                name=rule.name,
                status=status,
                reason=reason,
                finding_ids=[f.finding_id for f in numbered],
            )
        )
        findings.extend(numbered)

    validate_evidence(findings, set(ctx.by_id))
    findings.sort(key=lambda f: (-SEVERITY_RANK[f.severity], _first_position(f, ctx), f.finding_id))
    return EngineOutput(findings=findings, checks=checks)
