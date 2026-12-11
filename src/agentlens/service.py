"""UI-independent service layer.

Every operation the web UI offers is a plain function here that takes bytes/strings
and returns plain data (dicts, pydantic models, or text). The FastAPI app in
`agentlens.api` is a thin HTTP wrapper around these functions, and the functions
know nothing about HTTP or the UI. That keeps them easy to test directly, and
lets any other front end (CLI, notebook, another service) reuse them.

Nothing here writes to disk or makes network calls.
"""

from __future__ import annotations

import json
from importlib import resources
from typing import Any

from agentlens import __version__
from agentlens.adapters import ADAPTERS
from agentlens.analysis import AnalysisResult, analyze_bytes, load_trace_bytes
from agentlens.config import Config
from agentlens.errors import AgentLensError
from agentlens.explain import explain_code
from agentlens.ingestion.loader import load_raw_bytes
from agentlens.observability.timeline import build_timeline
from agentlens.policy import (
    TEMPLATE_NAMES,
    Policy,
    load_policy_text,
    policy_warnings,
    template_description,
    template_text,
)
from agentlens.reporting import render_report
from agentlens.rules import load_rule_pack
from agentlens.schemas_export import schema_for
from agentlens.security.redaction import Redactor
from agentlens.security.sanitize import SANITIZE_NOTICE, preview_redactions, sanitize_raw

SAMPLES_PACKAGE = "agentlens.samples"


# ---------------------------------------------------------------- catalog
def health() -> dict[str, Any]:
    return {"status": "ok", "version": __version__, "adapters": len(ADAPTERS)}


def list_adapters() -> list[dict[str, str]]:
    return [adapter.describe() for adapter in ADAPTERS]


def list_rules() -> dict[str, Any]:
    pack = load_rule_pack()
    return {
        "pack": f"{pack.pack_id}@{pack.pack_version}",
        "rules": [
            {
                "id": r.id,
                "name": r.name,
                "category": r.category,
                "severity": r.severity,
                "requires_policy": r.requires_policy,
                "description": r.description,
                "explanation": " ".join(r.explanation.split()),
            }
            for r in pack.rules
        ],
    }


def explain(code: str) -> dict[str, str]:
    return {"code": code.strip().upper(), "text": explain_code(code, load_rule_pack())}


def list_policy_templates() -> list[dict[str, str]]:
    return [{"name": n, "description": template_description(n)} for n in TEMPLATE_NAMES]


def get_policy_template(name: str) -> dict[str, str]:
    return {"name": name, "yaml": template_text(name)}


def get_schema(name: str) -> dict[str, Any]:
    return schema_for(name)


def list_samples() -> list[dict[str, str]]:
    index = resources.files(SAMPLES_PACKAGE).joinpath("index.json").read_text(encoding="utf-8")
    return list(json.loads(index))


def get_sample(file_name: str) -> bytes:
    """Return a bundled sample by its file name (only names listed in the index)."""
    allowed = {s["file"] for s in list_samples()} | {"sample-policy.yaml"}
    if file_name not in allowed:
        raise AgentLensError("AL-E002", f"No bundled sample named {file_name!r}", "samples")
    return resources.files(SAMPLES_PACKAGE).joinpath(file_name).read_bytes()


# ---------------------------------------------------------------- policies
def resolve_policy(
    policy_text: str | None = None, policy_name: str | None = None, template: str | None = None
) -> tuple[Policy | None, str | None]:
    """A policy from uploaded text, or from a bundled template name, or none."""
    if policy_text is not None and template is not None:
        raise AgentLensError(
            "AL-E031",
            "Give either a policy file or a policy template, not both",
            "policy / policy_template",
        )
    if policy_text is not None:
        name = policy_name or "policy.yaml"
        return load_policy_text(policy_text, name), name
    if template is not None:
        return load_policy_text(template_text(template), f"{template}.yaml"), f"{template}.yaml"
    return None, None


def validate_policy(
    policy_text: str,
    policy_name: str = "policy.yaml",
    trace: bytes | None = None,
    trace_name: str = "trace.json",
) -> dict[str, Any]:
    policy = load_policy_text(policy_text, policy_name)
    observed = None
    if trace is not None:
        events = load_trace_bytes(trace, trace_name).trace.events
        observed = {e.tool_name for e in events if e.tool_name} | {e.name for e in events if e.name}
    return {
        "valid": True,
        "policy": policy.model_dump(),
        "warnings": policy_warnings(policy, observed),
    }


# ---------------------------------------------------------------- traces
def detect(
    content: bytes, filename: str, input_format: str | None = None, config: Config | None = None
) -> dict[str, Any]:
    """Detect the format and normalize, without running any rules."""
    normalized = load_trace_bytes(content, filename, config, input_format)
    timeline = build_timeline(normalized.trace)
    issues = [*normalized.issues, *timeline.issues]
    return {
        "detection": normalized.detection,
        "trace": {
            "trace_id": normalized.trace.trace_id,
            "framework": normalized.trace.source.framework,
            "event_count": len(normalized.trace.events),
        },
        "quality_issues": [issue.model_dump() for issue in issues],
    }


def analyze(
    content: bytes,
    filename: str,
    *,
    policy_text: str | None = None,
    policy_name: str | None = None,
    policy_template: str | None = None,
    input_format: str | None = None,
    config: Config | None = None,
) -> AnalysisResult:
    policy, name = resolve_policy(policy_text, policy_name, policy_template)
    return analyze_bytes(
        content, filename, policy=policy, policy_name=name, config=config, input_format=input_format
    )


def render(result: AnalysisResult, fmt: str) -> str:
    return render_report(result.report, fmt)


def convert(
    content: bytes, filename: str, input_format: str | None = None, config: Config | None = None
) -> dict[str, Any]:
    """Convert any supported format to the AgentLens generic JSON format.

    The result can be fed back to AgentLens (or shared) and is detected as generic-json.
    Values are not redacted here; use `sanitize` before sharing.
    """
    normalized = load_trace_bytes(content, filename, config, input_format)
    trace = normalized.trace
    events = []
    for event in trace.events:
        data = event.model_dump(
            mode="json", exclude={"source_index", "raw_timestamp"}, exclude_none=True
        )
        if event.raw_timestamp is not None:
            data["timestamp"] = event.raw_timestamp
        if not data.get("attributes"):
            data.pop("attributes", None)
        events.append(data)
    return {
        "schema_version": trace.schema_version,
        "trace_id": trace.trace_id,
        "source": {"format": "generic-json", "framework": trace.source.framework},
        "metadata": {**trace.metadata, "converted_from": trace.source.format},
        "events": events,
    }


def _redactor(config: Config | None, include_pii: bool) -> Redactor:
    config = config or Config()
    return Redactor(
        config.redaction.sensitive_fields,
        config.redaction.extra_patterns,
        include_pii=include_pii or config.redaction.include_pii,
    )


def redact_preview(
    content: bytes, filename: str, include_pii: bool = False, config: Config | None = None
) -> dict[str, Any]:
    raw = load_raw_bytes(content, filename, (config or Config()).limits.to_limits())
    hits = preview_redactions(raw, _redactor(config, include_pii))
    return {
        "count": len(hits),
        "hits": [
            {
                "kind": h.kind,
                "location": h.location,
                "length": h.length,
                "placeholder": h.placeholder,
            }
            for h in hits
        ],
        "notice": SANITIZE_NOTICE,
    }


def sanitize(
    content: bytes, filename: str, include_pii: bool = False, config: Config | None = None
) -> dict[str, Any]:
    raw = load_raw_bytes(content, filename, (config or Config()).limits.to_limits())
    redactor = _redactor(config, include_pii)
    text = sanitize_raw(raw, redactor)
    return {
        "content": text,
        "replaced": len(redactor.hits),
        "kind": raw.kind,
        "notice": SANITIZE_NOTICE,
    }
