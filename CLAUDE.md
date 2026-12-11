# AgentLens: instructions for Claude Code

Read AgentLens_PRD_v1.1.md before starting any task. It is the source of truth.
Also follow `.claude/skills/engineering-practices/SKILL.md` and read `LEARNING.md`
(the user's study notes and the "where to resume" log).

## Rules
- Python package under src/agentlens. Tests under tests/. Use pytest.
- Never execute, import, or eval anything that comes from a trace file, rule file, or policy file.
- Load YAML with safe loading only. Validate everything with strict schemas.
- Never invent data. Missing fields stay missing. "Not evaluated" is a valid result.
- Every finding must cite real event IDs from the trace, or say evidence is unavailable.
- Keep observed facts, hypotheses, and recommendations clearly separated in reports.
- Redact secrets in all report output and any text sent to a model.
- No network calls, telemetry, or uploads by default.
- Every user-facing error has: what went wrong, where, why, what to try next, and a stable error code.
- Keep the public API small. Prefer simple code over abstractions.
- After every change: run the tests, run `agentlens demo`, and report what passed or failed.

## Commands (run from the repo root)
- Set up: `uv venv` then `uv pip install -e ".[dev]"`
- Tests: `.venv/Scripts/python -m pytest` (Windows) or `.venv/bin/python -m pytest`
- Lint / format check: `ruff check .` and `ruff format --check .`
- Types: `mypy src`
- Demo: `agentlens demo`

## Out of scope for MVP
Database, web UI server, live monitoring, runtime blocking, cloud services, auto-remediation.
The "interactive UI" is a single self-contained static HTML report (PRD REP-010): no server,
no external assets, no network.

## Teaching mode (always on)
- The user wants to understand the code. Prefer clear, boring code over clever code.
- Name things plainly. Add short docstrings that explain *why*, not just what.
- When introducing a library or pattern for the first time, explain it briefly in chat.
- Never make large unexplained changes. If a diff touches more than about 8 files,
  stop and explain the structure before proceeding.
- At the end of each milestone, run the Teach-Me step from the kickoff prompt.
- Keep LEARNING.md updated. It is the user's study notes.
