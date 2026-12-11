# Changelog

All notable changes are recorded here. The project follows semantic versioning; before
1.0, minor versions may break APIs, and every breaking change is listed.

Independent format versions (reported in every JSON report):
trace schema 1.0, report schema 1.0, rule-pack format 1.0, policy format 1.0.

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
