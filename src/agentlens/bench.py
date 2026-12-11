"""Benchmark runner: compare findings against human-written expectations (PRD 16, CON-001..CON-003).

Case folder layout (one folder per case):
    trace.json | trace.jsonl   the input
    expected.yaml              expected findings and abstentions (format below)
    policy.yaml                optional policy
    README.md                  what the case is testing

A predicted finding matches an expected one when the rule IDs match and, if the
expected entry names an `event_id`, the finding's first supporting evidence
event is that event. Scores mean little on a small, author-written dataset;
always report them with the case count.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from agentlens.analysis import analyze_trace
from agentlens.errors import AgentLensError
from agentlens.schema.finding import Finding, Severity
from agentlens.yaml_util import load_yaml, raise_validation_error


class ExpectedFinding(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    rule_id: str
    event_id: str | None = None
    severity: Severity | None = None


class ExpectedCase(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: str
    description: str
    reviewed: bool
    benign: bool = False
    expected_findings: list[ExpectedFinding] = Field(default_factory=list)
    expected_not_evaluated: list[str] = Field(default_factory=list)
    ignore_rules: list[str] = Field(default_factory=list)


@dataclass
class CaseResult:
    name: str
    reviewed: bool
    benign: bool = False
    true_positives: int = 0
    false_positives: list[str] = field(default_factory=list)
    false_negatives: list[str] = field(default_factory=list)
    severity_matches: int = 0
    severity_compared: int = 0
    abstention_correct: int = 0
    abstention_expected: int = 0
    benign_false_alarm: bool = False


def _first_supporting(finding: Finding) -> str | None:
    return next((ref.event_id for ref in finding.evidence if ref.role == "supporting"), None)


def run_case(case_dir: Path) -> CaseResult:
    trace = next(
        (case_dir / name for name in ("trace.json", "trace.jsonl") if (case_dir / name).is_file()),
        None,
    )
    expected_path = case_dir / "expected.yaml"
    if trace is None or not expected_path.is_file():
        raise AgentLensError(
            "AL-E070", "A case needs trace.json (or trace.jsonl) and expected.yaml", str(case_dir)
        )
    data, node = load_yaml(expected_path, "AL-E070")
    try:
        expected = ExpectedCase.model_validate(data)
    except ValidationError as exc:
        raise_validation_error(exc, expected_path, node, "AL-E070")
        raise
    policy = case_dir / "policy.yaml"
    result = analyze_trace(trace, policy if policy.is_file() else None)

    out = CaseResult(name=case_dir.name, reviewed=expected.reviewed, benign=expected.benign)
    predicted = [f for f in result.findings if f.rule_id not in expected.ignore_rules]
    unmatched = list(predicted)
    for exp in expected.expected_findings:
        match = next(
            (
                f
                for f in unmatched
                if f.rule_id == exp.rule_id
                and (exp.event_id is None or _first_supporting(f) == exp.event_id)
            ),
            None,
        )
        label = f"{exp.rule_id}@{exp.event_id or '*'}"
        if match is None:
            out.false_negatives.append(label)
            continue
        unmatched.remove(match)
        out.true_positives += 1
        if exp.severity is not None:
            out.severity_compared += 1
            out.severity_matches += int(exp.severity == match.severity)
    out.false_positives = [f"{f.finding_id}@{_first_supporting(f) or '-'}" for f in unmatched]

    statuses = {check.check_id: check.status for check in result.report.checks}
    out.abstention_expected = len(expected.expected_not_evaluated)
    out.abstention_correct = sum(
        1 for cid in expected.expected_not_evaluated if statuses.get(cid) == "not_evaluated"
    )
    if expected.benign:
        out.benign_false_alarm = any(
            f.severity in ("medium", "high", "critical") for f in predicted
        )
    return out


@dataclass
class BenchSummary:
    cases: list[CaseResult]

    def _sum(self, attr: str) -> int:
        return sum(
            len(v) if isinstance(v := getattr(c, attr), list) else int(v) for c in self.cases
        )

    @property
    def precision(self) -> float | None:
        tp, fp = self._sum("true_positives"), self._sum("false_positives")
        return tp / (tp + fp) if tp + fp else None

    @property
    def recall(self) -> float | None:
        tp, fn = self._sum("true_positives"), self._sum("false_negatives")
        return tp / (tp + fn) if tp + fn else None

    @property
    def f1(self) -> float | None:
        p, r = self.precision, self.recall
        return 2 * p * r / (p + r) if p and r else None

    @property
    def benign_cases(self) -> int:
        return sum(1 for c in self.cases if c.benign)

    @property
    def benign_false_alarms(self) -> int:
        return sum(1 for c in self.cases if c.benign_false_alarm)


def run_benchmark(cases_dir: Path) -> BenchSummary:
    if not cases_dir.is_dir():
        raise AgentLensError("AL-E002", f"{cases_dir} is not a folder", str(cases_dir))
    case_dirs = sorted(p for p in cases_dir.iterdir() if p.is_dir())
    if not case_dirs:
        raise AgentLensError("AL-E070", "No case folders found", str(cases_dir))
    return BenchSummary([run_case(case) for case in case_dirs])
