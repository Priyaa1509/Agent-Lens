"""pytest plugin, benchmark regression gate, and docs-as-tests (PRD CI-006, CON-003, 19.4)."""

from __future__ import annotations

import re
import shlex
import shutil

import pytest

from agentlens.bench import run_benchmark
from agentlens.cli import run
from tests.conftest import EXAMPLES, REPO_ROOT


def test_pytest_plugin_fixture(agentlens):
    res = agentlens.analyze(
        EXAMPLES / "traces" / "injection-chain.json",
        policy=EXAMPLES / "policies" / "example-policy.yaml",
    )
    with pytest.raises(AssertionError, match=r"SEC-002\.1"):
        res.assert_no_findings(category="security", min_severity="high")
    agentlens.analyze(EXAMPLES / "traces" / "benign-lookalike.json").assert_no_findings(
        category="security", min_severity="medium"
    )


def test_benchmark_has_no_regressions():
    """Regression gate on the starter benchmark. These labels were written alongside the rules,
    so passing shows consistency, not real-world accuracy."""
    summary = run_benchmark(REPO_ROOT / "tests" / "benchmark" / "cases")
    assert len(summary.cases) >= 8
    assert all(case.reviewed for case in summary.cases)
    problems = {
        c.name: (c.false_positives, c.false_negatives)
        for c in summary.cases
        if c.false_positives or c.false_negatives
    }
    assert not problems
    assert summary.benign_false_alarms == 0
    assert all(c.abstention_correct == c.abstention_expected for c in summary.cases)


def _documented_commands(path):
    """Commands between <!-- docs-test:start --> and <!-- docs-test:end --> markers."""
    text = path.read_text(encoding="utf-8")
    commands = []
    for block in re.findall(r"<!-- docs-test:start -->(.*?)<!-- docs-test:end -->", text, re.S):
        commands += [
            line.strip() for line in block.splitlines() if line.strip().startswith("agentlens ")
        ]
    return commands


@pytest.mark.parametrize("doc", ["README.md", "docs/quickstart.md"])
def test_documented_commands_work(doc, tmp_path, monkeypatch):
    commands = _documented_commands(REPO_ROOT / doc)
    assert commands, f"{doc} has no docs-test block"
    shutil.copytree(EXAMPLES, tmp_path / "examples")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.setattr("webbrowser.open", lambda *a, **k: True)
    for command in commands:
        args = shlex.split(command)[1:]
        assert run(args) in (0, 1), command  # 1 only where a doc shows --fail-on on purpose
