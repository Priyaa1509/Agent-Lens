# Generic trace schema (version 1.0)

The machine-readable version is [`schemas/trace.schema.json`](../schemas/trace.schema.json)
(this is the *normalized* form AgentLens builds internally). Input files may be:

- **JSON object**: `{"schema_version": "1.0", "trace_id": "...", "metadata": {...}, "events": [ ... ]}`
- **JSON list**: `[ {event}, {event}, ... ]`
- **JSONL**: one event object per line (`.jsonl` or `.ndjson`, or detected automatically)

## Event fields

| Field | Required | Meaning |
|---|---|---|
| `event_type` | **yes** | `user_input`, `model_call`, `tool_call`, `tool_result`, `retrieval`, `handoff`, `error`, `retry`, `final`. Anything else becomes `unknown` (AL-W017). |
| `event_id` | recommended | Stable ID. If missing, `gen-0001`-style IDs are generated (AL-W015). Duplicates get `~2` (AL-W011). |
| `parent_event_id` | no | Parent event; a `tool_result` should point at its `tool_call`. |
| `timestamp` | no | ISO 8601 text, for example `2026-12-11T10:00:00Z`. Numbers are *not* guessed (AL-W010). |
| `actor` | no | `agent`, `tool`, `user`, `system`, `unknown` |
| `name` | no | Human-readable name |
| `input` / `output` | no | Any JSON value |
| `tool_name` | no | Tool name (needed for policy checks) |
| `tool_arguments` | no | Any JSON value |
| `status` | no | `success`, `failure`, `pending`, `unknown` |
| `duration_ms` | no | Non-negative number |
| `attributes` | no | Object. Use `trust_level: "untrusted"` or `"trusted"` to mark content, and `call_id` to link calls and results. |

Any other field is **kept** under `attributes` and listed as AL-W014. Nothing is dropped.

## Rules AgentLens follows

- **Missing stays missing.** Absent timestamps, statuses, and durations are never filled in.
- **Ordering.** If every event has a comparable timestamp, events are sorted by
  timestamp, with ties broken by file position. Otherwise file order is used (AL-W016).
- **Duration.** `metadata.ended_at - metadata.started_at` if both exist, else last event
  timestamp minus first event timestamp, else "not calculated".
- **Tool-call pairing.** A `tool_result` matches a `tool_call` by (1) `parent_event_id`
  or matching `attributes.call_id`, else (2) the earliest earlier unmatched call with the
  *same* `tool_name`. A nameless result is matched only if exactly one call is waiting.
  A call that has its own `output`, or a `status` of `success`/`failure`, needs no result event.
- **Untrusted content.** `retrieval` and `tool_result` outputs are treated as untrusted,
  as is anything with `attributes.trust_level: "untrusted"`. Content marked `"trusted"`
  is not scanned for injection indicators.
- **Repeats.** Two calls are "identical" when the tool name matches and the arguments match
  after sorting keys, lowercasing text, and collapsing whitespace.

## Limits (configurable in `agentlens.toml` under `[limits]`)

| Setting | Default |
|---|---|
| `max_file_mb` | 50 |
| `max_events` | 100000 |
| `max_field_chars` | 1000000 |
| `max_depth` | 64 |
