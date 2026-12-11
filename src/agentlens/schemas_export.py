"""Generate the published JSON Schemas from the Pydantic models (PRD CI-003, 9.3).

The committed copies in `schemas/` are checked against these by a test, so the
published contract cannot drift from the code.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from agentlens.config import Config
from agentlens.errors import AgentLensError
from agentlens.policy import Policy
from agentlens.rules import RulePack
from agentlens.schema.report import Report
from agentlens.schema.trace import Trace

SCHEMAS: dict[str, tuple[type[BaseModel], str]] = {
    "report": (Report, "AgentLens report"),
    "trace": (Trace, "AgentLens normalized trace"),
    "policy": (Policy, "AgentLens tool policy"),
    "rule-pack": (RulePack, "AgentLens rule pack"),
    "config": (Config, "AgentLens agentlens.toml configuration"),
}


def schema_for(name: str) -> dict[str, Any]:
    if name not in SCHEMAS:
        raise AgentLensError(
            "AL-E031",
            f"Unknown schema {name!r}",
            "agentlens schema",
            f"Use one of: {', '.join(SCHEMAS)}.",
        )
    model, title = SCHEMAS[name]
    schema = model.model_json_schema()
    schema["title"] = title
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    return schema
