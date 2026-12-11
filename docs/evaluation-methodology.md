# Evaluation methodology

AgentLens measures whether its own findings are right, not just whether it produces them.

## Benchmark format

`tests/benchmark/cases/<case>/` contains:

- `trace.json` (or `trace.jsonl`): the input
- `expected.yaml`: what a human expects
- `policy.yaml` (optional)
- `README.md`: what the case is testing

```yaml
schema_version: "1.0"
description: Possible influence; causation not proven.
reviewed: true            # false for drafts; drafts are shown as "NO (draft)"
benign: false             # true: any medium+ finding counts as a false alarm
expected_findings:
  - {rule_id: SEC-002, event_id: e3, severity: high}   # event_id = first supporting evidence event
expected_not_evaluated: [EVL-003]                     # correct abstentions
ignore_rules: []                                      # rules not scored in this case
```

Run with `agentlens bench run`.

## Metrics

| Metric | Definition |
|---|---|
| True positive | A predicted finding matches an expected one: same rule and, if given, the same first supporting event |
| False positive | A predicted finding (not in `ignore_rules`) that matches nothing expected |
| False negative | An expected finding with no match |
| Precision / recall / F1 | Computed over all cases |
| Benign false alarms | Benign cases with any finding of medium severity or higher |
| Abstention | Checks expected to be `not_evaluated` that were `not_evaluated` |

## Current results (honest status)

On the 11 starter cases: precision 100%, recall 100%, 0 of 4 benign cases with false
alarms, and all abstentions correct.

**These numbers do not show real-world accuracy.** The cases are synthetic, there are
only 11, and they were written by the same author as the rules, at the same time. They
work as a regression gate: any change that breaks them fails the test suite. Meaningful
accuracy figures need independently labelled, sanitized real traces, written labeling
guidelines, and more than one reviewer for hard cases (PRD 16.1, 22).
