# Contributing to AgentLens

Thanks for helping! Please read the engineering rules in
[`.claude/skills/engineering-practices/SKILL.md`](.claude/skills/engineering-practices/SKILL.md).
They apply to human contributors too.

## Set up

```bash
uv venv && uv pip install -e ".[dev]"      # or: python -m venv .venv && pip install -e ".[dev]"
python -m pytest                            # tests
ruff check . && ruff format --check .       # lint and format
mypy src                                    # types
agentlens demo                              # must keep working
```

## Your first contribution in 15 minutes: add a benchmark case

1. Copy a folder in `tests/benchmark/cases/`, for example `08-policy-violation-only`, to a new name.
2. Edit `trace.json` to describe the situation, using obviously fake data only.
3. Write `expected.yaml` **by hand** from what *should* be found. Don't copy the tool's
   output, because that would make the benchmark meaningless. Mark it `reviewed: false`
   until someone else has checked it.
4. Explain the intent in two lines in `README.md`.
5. Run `agentlens bench run` and `python -m pytest tests/integration/test_plugin_bench_docs.py`.

If the case fails, either the rule or your label is wrong. Say which you think it is in the PR.

## Rules for specific contributions

- **New rule / detector:** a positive test, a negative test, and at least one benign lookalike
  that must not trigger. Rules must not claim impact or causation without documented evidence requirements.
- **New adapter:** requires a real, sanitized sample export in `tests/fixtures/`. No adapters built from guessed formats.
- **Report schema change:** run `python scripts/export_schemas.py`, bump the version if a
  field is removed or renamed, and add a `CHANGELOG.md` entry.
- **New error code:** add it to `src/agentlens/errors.py`, then run `python scripts/gen_error_docs.py`.
- **Never** add network calls, telemetry, `eval`/`exec`, `pickle`, or dynamic imports from data files.

## Workflow

- Branch from `main` (`milestone-<n>-<name>` or `fix-<topic>`), keep commits small (`type: summary`),
  and open a PR using the template. CI runs tests, lint, types, and the demo on Windows, macOS, and Linux.
