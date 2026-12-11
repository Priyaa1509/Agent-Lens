# Changelog

All notable changes are recorded here. The project follows semantic versioning; before
1.0, minor versions may break APIs, and every breaking change is listed.

Independent format versions (reported in every JSON report):
trace schema 1.0, report schema 1.1, rule-pack format 1.0, policy format 1.0.

## [Unreleased] - adapters, API, and web UI

### Added
- 15 new trace-format adapters with automatic, score-based detection (17 in total). Most are
  ported from AgentDebugX (MIT; see THIRD_PARTY_NOTICES.md), and OTLP/JSON is native.
  The chosen adapter and every candidate's score and reason appear in reports and the UI.
- `agentlens.service`: UI-independent service layer (detect, analyze, convert, sanitize, ...).
- FastAPI backend under `/api/v1` (`agentlens serve`, optional `[server]` extra) with
  `create_app()` for testing.
- Web UI: a sidebar app (Analyze, Runs, Formats, Rules, Policies) with a five-stage pipeline stepper, a run page with an Overview tab (stat cards, attention list, charts), toast notifications, and attention dialogs.
- `agentlens adapters`, `agentlens convert`; bundled samples for every format.
- Warning code AL-W021 (adapter note).

### Changed
- Report schema 1.0 -> **1.1**: added `analysis.detection` (additive; no fields removed).
- The prompt-injection indicator (SEC-001) also scans the output recorded on a self-contained
  tool call, since that output is external content.
- HTML report and web UI share one renderer (`webui/report-view.js`, `charts.js`); the report now opens on an Overview tab and has a Format detection tab.

## [0.1.0] - 2026-12-11 (unreleased)

### Added
- CLI and Python API: `analyze`, `demo`, `init`, `ui`, `inspect`, `validate-trace`, `explain`,
  `policy templates|validate|suggest`, `rules list`, `redact-preview`, `sanitize [--verify]`,
  `config show`, `schema`, `bench run`, `doctor`.
- Generic JSON / JSON-list / JSONL ingestion with format auto-detection, size, depth, and
  field limits, and located error messages with stable codes (`AL-E0xx`).
- Normalization that never invents data, preserving unknown fields and disclosing every
  repair as a trace-quality warning (`AL-W0xx`).
- Deterministic timeline ordering, duration, outcome, and completeness summaries.
- Baseline rule pack `baseline@0.1.0`: RLB-001..006, EVL-001..003, SEC-001..004.
- Evidence validation: every finding cites existing events or says why it cannot.
- Markdown, JSON (with published JSON Schema), and a single-file interactive HTML report.
- Policy templates: `minimal`, `read-only-agent`, `customer-support`.
- Best-effort redaction with stable placeholders; sanitized copies reproduce findings.
- `agentlens.toml` configuration with strict validation and source tracking.
- pytest plugin (`agentlens` fixture) and a composite GitHub Action (not yet exercised in CI).
- Starter benchmark (11 synthetic cases) and runner.

### Not included (see README "Limitations")
- Framework adapters: waiting for real sample exports.
- Local-model analysis: `use_llm=True` is refused rather than faked.
