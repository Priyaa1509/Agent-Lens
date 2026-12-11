"""Optional `agentlens.toml` configuration (PRD 8.15).

Precedence: CLI flag > config file > built-in default. A missing config file is
never an error. Unknown keys are errors with a "did you mean" suggestion, so a
typo can never silently change results.
"""

from __future__ import annotations

import difflib
import re
import tomllib
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from agentlens.errors import AgentLensError
from agentlens.ingestion.loader import Limits
from agentlens.schema.finding import Severity

CONFIG_FILE_NAME = "agentlens.toml"
ReportFormat = Literal["md", "json", "html"]
DEFAULT_FORMATS: list[ReportFormat] = ["md", "json", "html"]


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AnalysisSettings(_Section):
    policy: str | None = None
    fail_on: Severity | None = None
    input_format: str | None = None


class OutputSettings(_Section):
    dir: str = "agentlens-reports"
    formats: list[ReportFormat] = Field(default_factory=lambda: list(DEFAULT_FORMATS))


class RedactionSettings(_Section):
    sensitive_fields: list[str] = Field(default_factory=list)
    extra_patterns: list[str] = Field(default_factory=list)
    include_pii: bool = False

    @field_validator("extra_patterns")
    @classmethod
    def _compile(cls, patterns: list[str]) -> list[str]:
        for pattern in patterns:
            try:
                re.compile(pattern)
            except re.error as exc:
                raise ValueError(f"invalid regular expression {pattern!r}: {exc}") from exc
        return patterns


class LimitsSettings(_Section):
    max_file_mb: float = Field(default=50, gt=0)
    max_events: int = Field(default=100_000, gt=0)
    max_field_chars: int = Field(default=1_000_000, gt=0)
    max_depth: int = Field(default=64, gt=0)

    def to_limits(self) -> Limits:
        return Limits(
            max_file_bytes=int(self.max_file_mb * 1024 * 1024),
            max_events=self.max_events,
            max_field_chars=self.max_field_chars,
            max_depth=self.max_depth,
        )


class RulesSettings(_Section):
    disabled: list[str] = Field(default_factory=list)
    params: dict[str, dict[str, int | float | str | bool]] = Field(default_factory=dict)


class Config(_Section):
    analysis: AnalysisSettings = Field(default_factory=AnalysisSettings)
    output: OutputSettings = Field(default_factory=OutputSettings)
    redaction: RedactionSettings = Field(default_factory=RedactionSettings)
    limits: LimitsSettings = Field(default_factory=LimitsSettings)
    rules: RulesSettings = Field(default_factory=RulesSettings)


def _model_at(path: tuple[Any, ...]) -> type[BaseModel] | None:
    model: type[BaseModel] = Config
    for part in path:
        field = model.model_fields.get(str(part))
        annotation = field.annotation if field else None
        if isinstance(annotation, type) and issubclass(annotation, BaseModel):
            model = annotation
        else:
            return None
    return model


def _suggest(loc: tuple[Any, ...]) -> str:
    model = _model_at(loc[:-1])
    if model is None:
        return ""
    close = difflib.get_close_matches(str(loc[-1]), list(model.model_fields), n=1)
    return f" Did you mean '{close[0]}'?" if close else ""


def load_config(path: Path | None = None) -> tuple[Config, dict[str, Any], Path | None]:
    """Return (config, raw file data, path used). Looks for ./agentlens.toml by default."""
    if path is None:
        candidate = Path.cwd() / CONFIG_FILE_NAME
        if not candidate.is_file():
            return Config(), {}, None
        path = candidate
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise AgentLensError("AL-E002", f"{path.name} does not exist", str(path)) from exc
    except tomllib.TOMLDecodeError as exc:
        raise AgentLensError("AL-E030", f"TOML syntax error: {exc}", str(path)) from exc
    try:
        return Config.model_validate(raw), raw, path
    except ValidationError as exc:
        problems = []
        for error in exc.errors():
            loc = tuple(error["loc"])
            key = ".".join(str(p) for p in loc)
            if error["type"] == "extra_forbidden":
                problems.append(f"unknown key '{key}'.{_suggest(loc)}")
            else:
                problems.append(f"{key}: {error['msg']}")
        raise AgentLensError("AL-E030", " ".join(problems), str(path)) from exc


def describe_sources(
    config: Config, raw: dict[str, Any], cli_keys: set[str], config_path: Path | None
) -> list[tuple[str, Any, str]]:
    """Rows of (key, effective value, source) for `agentlens config show`."""
    rows = []
    file_label = CONFIG_FILE_NAME
    if config_path is not None:
        try:
            file_label = str(config_path.resolve().relative_to(Path.cwd().resolve()))
        except ValueError:
            file_label = str(config_path)
    for section_name in Config.model_fields:
        section = getattr(config, section_name)
        for key in type(section).model_fields:
            dotted = f"{section_name}.{key}"
            if dotted in cli_keys:
                source = "CLI flag"
            elif key in raw.get(section_name, {}):
                source = file_label
            else:
                source = "default"
            rows.append((dotted, getattr(section, key), source))
    return rows
