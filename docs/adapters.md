# Trace formats and automatic detection

AgentLens reads 17 trace formats. You never have to say which format a file uses:
every adapter inspects the file and the best match is chosen automatically.

```bash
agentlens adapters                                  # list them
agentlens validate-trace my-export.jsonl            # which format was detected, and what was skipped
agentlens analyze my-export.jsonl --input-format claude-code   # force one if you need to
agentlens convert my-export.jsonl -o generic.json   # convert to the AgentLens generic format
```

In the web UI (`agentlens serve`), the **Format detection** panel shows the chosen adapter
and every candidate's score. The **Formats** page lists all adapters, each with a sample.

## How detection works

1. The file is loaded safely: size, encoding, JSON, and nesting limits are checked first.
2. Every adapter "sniffs" the parsed data and returns a **score from 0 to 100** plus a reason.
   0 means "not my format". Distinctive signatures score high (Claude Code's
   `uuid` + `sessionId` + `message`, OTLP's `resourceSpans`, Hermes session columns: 90-96).
   Loose shapes score low (a bare message list: 60, a loose event list: 30-45).
3. The **highest unique score wins**. If two formats tie for the top score, AgentLens stops
   with AL-E007 and lists them. It never guesses.
4. If nothing matches, AL-E007 lists every format with the reason it was rejected.
5. The chosen adapter converts the records to the [generic schema](trace-schema.md). Then the
   same normalization, validation, and checks run for every format.
6. Anything the adapter skipped, inferred, or generated (IDs, for example) is reported as an
   **AL-W021 adapter note** in Trace quality. Nothing changes silently.

The full candidate list is saved in the JSON report under `analysis.detection` (report schema 1.1).

## Supported formats

| Name | Format | Origin | Detected by |
|---|---|---|---|
| `generic-json` | AgentLens generic JSON | AgentLens | `events` with AgentLens `event_type` values |
| `generic-jsonl` | AgentLens generic JSONL | AgentLens | one generic event per line |
| `otlp-json` | OpenTelemetry OTLP/JSON | AgentLens (from public specs) | `resourceSpans`; reads `gen_ai.*` and OpenInference attributes |
| `agentdebugx-trajectory` | AgentDebugX AgentTrajectory | ported | `trace_id` + events using `tool.call`, `agent.step`, ... |
| `chat-messages` | OpenAI-style chat messages | ported + extended | `messages` list, or a list of `{role, content}` |
| `hermes` | Hermes agent session export | ported | session columns (`source`, `started_at`, `message_count`, ...) next to `messages` |
| `trajdebug` | TrajDebug / TRAJERRBENCH unified | ported | step-indexed messages and `metadata.dataset` + binary `reward` |
| `conversations` | ShareGPT rollouts | ported | `conversations` list |
| `openai-agents-spans` | OpenAI Agents SDK spans | ported + extended | `spans` list, or span objects (`span_data`) |
| `langchain-callbacks` | LangChain / LangGraph callbacks | ported + extended | `on_*` events with `run_id` |
| `crewai-events` | CrewAI event bus log | ported | crew/task/tool_usage event names |
| `claude-code` | Claude Code session JSONL | ported | `user`/`assistant` records with `uuid` + `sessionId` |
| `codex-rollout` | Codex CLI rollout JSONL | ported | `session_meta`, `response_item`, `event_msg` records |
| `openclaw` | OpenClaw session / trajectory | ported | `session` header and `message` rows, or `traceSchema=openclaw-trajectory` |
| `gaia-odr` | GAIA Open Deep Research | ported | `intermediate_steps` and a task `Question` |
| `webshop-pages` | WebShop page log | ported | pages with `url`/`page` and content |
| `event-list` | Loose event list (fallback) | ported | objects with `type` / `event_type` |

"Ported" means the detection rules and field mappings come from
[AgentDebugX](https://github.com/AgentDebugX/AgentDebugX) (MIT; see THIRD_PARTY_NOTICES.md),
rewritten to produce AgentLens events.

## Where AgentLens deliberately differs from AgentDebugX

| Topic | AgentLens behavior | Why |
|---|---|---|
| Failure status | A tool result is `failure` only when the log says so (`is_error`, `success: false`, a non-zero exit code, an `error` field). Hermes/GAIA "looks like an error" text heuristics are kept as `attributes.error_heuristic` plus a note, never as status. | Never invent data (PRD 9.3). |
| OpenAI `tool_calls` | Each call becomes a `tool_call` linked to its `tool` message by `call_id`. | Policy checks need tool names and arguments. |
| Completed tool spans | OTel and OpenAI-Agents tool spans become one self-contained `tool_call` with arguments and output. The output is treated as untrusted content. | Otherwise forbidden tools and injected tool output would be invisible. |
| LangChain start/end | `on_tool_start` / `on_tool_end` share `run_id` and are paired. | Avoids false "missing result" findings. |
| ShareGPT actions | An `Action:` that starts with an environment verb becomes a tool call, and the next observation turn is its result (disclosed in a note). | Matches how these rollouts work. |
| GAIA parsing | Fields are extracted with regular expressions. AgentDebugX uses `ast.literal_eval`. | AgentLens never evaluates trace text. |
| Secrets | Not scrubbed at import; every report, excerpt, and export is redacted instead. | One redaction path for all formats. |
| Runtime hooks | Not included (AgentDebugX's live LangGraph/CrewAI/OpenAI-Agents instrumentation). | AgentLens analyzes saved traces only (PRD non-goal). OSWorld screenshot directories are also not supported. |

## Honesty about samples

Every format has a bundled sample (`src/agentlens/samples/`, used by tests and the UI).
Most are **synthetic**, written in the shape AgentDebugX documents and tests. Two files come
from the AgentDebugX repository, and even its Codex fixture is hand-written. **No adapter has
yet been verified against a real export from the framework itself.** On your first real file,
check the AL-W021 notes and the Format detection panel. Please open an "adapter" issue with a
sanitized sample if something is mis-mapped.

## Adding an adapter

1. Write `sniff(raw) -> Sniff` and `convert(raw) -> Converted` in `src/agentlens/adapters/`.
   Use `EventBuilder` and record anything skipped or inferred in `notes`.
2. Register it in `ADAPTERS` (`src/agentlens/adapters/__init__.py`).
3. Add a sample to `src/agentlens/samples/` and `index.json`. Tests then check it is detected
   as itself and that its report validates.
4. Pick a score that beats looser formats without tying any existing one. The tie test will catch you.
