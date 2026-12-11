"""pytest plugin (PRD CI-006). Installed automatically with AgentLens.

def test_agent_run_has_no_policy_violations(agentlens):
    result = agentlens.analyze("traces/run.json", policy="policy.yaml")
    result.assert_no_findings(category="security", min_severity="high")
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from agentlens.analysis import AnalysisResult, analyze_trace


class AgentLensHelper:
    """Thin wrapper so tests do not need to import AgentLens internals."""

    def analyze(
        self, trace: str | Path, policy: str | Path | None = None, **kwargs: Any
    ) -> AnalysisResult:
        return analyze_trace(trace, policy, **kwargs)


@pytest.fixture
def agentlens() -> AgentLensHelper:
    return AgentLensHelper()
