"""AgentLens: local-first, evidence-driven diagnostics for saved AI-agent traces.

Public API (everything else is internal and may change):

    from agentlens import analyze_trace
    result = analyze_trace("trace.json", policy="policy.yaml")
    print(result.summary)
    result.write_report("report.md")
"""

__version__ = "0.1.0"

from agentlens.analysis import AnalysisResult, analyze_trace
from agentlens.errors import AgentLensError, ExitCode

__all__ = ["AgentLensError", "AnalysisResult", "ExitCode", "__version__", "analyze_trace"]
