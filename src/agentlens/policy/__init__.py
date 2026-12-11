"""Tool policies: which tools an agent may, must, or must never use (PRD 8.11)."""

from __future__ import annotations

from importlib import resources
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from agentlens.errors import AgentLensError
from agentlens.schema import POLICY_FORMAT_VERSION
from agentlens.yaml_util import load_yaml, parse_yaml_text, raise_validation_error

TEMPLATE_NAMES = ("minimal", "read-only-agent", "customer-support")


class Policy(BaseModel):
    """A user-supplied tool policy. Unknown fields are errors, so typos never pass silently.

    `allowed_tools` is optional on purpose: `None` means "no allowlist", which is
    different from an empty list meaning "no tools allowed at all".
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: str
    policy_id: str
    description: str = ""
    allowed_tools: list[str] | None = None
    forbidden_tools: list[str] = Field(default_factory=list)
    required_tools: list[str] = Field(default_factory=list)
    expected_order: list[str] = Field(default_factory=list)
    sensitive_fields: list[str] = Field(default_factory=list)

    @field_validator("schema_version")
    @classmethod
    def _supported_version(cls, value: str) -> str:
        if not value.startswith("1."):
            raise ValueError(
                f"unsupported policy schema_version {value!r}; this AgentLens reads 1.x"
            )
        return value


def load_policy(path: Path) -> Policy:
    data, node = load_yaml(path, "AL-E020")
    return _validate_policy(data, node, path)


def load_policy_text(text: str, name: str = "policy.yaml") -> Policy:
    """Parse a policy from text (an upload or a template) with the same strict checks."""
    data, node = parse_yaml_text(text, name, "AL-E020")
    return _validate_policy(data, node, Path(name))


def _validate_policy(data: Any, node: Any, path: Path) -> Policy:
    if not isinstance(data, dict):
        raise AgentLensError(
            "AL-E021", "A policy must be a YAML mapping (key: value pairs)", str(path)
        )
    try:
        return Policy.model_validate(data)
    except ValidationError as exc:
        raise_validation_error(exc, path, node, "AL-E021")
        raise  # unreachable; keeps type checkers happy


def policy_warnings(policy: Policy, observed_tools: set[str] | None = None) -> list[str]:
    """Common mistakes that are valid YAML but probably not what the author meant."""
    warnings: list[str] = []
    allowed = set(policy.allowed_tools or [])
    forbidden = set(policy.forbidden_tools)
    for tool in sorted(allowed & forbidden):
        warnings.append(f"'{tool}' is listed as both allowed and forbidden; forbidden wins.")
    for tool in sorted(set(policy.required_tools) & forbidden):
        warnings.append(f"'{tool}' is both required and forbidden; every run will fail a check.")
    if policy.allowed_tools is not None:
        for tool in sorted(set(policy.required_tools) - allowed):
            warnings.append(f"Required tool '{tool}' is not in allowed_tools.")
    for name, values in (
        ("allowed_tools", policy.allowed_tools or []),
        ("forbidden_tools", policy.forbidden_tools),
        ("required_tools", policy.required_tools),
    ):
        dupes = sorted({v for v in values if values.count(v) > 1})
        if dupes:
            warnings.append(f"{name} lists {', '.join(dupes)} more than once.")
    if observed_tools is not None:
        named = allowed | forbidden | set(policy.required_tools) | set(policy.expected_order)
        for tool in sorted(named - observed_tools):
            warnings.append(
                f"'{tool}' never appears in the provided trace (typo, or unused tool?)."
            )
    return warnings


def template_text(name: str) -> str:
    if name not in TEMPLATE_NAMES:
        raise AgentLensError(
            "AL-E050",
            f"No template named {name!r}",
            "--template",
            f"Choose one of: {', '.join(TEMPLATE_NAMES)}.",
        )
    return (
        resources.files("agentlens.policy")
        .joinpath("templates", f"{name}.yaml")
        .read_text(encoding="utf-8")
    )


def template_description(name: str) -> str:
    """First comment line of a template, used by `agentlens policy templates`."""
    for line in template_text(name).splitlines():
        if line.startswith("#"):
            return line.lstrip("# ").strip()
    return ""


__all__ = [
    "POLICY_FORMAT_VERSION",
    "TEMPLATE_NAMES",
    "Policy",
    "load_policy",
    "load_policy_text",
    "policy_warnings",
]
