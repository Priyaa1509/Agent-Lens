# Error and warning codes

Generated from `src/agentlens/errors.py` by `python scripts/gen_error_docs.py`. Do not edit by hand.

Every error message has four parts: **what** went wrong, **where**, **why** it matters,
and what to try **next**. Run `agentlens explain <code>` for the same text in your terminal.

## Errors (analysis stops)

| Code | Title | Exit code | Why it matters | What to try |
|---|---|---|---|---|
| AL-E001 | Invalid JSON | 2 | AgentLens can only analyze traces it can parse completely. | Fix the JSON syntax at the reported position, or check the file is not truncated. |
| AL-E002 | File not found or unreadable | 2 | The input file is needed to run the command. | Check the path and spelling, and that you have permission to read the file. |
| AL-E003 | File too large | 2 | Size limits protect your machine from running out of memory. | Split the trace, or raise [limits] max_file_mb in agentlens.toml if you trust the file. |
| AL-E004 | Too many events | 2 | Event-count limits keep analysis fast and memory use bounded. | Analyze a smaller trace, or raise [limits] max_events in agentlens.toml. |
| AL-E005 | Field too long | 2 | Very long fields usually indicate a corrupted or hostile file. | Inspect the reported field, or raise [limits] max_field_chars in agentlens.toml. |
| AL-E006 | Nesting too deep | 2 | Deeply nested data can crash parsers and is not a normal trace shape. | Check how the trace was exported; flatten deeply nested attributes. |
| AL-E007 | Trace format not recognized | 2 | AgentLens never guesses a format, because a wrong guess silently mis-parses data. | Convert the file to the generic schema (docs/trace-schema.md), or force a format with --input-format. |
| AL-E008 | Invalid trace structure | 2 | Events that do not match the trace schema cannot be analyzed reliably. | Fix the reported field so it matches docs/trace-schema.md, then run `agentlens validate-trace`. |
| AL-E009 | File is not valid UTF-8 | 2 | Trace text must be decoded exactly; a wrong encoding corrupts evidence. | Re-save or re-export the file as UTF-8. |
| AL-E020 | Policy file could not be parsed | 2 | Without a readable policy, policy checks cannot run. | Fix the YAML syntax at the reported line, or start again from `agentlens init --template minimal`. |
| AL-E021 | Policy file is invalid | 2 | A policy with unknown or malformed fields might not mean what you expect. | Fix the reported field; see docs/policies.md or run `agentlens policy validate`. |
| AL-E030 | Invalid configuration | 2 | Unknown or malformed settings are rejected so typos never silently change results. | Fix agentlens.toml, then check the result with `agentlens config show`. |
| AL-E031 | Invalid command option | 2 | The command cannot run with this option value. | Run the command with --help to see the accepted values. |
| AL-E040 | Output file already exists | 4 | AgentLens never silently overwrites files. | Choose another --output path, or pass --force to overwrite. |
| AL-E041 | Output could not be written | 4 | The report or file was not saved, so there is nothing to review. | Check the folder exists and is writable, and that the file is not open elsewhere. |
| AL-E042 | Output would overwrite the input | 4 | Your original trace must never be modified. | Choose a different --output path. |
| AL-E050 | Unknown policy template | 2 | Only the bundled templates can be copied. | Run `agentlens policy templates` to list them. |
| AL-E051 | Unknown code | 2 | `agentlens explain` only knows rule, finding, warning, and error codes. | Use a code from a report (for example SEC-002 or SEC-002.1) or run `agentlens rules list`. |
| AL-E060 | Invalid rule pack | 2 | Rules configure reviewed detectors; an invalid rule could silently skip checks. | Fix the reported rule; see docs/rule-packs.md. |
| AL-E070 | Invalid benchmark case | 2 | Benchmark scores are only meaningful when every case is well formed. | Fix the case folder so it has trace.json and a valid expected.yaml (CONTRIBUTING.md). |
| AL-E090 | Internal error | 3 | AgentLens hit a bug, so no result was produced rather than a possibly wrong one. | Re-run with --debug and open an issue with the (sanitized) output. |

## Trace-quality warnings (analysis continues)

These describe the input file, not the agent. They appear in the report's Trace quality section.

| Code | Title | Meaning |
|---|---|---|
| AL-W010 | Invalid timestamp | A timestamp could not be read as ISO 8601 (for example 2026-12-11T10:00:00Z). The original value is kept, but this event cannot be placed in time. |
| AL-W011 | Duplicate event ID | Two events share an ID, so evidence links would be ambiguous. AgentLens renames later copies (adds ~2, ~3, ...) and records the original ID in attributes. |
| AL-W012 | Parent reference not found | An event names a parent_event_id that does not exist in the trace. The exporter may have dropped events, so relationships are incomplete. |
| AL-W013 | Events out of time order in the file | Timestamps go backwards in file order. The timeline is sorted by timestamp, but the exporter's ordering may be unreliable. |
| AL-W014 | Unmapped field preserved | A field is not part of the AgentLens schema. It was kept under attributes so no data is lost, but no check uses it. |
| AL-W015 | Generated identifier | An ID was missing, so AgentLens generated a deterministic one. Findings cite the generated ID; it does not exist in the original file. |
| AL-W016 | Timeline uses file order | Not every event has a usable timestamp, so events are shown in file order. Durations and timing-based conclusions are limited. |
| AL-W017 | Unrecognized value | A field such as event_type, actor, or status has a value AgentLens does not know. It was treated as 'unknown' and the original value kept in attributes. |
| AL-W019 | Invalid field value | A field has the wrong type (for example text where a number is expected). The value was moved to attributes and the field treated as missing. |
| AL-W020 | Tool call without tool name | A tool_call event has no tool_name, so policy and pairing checks cannot use it. |
| AL-W021 | Adapter note | The format adapter skipped records that are not agent actions, generated IDs, or applied a documented mapping rule. The note says exactly what, so nothing changes silently. |

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Analysis succeeded; no `--fail-on` threshold breached |
| 1 | Analysis succeeded; `--fail-on` threshold breached |
| 2 | Invalid input (trace, format, policy, config, or command option) |
| 3 | Analysis could not complete (internal error) |
| 4 | Output could not be written (exists without `--force`, or would overwrite the input) |
