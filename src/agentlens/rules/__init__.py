"""Rule packs: versioned, declarative configuration for registered detectors (PRD 8.8, 11)."""

from __future__ import annotations

from importlib import resources
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from agentlens.errors import AgentLensError
from agentlens.schema.finding import Category, Severity
from agentlens.yaml_util import load_yaml, raise_validation_error

ParamValue = int | float | str | bool


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=r"^[A-Z]{3}-\d{3}$")
    name: str
    category: Category
    severity: Severity
    detector: str
    description: str
    evidence_requirements: list[str]
    limitations: list[str]
    recommendations: list[str]
    explanation: str
    enabled_by_default: bool = True
    requires_policy: bool = False
    params: dict[str, ParamValue] = Field(default_factory=dict)


class RulePack(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: str
    pack_id: str
    pack_version: str
    rules: list[Rule]

    @field_validator("schema_version")
    @classmethod
    def _supported(cls, value: str) -> str:
        if not value.startswith("1."):
            raise ValueError(f"unsupported rule-pack schema_version {value!r}")
        return value

    @model_validator(mode="after")
    def _unique_ids(self) -> RulePack:
        ids = [rule.id for rule in self.rules]
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        if dupes:
            raise ValueError(f"duplicate rule ids: {', '.join(dupes)}")
        return self

    def get(self, rule_id: str) -> Rule | None:
        return next((rule for rule in self.rules if rule.id == rule_id), None)


def load_rule_pack(path: Path | None = None) -> RulePack:
    """Load and validate a rule pack (the bundled baseline when `path` is None).

    Detector names are checked against the registry here, so an unknown detector
    fails before any analysis runs (PRD EXT-002, EXT-005).
    """
    from agentlens.detectors import DETECTORS  # local import avoids a cycle

    if path is None:
        source = resources.files("agentlens.rules").joinpath("packs", "baseline.yaml")
        with resources.as_file(source) as real_path:
            data, node = load_yaml(Path(real_path), "AL-E060")
            path = Path("baseline.yaml")
    else:
        data, node = load_yaml(path, "AL-E060")
    if not isinstance(data, dict):
        raise AgentLensError("AL-E060", "A rule pack must be a YAML mapping", str(path))
    try:
        pack = RulePack.model_validate(data)
    except ValidationError as exc:
        raise_validation_error(exc, path, node, "AL-E060")
        raise
    for index, rule in enumerate(pack.rules):
        spec = DETECTORS.get(rule.detector)
        if spec is None:
            raise AgentLensError(
                "AL-E060",
                f"Rule {rule.id} uses unknown detector {rule.detector!r}",
                f"{path} at rules[{index}].detector",
                f"Use a registered detector: {', '.join(sorted(DETECTORS))}.",
            )
        check_params(rule.id, rule.params, spec.defaults, f"{path} at rules[{index}].params")
    return pack


def check_params(
    rule_id: str, params: dict[str, Any], defaults: dict[str, Any], where: str
) -> None:
    """Reject unknown detector parameters and wrong types."""
    for key, value in params.items():
        if key not in defaults:
            known = ", ".join(sorted(defaults)) or "none"
            raise AgentLensError(
                "AL-E060", f"Rule {rule_id} has unknown parameter {key!r} (known: {known})", where
            )
        if type(value) is not type(defaults[key]):
            raise AgentLensError(
                "AL-E060",
                f"Rule {rule_id} parameter {key!r} must be {type(defaults[key]).__name__}",
                where,
            )
