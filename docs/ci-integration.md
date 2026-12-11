# CI integration

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Analysis succeeded; no `--fail-on` threshold breached (findings may still exist) |
| 1 | Analysis succeeded; a finding is at or above `--fail-on` |
| 2 | Invalid input: bad trace, unknown format, invalid policy/config/option |
| 3 | Analysis could not complete (internal error) |
| 4 | Output not written: file exists without `--force`, or it would overwrite the input |

Without `--fail-on`, a successful analysis always exits 0.

## Command line

```bash
agentlens analyze traces/run.json --policy policy.yaml --fail-on high --format json -o report.json
```

- Use `--quiet` to print only file paths and errors. Set `NO_COLOR=1` or pass `--no-color` for plain logs.
- `--output -` writes a single report to stdout (with `--format md` or `--format json`).
- Build logs may be public. Excerpts in reports are redacted, but you should review what you upload.

## GitHub Actions

A composite action is included in [`integrations/github-action`](../integrations/github-action/action.yml):

```yaml
- uses: actions/checkout@v4
- uses: ./integrations/github-action        # or <owner>/<repo>/integrations/github-action@<ref>
  with:
    traces: traces/run.json
    policy: policy.yaml
    fail-on: high
```

It installs AgentLens, analyzes each trace, uploads the reports as a build artifact,
and fails the job according to `fail-on`. *Status:* written to the GitHub composite-action
format but not yet exercised in a real workflow run.

## pytest

The plugin is installed with AgentLens and provides an `agentlens` fixture:

```python
def test_agent_run_has_no_policy_violations(agentlens):
    result = agentlens.analyze("traces/run.json", policy="policy.yaml")
    result.assert_no_findings(category="security", min_severity="high")
```

`assert_no_findings` raises an `AssertionError` that lists each matching finding with its ID.

## JSON report contract

The JSON report validates against [`schemas/report.schema.json`](../schemas/report.schema.json)
(`report_schema_version` 1.0). Removing or renaming a field bumps the version and is noted in `CHANGELOG.md`.
