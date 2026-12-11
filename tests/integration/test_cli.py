"""CLI behavior and exit codes (PRD 7, 19.2, 19.3). Tests call `run()` so error handling is covered."""

from __future__ import annotations

import json
import shutil

import pytest

from agentlens.cli import run
from agentlens.policy import load_policy
from tests.conftest import EXAMPLES, FAKE_OPENAI_KEY, call, event


@pytest.fixture
def workdir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NO_COLOR", "1")
    return tmp_path


def write(path, events, **top):
    path.write_text(json.dumps({"trace_id": "cli", **top, "events": events}), encoding="utf-8")
    return path


def test_no_arguments_shows_getting_started(workdir, capsys):
    assert run([]) == 0
    assert "agentlens demo" in capsys.readouterr().out


def test_demo_works_offline_with_zero_config(workdir, capsys):
    assert run(["demo"]) == 0
    out = capsys.readouterr().out
    for ext in ("md", "json", "html"):
        assert (workdir / "agentlens-reports" / "demo" / f"demo-support-refund.{ext}").is_file()
    assert "SEC-002.1" in out and "Try next" in out
    report = json.loads(
        (workdir / "agentlens-reports/demo/demo-support-refund.json").read_text(encoding="utf-8")
    )
    severities = {f["rule_id"]: f["severity"] for f in report["findings"]}
    # FR-002: the benign injection-like string is not high; the policy violation is.
    assert severities["SEC-001"] == "low" and severities["SEC-002"] == "high"
    assert "SEC-004" not in severities
    assert run(["demo"]) == 0  # the demo may regenerate its own files


def test_analyze_writes_reports_and_exits_zero_with_findings(workdir, capsys):
    trace = write(workdir / "t.json", [call("c1", "x")])
    assert run(["analyze", str(trace)]) == 0
    assert (workdir / "agentlens-reports" / "t.md").is_file()
    assert "RLB-001.1" in capsys.readouterr().out


def test_fail_on_threshold(workdir):
    trace = write(workdir / "t.json", [call("c1", "x")])  # one medium finding
    assert run(["analyze", str(trace), "--fail-on", "high", "-o", "a.json"]) == 0
    assert run(["analyze", str(trace), "--fail-on", "medium", "-o", "b.json"]) == 1


def test_invalid_input_exits_2_with_four_part_message(workdir, capsys):
    bad = workdir / "bad.json"
    bad.write_text("{nope", encoding="utf-8")
    assert run(["analyze", str(bad)]) == 2
    err = capsys.readouterr().err
    assert (
        "AL-E001" in err and "What:" in err and "Where:" in err and "Why:" in err and "Next:" in err
    )
    assert "Traceback" not in err


def test_refuses_to_overwrite_then_force(workdir):
    trace = write(workdir / "t.json", [])
    assert run(["analyze", str(trace), "-o", "r.md"]) == 0
    assert run(["analyze", str(trace), "-o", "r.md"]) == 4
    assert run(["analyze", str(trace), "-o", "r.md", "--force"]) == 0


def test_never_writes_onto_the_input(workdir):
    trace = write(workdir / "t.json", [])
    assert run(["analyze", str(trace), "-o", str(trace), "--force"]) == 4
    assert json.loads(trace.read_text(encoding="utf-8"))["trace_id"] == "cli"


def test_json_to_stdout(workdir, capsys):
    trace = write(workdir / "t.json", [event("f", "final", status="success")])
    assert run(["analyze", str(trace), "--format", "json", "--output", "-"]) == 0
    assert json.loads(capsys.readouterr().out)["run_summary"]["outcome"] == "success"


def test_unknown_severity_and_usage_errors_exit_2(workdir):
    trace = write(workdir / "t.json", [])
    assert run(["analyze", str(trace), "--fail-on", "severe"]) == 2
    assert run(["analyze"]) == 2
    assert run(["no-such-command"]) == 2


def test_policy_from_config_file(workdir, capsys):
    trace = write(workdir / "t.json", [call("c1", "danger", status="success")])
    (workdir / "p.yaml").write_text(
        'schema_version: "1.0"\npolicy_id: p\nforbidden_tools: [danger]\n', encoding="utf-8"
    )
    (workdir / "agentlens.toml").write_text(
        '[analysis]\npolicy = "p.yaml"\nfail_on = "high"\n', encoding="utf-8"
    )
    assert run(["analyze", str(trace), "-o", "r.json"]) == 1
    assert run(["config", "show"]) == 0
    assert "agentlens.toml" in capsys.readouterr().out


def test_init_creates_files_and_refuses_to_overwrite(workdir):
    assert run(["init", "--template", "read-only-agent"]) == 0
    assert load_policy(workdir / "policy.yaml").policy_id == "read-only-agent"
    assert (workdir / "agentlens.toml").is_file()
    assert run(["init"]) == 4
    assert run(["init", "--force"]) == 0
    assert load_policy(workdir / "policy.yaml").policy_id == "minimal"


def test_explain(workdir, capsys):
    assert run(["explain", "SEC-002.1"]) == 0
    assert "Tool policy violation" in capsys.readouterr().out
    assert run(["explain", "ZZZ"]) == 2


def test_policy_commands(workdir, capsys):
    assert run(["policy", "templates"]) == 0
    assert "customer-support" in capsys.readouterr().out
    trace = write(
        workdir / "t.json",
        [call("c1", "search", status="success"), call("c2", "search", status="success")],
    )
    assert run(["policy", "suggest", str(trace), "-o", "draft.yaml"]) == 0
    draft = load_policy(workdir / "draft.yaml")  # the draft must itself be a valid policy
    assert draft.forbidden_tools == [] and draft.allowed_tools is None
    assert "search" in (workdir / "draft.yaml").read_text(encoding="utf-8")
    assert run(["policy", "validate", "draft.yaml", "--trace", str(trace)]) == 0


def test_redact_preview_never_prints_values(workdir, capsys):
    trace = write(workdir / "t.json", [call("c1", "x", {"key": FAKE_OPENAI_KEY})])
    assert run(["redact-preview", str(trace)]) == 0
    out = capsys.readouterr().out
    assert FAKE_OPENAI_KEY not in out and "api_key" in out and "best-effort" in out
    assert not list(workdir.glob("*.json"))[1:]  # nothing written besides the input


def test_sanitize_with_verify(workdir, capsys):
    trace = write(workdir / "t.json", [call("c1", "x", {"key": FAKE_OPENAI_KEY}, status="success")])
    assert run(["sanitize", str(trace), "-o", "share.json", "--verify"]) == 0
    assert FAKE_OPENAI_KEY not in (workdir / "share.json").read_text(encoding="utf-8")
    assert "Verified" in capsys.readouterr().out
    assert run(["sanitize", str(trace), "-o", str(trace), "--force"]) == 4


def test_inspect_validate_rules_schema_doctor(workdir, capsys):
    trace = write(workdir / "t.json", [event("a", "final", extra="x")])
    assert run(["inspect", str(trace)]) == 0
    assert run(["validate-trace", str(trace)]) == 0
    assert "AL-W014" in capsys.readouterr().out
    assert run(["rules", "list"]) == 0
    assert run(["schema", "report"]) == 0
    assert '"title": "AgentLens report"' in capsys.readouterr().out
    assert run(["doctor"]) == 0


def test_ui_writes_html_without_opening_a_browser(workdir):
    trace = write(workdir / "t.json", [])
    assert run(["ui", str(trace), "--no-open", "-o", "view.html"]) == 0
    assert "agentlens-data" in (workdir / "view.html").read_text(encoding="utf-8")


def test_examples_run_from_the_cli(workdir):
    shutil.copytree(EXAMPLES, workdir / "examples")
    policy = "examples/policies/example-policy.yaml"
    assert (
        run(
            [
                "analyze",
                "examples/traces/injection-chain.json",
                "-p",
                policy,
                "--fail-on",
                "high",
                "-o",
                "x.md",
            ]
        )
        == 1
    )
    assert (
        run(
            [
                "analyze",
                "examples/traces/benign-lookalike.json",
                "-p",
                policy,
                "--fail-on",
                "medium",
                "-o",
                "y.md",
            ]
        )
        == 0
    )
