"""The detector registry: the *only* code a rule file can refer to (PRD EXT-004).

Rule files name a detector from this dict. Nothing is imported dynamically, so a
rule file can never cause arbitrary code to run.
"""

from __future__ import annotations

from agentlens.detectors import evaluation, reliability, security
from agentlens.detectors.base import DetectorSpec

DETECTORS: dict[str, DetectorSpec] = {
    "unresolved_tool_calls": DetectorSpec(reliability.unresolved_tool_calls),
    "orphan_tool_results": DetectorSpec(reliability.orphan_tool_results),
    "retry_observed": DetectorSpec(reliability.retry_observed),
    "possible_loop": DetectorSpec(reliability.possible_loop, {"min_repeats": 3}),
    "earliest_failure": DetectorSpec(reliability.earliest_failure),
    "incomplete_trace": DetectorSpec(reliability.incomplete_trace),
    "required_tools_called": DetectorSpec(evaluation.required_tools_called),
    "expected_order": DetectorSpec(evaluation.expected_order),
    "task_correctness": DetectorSpec(evaluation.task_correctness),
    "prompt_injection_indicator": DetectorSpec(security.prompt_injection_indicator),
    "tool_policy_violation": DetectorSpec(security.tool_policy_violation),
    "sensitive_data_exposure": DetectorSpec(security.sensitive_data_exposure),
    "injection_policy_chain": DetectorSpec(security.injection_policy_chain),
}
