"""Shared test helpers. Traces are built in temporary folders so tests never touch real files."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from agentlens.analysis import AnalysisResult, analyze_trace

REPO_ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = REPO_ROOT / "examples"

# Obviously fake secrets. Never put real credentials in tests.
FAKE_OPENAI_KEY = "sk-test0000000000000000000000FAKE"
FAKE_AWS_KEY = "AKIAFAKEFAKEFAKE0000"


def event(event_id: str, event_type: str, **fields: Any) -> dict[str, Any]:
    return {"event_id": event_id, "event_type": event_type, **fields}


def call(event_id: str, tool: str, args: Any = None, **fields: Any) -> dict[str, Any]:
    return event(
        event_id,
        "tool_call",
        tool_name=tool,
        tool_arguments=args if args is not None else {},
        **fields,
    )


def result(
    event_id: str,
    parent: str,
    tool: str,
    status: str = "success",
    output: Any = "ok",
    **fields: Any,
) -> dict[str, Any]:
    return event(
        event_id,
        "tool_result",
        parent_event_id=parent,
        tool_name=tool,
        status=status,
        output=output,
        **fields,
    )


def policy_yaml(**fields: Any) -> str:
    body = {"schema_version": "1.0", "policy_id": "test-policy", **fields}
    return json.dumps(body)  # JSON is valid YAML, and keeps tests short


@pytest.fixture
def write_trace(tmp_path: Path):
    """Return a function that writes a generic JSON trace and returns its path."""

    def _write(events: list[dict[str, Any]], name: str = "trace.json", **top: Any) -> Path:
        path = tmp_path / name
        payload = {
            "schema_version": "1.0",
            "trace_id": top.pop("trace_id", "t-1"),
            **top,
            "events": events,
        }
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    return _write


@pytest.fixture
def write_policy(tmp_path: Path):
    def _write(name: str = "policy.yaml", **fields: Any) -> Path:
        path = tmp_path / name
        path.write_text(policy_yaml(**fields), encoding="utf-8")
        return path

    return _write


@pytest.fixture
def analyze(write_trace, write_policy):
    """Analyze a list of events, optionally with a policy given as keyword fields."""

    def _analyze(
        events: list[dict[str, Any]], policy: dict[str, Any] | None = None, **top: Any
    ) -> AnalysisResult:
        trace = write_trace(events, **top)
        policy_path = write_policy(**policy) if policy is not None else None
        return analyze_trace(trace, policy_path)

    return _analyze


def rule_findings(res: AnalysisResult, rule_id: str):
    return [f for f in res.findings if f.rule_id == rule_id]


def check_status(res: AnalysisResult, check_id: str) -> str:
    return next(c.status for c in res.report.checks if c.check_id == check_id)
