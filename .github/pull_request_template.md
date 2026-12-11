## What and why

## How it was tested
- [ ] `python -m pytest` (show the result)
- [ ] `ruff check . && ruff format --check . && mypy src`
- [ ] `agentlens demo` still works

## Checklist
- [ ] New detectors have positive, negative, and benign-lookalike tests
- [ ] No network calls, telemetry, eval/exec, or dynamic imports from data files
- [ ] `CHANGELOG.md` updated; schemas regenerated if models changed (`python scripts/export_schemas.py`)
- [ ] No real secrets or personal data in fixtures
