---
name: engineering-practices
description: Software engineering rules for building and changing code in this repo. Use whenever writing, editing, testing, committing, or releasing code. Covers fail-fast validation, fallbacks, rollbacks, testing, security, and teaching-mode explanations.
---

# Engineering practices for this repository

Follow these on every task. If a rule conflicts with a user instruction, say so and ask; do not silently pick one.

## 1. Workflow and rollback safety

- Work on a branch named `milestone-<n>-<name>` or `fix-<topic>`. Never commit to `main` directly.
- Before starting: confirm `git status` is clean and the tests pass. If not, stop and report.
- Commit small and often. One logical change per commit. Message format: `type: short summary` (types: feat, fix, test, docs, refactor, chore).
- Tag a known-good state before any risky change (`git tag good-<date>-<label>`). Tell the user how to return to it: `git switch main` or `git reset --hard <tag>` (explain the second one deletes uncommitted work before suggesting it).
- Never run destructive commands (`rm -rf`, `git reset --hard`, `git push --force`, dropping data) without explaining them and getting explicit approval.
- Prefer reversible changes. If a change cannot be undone easily, say so in the plan first.
- Do not leave the repo in a broken state at the end of a session. If work is unfinished, leave it on its branch with a `WIP:` commit and a note in `LEARNING.md` on where to resume.

## 2. Plan before code

- For every task: state the goal, files to change, risks, test plan, and rollback plan. Wait for approval on anything bigger than a trivial fix.
- Keep diffs small. If a change touches more than about 8 files or about 400 lines, stop and split it.
- Do not refactor unrelated code while doing a feature. Note it and propose it separately.
- Stay inside the PRD scope. Propose out-of-scope ideas in a short note; do not build them.

## 3. Fail fast (bad input, bad state)

- Validate at the boundary: file loading, config, policy, rule files, CLI arguments. Reject invalid input immediately with a clear error. Do not pass bad data deeper.
- Use strict typed schemas (Pydantic). Unknown fields in config, policy, and rule files are errors, not ignored.
- Enforce limits early: file size, nesting depth, event count, field length. Fail with an actionable error before allocating large memory.
- No bare `except:` and no `except Exception: pass`. Catch specific exceptions, and either handle them meaningfully or re-raise as a project error with context.
- Use a small set of project exception types, each with a stable code (for example `AL-E001`). Every user-facing error contains: what went wrong, where (file/line/path), why it matters, and what to try next.
- Never show a raw stack trace to end users by default. Offer `--debug` for tracebacks (with secrets redacted).
- Use assertions only for internal invariants that indicate a bug, never for validating user input.
- Return distinct exit codes as defined in the PRD (Section 19.3). Never exit 0 after a failure.

## 4. Graceful degradation and fallbacks (optional features only)

Fail fast for correctness and security problems. Degrade gracefully only for *optional* capabilities, and always disclose it.

- Local model unavailable, times out, or returns invalid output: continue with deterministic analysis, mark model-assisted results as "not run" or "unverified" in the report, and exit according to the documented policy. Never fabricate model output.
- Format auto-detection ambiguous or failing: do not guess. Fall back to the generic schema only if it validates; otherwise stop with an error listing formats tried.
- Unmappable fields in an adapter: preserve them under `attributes` and list them in trace quality. Do not drop data silently.
- Missing policy: policy-dependent checks report "not evaluated" with a one-line hint. They never report "pass".
- Every fallback that changes results must be recorded in the report's limitations section.
- Fallbacks must have tests that force the primary path to fail.

## 5. Safe file handling (rollback at the filesystem level)

- Never overwrite an existing output file without `--force`. Default: refuse with exit code 4 and explain.
- Write outputs atomically: write to a temporary file in the same directory, then rename into place. A crash must never leave a half-written report.
- Never modify the user's input trace. Sanitize and convert write new files.
- Never build output paths from trace content. Output paths come only from user-supplied arguments.
- Create directories only when needed and tell the user what was created.

## 6. Data integrity rules specific to AgentLens

- Never invent data. Missing fields stay missing. Unknown is a valid value. "Not evaluated" and "inconclusive" are valid results.
- Every finding cites real event IDs that exist in the normalized trace, or states that evidence is unavailable. Add a check that rejects a finding with a nonexistent ID.
- Keep observed facts, hypotheses, and recommendations separate in code and in reports.
- Do not claim causation or impact from sequence alone.
- Do not present model confidence as a probability.
- Do not invent benchmark scores, adapter formats, or novelty claims. A new adapter requires a real sample file in the fixtures.

## 7. Security

- Treat all trace, policy, rule, and config content as untrusted data. Never `eval`, `exec`, `pickle.load`, `subprocess` with trace-derived strings, or import code named in a data file.
- Load YAML only with safe loading. Load JSON with size limits.
- Detector names in rule files must map to an allowlist of registered functions. Unknown names are errors.
- Redact secrets in all report output, logs, error messages, and any text sent to a model.
- No network calls and no telemetry by default. Any network use must be explicit, opt-in, and documented.
- Do not log full payloads at INFO level. Debug logging must still redact.
- Pin dependency ranges, justify every new dependency in the plan, check its license, and prefer the standard library when reasonable.
- Never put real secrets in fixtures. Use obviously fake values.

## 8. Testing

- Write the test first (or alongside) for anything that decides a result: detectors, policy checks, redaction, exit codes, adapters, report schema.
- Every detector needs: a positive case, a negative case, and at least one benign lookalike that must not trigger.
- Every error code has a test that triggers it and checks all four message parts.
- Use golden files for reports (small, reviewed by a human) and validate JSON reports against the published JSON Schema.
- Test the fallbacks (section 4) by forcing failures.
- Add a regression test for every bug fixed, before fixing it.
- Tests must be deterministic: no network, no wall-clock dependence, no random data without a fixed seed.
- Where inputs are complex (parsers, redaction), add property-based or fuzz-style tests (for example with Hypothesis) for crashes and invariants.
- Run the full suite, linter, formatter check, and type checker before declaring work done. Show real output.
- Coverage is a signal, not a goal. Do not write meaningless tests to raise a number.

## 9. Code quality

- Type hints on all public functions. Docstrings on public modules, classes, and functions explaining intent.
- Small functions with one job. Prefer clear and boring over clever.
- No premature abstractions. Do not create a plugin system, base class, or folder until a second real use exists.
- No dead code, commented-out code, or TODOs without an issue reference or a note in `LEARNING.md`.
- No hidden global state. Pass configuration explicitly.
- Keep the public API small and explicit (`__all__`). Everything else is internal.
- Deterministic output: sort findings and events with stable tie-breakers so the same input gives byte-identical reports.
- Format and lint with the repo's configured tools; do not disable lint rules without a comment explaining why.

## 10. Versioning and compatibility

- Trace schema, report schema, rule-pack format, and policy format each carry their own version.
- Any change that removes or renames a field in the report schema requires a version bump, a changelog entry, and a migration note.
- Keep `CHANGELOG.md` updated in the same commit as the change.
- Deprecate before removing: warn for at least one minor release.

## 11. Observability of the tool itself

- Provide `--verbose` and `--debug` flags. Default output stays quiet and readable.
- Reports record tool version, schema versions, rule-pack version, configuration, and (if used) model identifier, so any result can be reproduced.
- Respect `NO_COLOR` and non-interactive terminals.

## 12. Definition of done (every milestone)

A milestone is done only when ALL are true:
1. The "done when" check in the PRD for this milestone passes.
2. Full tests, linter, formatter check, and type checker pass, with output shown.
3. `agentlens demo` still works (once it exists).
4. New behavior has tests, including benign and failure cases.
5. Docs and `CHANGELOG.md` are updated.
6. The work is committed on its branch and a known-good tag is created.
7. The Teach-Me step is complete and `LEARNING.md` is updated.
8. The user has approved merging.

## 13. When to stop and ask

Stop and ask the user, instead of guessing, when:
- The PRD is ambiguous or two requirements conflict.
- A decision is hard to reverse (public API, schema field names, file formats).
- You need a real sample file, credential, or external resource you do not have.
- A test fails and the cause is not understood after a reasonable investigation. Report what you tried; do not weaken or delete the test to make it pass.
- The change would exceed the size limits in section 2.
- You are about to add a dependency, network access, or anything that touches security boundaries.

## 14. Teaching mode (the user wants to understand the code)

- Explain in plain language first, jargon second. Define each new term once, briefly.
- After each milestone, give a code tour: key files, data flow in a small text diagram, and the two riskiest parts for human review.
- Offer 3 comprehension questions and one small hands-on change the user can try.
- Update `LEARNING.md` with: what was built, new concepts, decisions and why, and how to resume.
- If the user says they do not understand something, re-explain differently (analogy, example, smaller step) before continuing.
- Never present generated code as obviously correct. State what was verified by tests and what was not.
