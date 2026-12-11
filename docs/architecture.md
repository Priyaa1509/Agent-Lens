# Architecture

```text
trace file (.json / .jsonl)
      |
      v
ingestion/loader.py      size, encoding, JSON and nesting checks       -> RawTrace
      |
adapters/              score 17 format adapters; convert the winner      -> generic events + Detection
      |
ingestion/normalize.py   map to the schema; keep unknowns; warn (AL-W)   -> Trace + QualityIssues
      |
observability/timeline.py  order events, integrity warnings, duration    -> Timeline
evaluation/pairing.py      match tool calls with results                 -> Pairing
      |
rules/engine.py          run each rule's detector (detectors/*.py)       -> Findings + Checks
      |                  validate every cited event ID exists
analysis.py              assemble the Report (schema/report.py)
      |
reporting/               markdown.py | JSON | html.py + viewer.html
      |
cli.py                   commands, exit codes, safe file writes (fileio.py)
```

## Key decisions

- **Deterministic core, no model.** Every finding comes from a rule, so results are repeatable.
- **Findings separate fact from interpretation.** Each has `observation`, `interpretation`,
  and `recommendations` fields, plus an `evidence_status` (observed / supported_hypothesis /
  inconclusive / not_evaluated) and an `action_status` (attempted / completed / unknown).
- **Not evaluated is a result.** Every rule produces a check status, and missing inputs never become "pass".
- **Detector registry.** Rule files can name only registered functions. There is no plugin
  loading in this version.
- **Stable finding IDs.** `RULE-ID.n`, numbered by the position of the first cited event,
  so the same input gives the same IDs.
- **Byte-identical output.** Reports contain no wall-clock time, and sorting is stable.

## Versions recorded in every report

Tool version, trace schema, report schema, rule pack (`baseline@0.1.0`), policy format,
detected input format, and the rule settings used.
