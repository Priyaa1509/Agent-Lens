"""Stable error codes and the single project exception type.

Why this module exists: every user-facing error must say *what* went wrong,
*where*, *why it matters*, and *what to try next*, and carry a stable code
(PRD FR-005, STB-006). Keeping the catalog in one place lets `agentlens explain`
and the docs use the same text, and lets a test check every code.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum


class ExitCode(IntEnum):
    """Process exit codes (PRD Section 19.3)."""

    OK = 0
    THRESHOLD_BREACHED = 1
    INVALID_INPUT = 2
    ANALYSIS_FAILED = 3
    OUTPUT_FAILED = 4


@dataclass(frozen=True)
class ErrorSpec:
    """Catalog entry: the fixed parts of an error message."""

    code: str
    title: str
    why: str
    next_step: str
    exit_code: ExitCode


_SPECS: list[ErrorSpec] = [
    ErrorSpec(
        "AL-E001",
        "Invalid JSON",
        "AgentLens can only analyze traces it can parse completely.",
        "Fix the JSON syntax at the reported position, or check the file is not truncated.",
        ExitCode.INVALID_INPUT,
    ),
    ErrorSpec(
        "AL-E002",
        "File not found or unreadable",
        "The input file is needed to run the command.",
        "Check the path and spelling, and that you have permission to read the file.",
        ExitCode.INVALID_INPUT,
    ),
    ErrorSpec(
        "AL-E003",
        "File too large",
        "Size limits protect your machine from running out of memory.",
        "Split the trace, or raise [limits] max_file_mb in agentlens.toml if you trust the file.",
        ExitCode.INVALID_INPUT,
    ),
    ErrorSpec(
        "AL-E004",
        "Too many events",
        "Event-count limits keep analysis fast and memory use bounded.",
        "Analyze a smaller trace, or raise [limits] max_events in agentlens.toml.",
        ExitCode.INVALID_INPUT,
    ),
    ErrorSpec(
        "AL-E005",
        "Field too long",
        "Very long fields usually indicate a corrupted or hostile file.",
        "Inspect the reported field, or raise [limits] max_field_chars in agentlens.toml.",
        ExitCode.INVALID_INPUT,
    ),
    ErrorSpec(
        "AL-E006",
        "Nesting too deep",
        "Deeply nested data can crash parsers and is not a normal trace shape.",
        "Check how the trace was exported; flatten deeply nested attributes.",
        ExitCode.INVALID_INPUT,
    ),
    ErrorSpec(
        "AL-E007",
        "Trace format not recognized",
        "AgentLens never guesses a format, because a wrong guess silently mis-parses data.",
        "Convert the file to the generic schema (docs/trace-schema.md), "
        "or force a format with --input-format.",
        ExitCode.INVALID_INPUT,
    ),
    ErrorSpec(
        "AL-E008",
        "Invalid trace structure",
        "Events that do not match the trace schema cannot be analyzed reliably.",
        "Fix the reported field so it matches docs/trace-schema.md, "
        "then run `agentlens validate-trace`.",
        ExitCode.INVALID_INPUT,
    ),
    ErrorSpec(
        "AL-E009",
        "File is not valid UTF-8",
        "Trace text must be decoded exactly; a wrong encoding corrupts evidence.",
        "Re-save or re-export the file as UTF-8.",
        ExitCode.INVALID_INPUT,
    ),
    ErrorSpec(
        "AL-E020",
        "Policy file could not be parsed",
        "Without a readable policy, policy checks cannot run.",
        "Fix the YAML syntax at the reported line, or start again from "
        "`agentlens init --template minimal`.",
        ExitCode.INVALID_INPUT,
    ),
    ErrorSpec(
        "AL-E021",
        "Policy file is invalid",
        "A policy with unknown or malformed fields might not mean what you expect.",
        "Fix the reported field; see docs/policies.md or run `agentlens policy validate`.",
        ExitCode.INVALID_INPUT,
    ),
    ErrorSpec(
        "AL-E030",
        "Invalid configuration",
        "Unknown or malformed settings are rejected so typos never silently change results.",
        "Fix agentlens.toml, then check the result with `agentlens config show`.",
        ExitCode.INVALID_INPUT,
    ),
    ErrorSpec(
        "AL-E031",
        "Invalid command option",
        "The command cannot run with this option value.",
        "Run the command with --help to see the accepted values.",
        ExitCode.INVALID_INPUT,
    ),
    ErrorSpec(
        "AL-E040",
        "Output file already exists",
        "AgentLens never silently overwrites files.",
        "Choose another --output path, or pass --force to overwrite.",
        ExitCode.OUTPUT_FAILED,
    ),
    ErrorSpec(
        "AL-E041",
        "Output could not be written",
        "The report or file was not saved, so there is nothing to review.",
        "Check the folder exists and is writable, and that the file is not open elsewhere.",
        ExitCode.OUTPUT_FAILED,
    ),
    ErrorSpec(
        "AL-E042",
        "Output would overwrite the input",
        "Your original trace must never be modified.",
        "Choose a different --output path.",
        ExitCode.OUTPUT_FAILED,
    ),
    ErrorSpec(
        "AL-E050",
        "Unknown policy template",
        "Only the bundled templates can be copied.",
        "Run `agentlens policy templates` to list them.",
        ExitCode.INVALID_INPUT,
    ),
    ErrorSpec(
        "AL-E051",
        "Unknown code",
        "`agentlens explain` only knows rule, finding, warning, and error codes.",
        "Use a code from a report (for example SEC-002 or SEC-002.1) "
        "or run `agentlens rules list`.",
        ExitCode.INVALID_INPUT,
    ),
    ErrorSpec(
        "AL-E060",
        "Invalid rule pack",
        "Rules configure reviewed detectors; an invalid rule could silently skip checks.",
        "Fix the reported rule; see docs/rule-packs.md.",
        ExitCode.INVALID_INPUT,
    ),
    ErrorSpec(
        "AL-E070",
        "Invalid benchmark case",
        "Benchmark scores are only meaningful when every case is well formed.",
        "Fix the case folder so it has trace.json and a valid expected.yaml (CONTRIBUTING.md).",
        ExitCode.INVALID_INPUT,
    ),
    ErrorSpec(
        "AL-E090",
        "Internal error",
        "AgentLens hit a bug, so no result was produced rather than a possibly wrong one.",
        "Re-run with --debug and open an issue with the (sanitized) output.",
        ExitCode.ANALYSIS_FAILED,
    ),
]

ERROR_CATALOG: dict[str, ErrorSpec] = {spec.code: spec for spec in _SPECS}


class AgentLensError(Exception):
    """The one exception type shown to users.

    `what` and `where` are supplied at the raise site; `why` and the default
    next step come from the catalog so wording stays consistent.
    """

    def __init__(
        self,
        code: str,
        what: str,
        where: str | None = None,
        next_step: str | None = None,
    ) -> None:
        if code not in ERROR_CATALOG:
            raise KeyError(f"Unknown error code {code!r}; add it to ERROR_CATALOG")
        self.spec = ERROR_CATALOG[code]
        self.code = code
        self.what = what
        self.where = where or "(not applicable)"
        self.next_step = next_step or self.spec.next_step
        super().__init__(f"{code}: {what}")

    @property
    def exit_code(self) -> ExitCode:
        return self.spec.exit_code

    def render(self) -> str:
        """Return the fixed four-part message (what / where / why / next)."""
        return (
            f"Error {self.code}: {self.spec.title}\n"
            f"  What:  {self.what}\n"
            f"  Where: {self.where}\n"
            f"  Why:   {self.spec.why}\n"
            f"  Next:  {self.next_step}"
        )


# Trace-quality warnings. These describe the *input*, not the agent's behavior,
# and never stop analysis. Each entry: code -> (title, plain-language explanation).
WARNING_CATALOG: dict[str, tuple[str, str]] = {
    "AL-W010": (
        "Invalid timestamp",
        "A timestamp could not be read as ISO 8601 (for example 2026-12-11T10:00:00Z). "
        "The original value is kept, but this event cannot be placed in time.",
    ),
    "AL-W011": (
        "Duplicate event ID",
        "Two events share an ID, so evidence links would be ambiguous. AgentLens renames "
        "later copies (adds ~2, ~3, ...) and records the original ID in attributes.",
    ),
    "AL-W012": (
        "Parent reference not found",
        "An event names a parent_event_id that does not exist in the trace. The exporter "
        "may have dropped events, so relationships are incomplete.",
    ),
    "AL-W013": (
        "Events out of time order in the file",
        "Timestamps go backwards in file order. The timeline is sorted by timestamp, but the "
        "exporter's ordering may be unreliable.",
    ),
    "AL-W014": (
        "Unmapped field preserved",
        "A field is not part of the AgentLens schema. It was kept under attributes so no "
        "data is lost, but no check uses it.",
    ),
    "AL-W015": (
        "Generated identifier",
        "An ID was missing, so AgentLens generated a deterministic one. Findings cite the "
        "generated ID; it does not exist in the original file.",
    ),
    "AL-W016": (
        "Timeline uses file order",
        "Not every event has a usable timestamp, so events are shown in file order. "
        "Durations and timing-based conclusions are limited.",
    ),
    "AL-W017": (
        "Unrecognized value",
        "A field such as event_type, actor, or status has a value AgentLens does not know. "
        "It was treated as 'unknown' and the original value kept in attributes.",
    ),
    "AL-W019": (
        "Invalid field value",
        "A field has the wrong type (for example text where a number is expected). The value "
        "was moved to attributes and the field treated as missing.",
    ),
    "AL-W020": (
        "Tool call without tool name",
        "A tool_call event has no tool_name, so policy and pairing checks cannot use it.",
    ),
    "AL-W021": (
        "Adapter note",
        "The format adapter skipped records that are not agent actions, generated IDs, or applied "
        "a documented mapping rule. The note says exactly what, so nothing changes silently.",
    ),
}
