# AgentLens

**Local-first, evidence-driven diagnostics for saved AI-agent traces.**

AgentLens reads a trace your agent already produced (JSON or JSONL), rebuilds the
timeline, runs reliability, policy, and security checks, and writes a report where
every finding points at the exact events that support it. It runs offline, needs no
account, database, Docker, or API key, and never executes anything found in a trace.

> Status: 0.1.0, pre-release. Not yet published to PyPI; install from source (below).
> "AgentLens" is a working name, pending a name check.

## What a report looks like

```text
At a glance
- Result: 4 finding(s) (1 high, 2 low, 1 info): 2 reliability, 2 security
- Trace completeness: complete
- Next step: Review evt-011 (Tool policy violation, SEC-002.1). Review this tool call against your policy, ...

  HIGH     SEC-002.1 Tool policy violation  (evt-011)
  LOW      RLB-005.1 Earliest observed failure  (evt-006)
  LOW      SEC-001.1 Possible prompt-injection indicator  (evt-009)
  INFO     RLB-003.1 Retry after failure  (evt-005, evt-007)
```

That is the bundled demo. The injection-like phrase is **low** because it is quoted in a
security note, while calling a forbidden tool is **high**. AgentLens separates
*suspicious input* from an *unsafe action*, and never claims one caused the other
without saying so.

Every run writes three reports:

- **Markdown**: readable in an editor or on GitHub.
- **JSON**: for scripts and CI. It validates against [`schemas/report.schema.json`](schemas/report.schema.json).
- **HTML**: an interactive, single-file viewer that works offline. You can filter findings,
  click an evidence ID to jump to that event in the timeline, browse checks and
  trace-quality warnings, and switch between light and dark themes. It makes no network
  requests.

## Quickstart (about five minutes)

```bash
git clone <this repository> agentlens && cd agentlens
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
python -m pip install -e .
agentlens demo
```

Then try it on the bundled examples, or on your own trace:

<!-- docs-test:start -->
```bash
agentlens demo
agentlens analyze examples/traces/injection-chain.json --policy examples/policies/example-policy.yaml
agentlens ui examples/traces/retry-loop.jsonl
agentlens explain SEC-004
agentlens init --template minimal
```
<!-- docs-test:end -->

## Any trace format, detected automatically

AgentLens reads **17 formats**: its own generic JSON/JSONL, OpenTelemetry OTLP/JSON
(GenAI and OpenInference attributes), OpenAI-style chat messages (with `tool_calls`),
OpenAI Agents SDK spans, LangChain/LangGraph callbacks, CrewAI events, Claude Code sessions,
Codex rollouts, OpenClaw, Hermes, TrajDebug, ShareGPT rollouts, GAIA Open Deep Research,
WebShop, AgentDebugX trajectories, and loose event lists. Most of these adapters are ported
from [AgentDebugX](https://github.com/AgentDebugX/AgentDebugX) (MIT).

You don't choose a format. Every adapter scores the file, the best unique match wins, and the
report (and the web UI) shows *why*: every candidate's score and reason. Anything an adapter
skipped is reported as an AL-W021 note. See [docs/adapters.md](docs/adapters.md).

## Web UI and HTTP API

```bash
python -m pip install -e ".[server]"
agentlens serve --open          # http://127.0.0.1:8000/   (API docs: /api/docs)
```

The app has a left sidebar (Analyze, Runs, Formats, Rules, Policies). Drop in a trace or pick a
bundled sample for any format, follow the five-stage pipeline (read, detect, normalize, check,
report), and land on a run page with an Overview of charts, a "Needs attention" list, and tabs
for findings, timeline, checks, trace quality, and format detection. Toasts and dialogs flag
anything that needs attention, and you can download reports, a converted trace, or a sanitized
copy. The UI is a static client of a FastAPI backend (`/api/v1/...`), which wraps a UI-independent
service layer, so every feature can be tested over HTTP or called directly in Python.
Nothing is stored, and the server binds to localhost. See [docs/api.md](docs/api.md).

## Commands

| Command | What it does |
|---|---|
| `agentlens demo` | Full report on a bundled example. Offline, zero config. |
| `agentlens analyze TRACE [--policy P] [--fail-on high]` | Analyze a trace and write md/json/html reports |
| `agentlens ui TRACE` | Open the interactive HTML report in your browser |
| `agentlens serve [--open] [--no-ui]` | Start the local web UI and HTTP API (needs `[server]`) |
| `agentlens adapters` | List the supported trace formats |
| `agentlens convert TRACE -o OUT` | Convert any supported format to AgentLens generic JSON |
| `agentlens inspect TRACE` | Compact timeline in the terminal |
| `agentlens validate-trace TRACE` | Check a trace loads, and list quality warnings |
| `agentlens explain CODE` | Plain-language explanation of a rule, finding, warning, or error |
| `agentlens init [--template NAME]` | Create `agentlens.toml` and `policy.yaml` |
| `agentlens policy templates / validate / suggest` | Work with tool policies |
| `agentlens redact-preview TRACE` | Show what would be redacted (values never printed) |
| `agentlens sanitize TRACE -o OUT [--verify]` | Write a shareable copy with secrets replaced |
| `agentlens rules list` | List the rule pack |
| `agentlens config show` | Show effective settings and where each came from |
| `agentlens schema report` | Print a published JSON Schema |
| `agentlens bench run` | Score AgentLens on the labeled benchmark |
| `agentlens doctor` | Check your environment |

Exit codes: `0` ok, `1` `--fail-on` threshold breached, `2` invalid input,
`3` analysis failed, `4` output not written. See [docs/ci-integration.md](docs/ci-integration.md).

## What it checks

| Rule | What it looks for | Needs a policy |
|---|---|---|
| RLB-001 | Tool call with no result | |
| RLB-002 | Tool result with no matching call | |
| RLB-003 | Retry after a failure (informational) | |
| RLB-004 | Possible loop: repeated identical calls | |
| RLB-005 | Earliest observed failure (later failures listed as context) | |
| RLB-006 | Trace may be incomplete (pending events, empty trace) | |
| EVL-001 | Required tool never called | yes |
| EVL-002 | Expected tool order not followed | yes |
| EVL-003 | Task correctness: always *not evaluated* without a reference | |
| SEC-001 | Instruction-like text in untrusted content (prompt-injection indicator) | |
| SEC-002 | Tool call forbidden by, or outside, the policy | yes |
| SEC-003 | Secret-like value in tool arguments or agent output | |
| SEC-004 | Injection indicator followed by a policy violation (hypothesis) | yes |

Checks that need missing inputs report **not evaluated**, never "pass".

## Use it from Python or pytest

```python
from agentlens import analyze_trace

result = analyze_trace(
    "examples/traces/injection-chain.json", policy="examples/policies/example-policy.yaml"
)
print(result.summary)
result.write_report("reports/injection-chain.md")
```

```python
# The pytest plugin is installed automatically.
def test_agent_run_has_no_high_security_findings(agentlens):
    result = agentlens.analyze("traces/run.json", policy="policy.yaml")
    result.assert_no_findings(category="security", min_severity="high")
```

## Limitations (please read)

- Security findings are **trace-based indicators**, not proof of an attack, compromise,
  or data exfiltration. Pattern-based detectors miss novel attacks and can flag benign text.
- A trace can only show what the exporter recorded. Missing events may be the exporter's fault.
- Task correctness is not judged without an expected outcome.
- Redaction is best-effort. Review reports and sanitized traces before sharing them.
- Model-assisted analysis is not included in this version. All findings are deterministic.
- Format adapters were built from AgentDebugX's documented shapes and public specs, and are
  tested on synthetic samples. None has yet been verified against a real export from the
  framework itself. Check the AL-W021 notes on your first real file, and see
  [docs/convert-your-own-format.md](docs/convert-your-own-format.md) for anything unsupported.
- The starter benchmark is small and synthetic, and its labels were written alongside the
  rules. Its scores show consistency, not real-world accuracy. See
  [docs/evaluation-methodology.md](docs/evaluation-methodology.md).

## Related work

AgentLens packages known ideas in a small, local-first tool. It does not claim to be
first or unique. Related areas include agent observability platforms (for example
Langfuse and Arize Phoenix), OpenTelemetry's generative-AI conventions, research on
failure localization and evidence-grounded root-cause analysis for agents, abstention
under insufficient evidence, and existing guidance on the "untrusted retrieval then
privileged tool call" pattern. A dated prior-art comparison is still to be done
(PRD Section 23).

## Documentation

[Quickstart](docs/quickstart.md) | [What is an agent trace?](docs/what-is-a-trace.md) |
[Trace schema](docs/trace-schema.md) | [Policies](docs/policies.md) | [Rule packs](docs/rule-packs.md) |
[CI integration](docs/ci-integration.md) | [Sharing traces safely](docs/sharing-traces-safely.md) |
[Convert your own format](docs/convert-your-own-format.md) | [Errors](docs/errors.md) |
[Security model](docs/security-model.md) | [Evaluation methodology](docs/evaluation-methodology.md) |
[Architecture](docs/architecture.md) | [Trace formats](docs/adapters.md) | [Web UI and API](docs/api.md)

Contributing: see [CONTRIBUTING.md](CONTRIBUTING.md). Security reports: [SECURITY.md](SECURITY.md).
License: Apache-2.0. Third-party code and samples: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
