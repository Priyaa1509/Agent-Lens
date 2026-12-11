"""Regenerate docs/errors.md from the error and warning catalogs in src/agentlens/errors.py."""

from __future__ import annotations

from pathlib import Path

from agentlens.errors import ERROR_CATALOG, WARNING_CATALOG

OUT = Path(__file__).resolve().parent.parent / "docs" / "errors.md"


def main() -> None:
    lines = [
        "# Error and warning codes",
        "",
        "Generated from `src/agentlens/errors.py` by `python scripts/gen_error_docs.py`. Do not edit by hand.",
        "",
        "Every error message has four parts: **what** went wrong, **where**, **why** it matters,",
        "and what to try **next**. Run `agentlens explain <code>` for the same text in your terminal.",
        "",
        "## Errors (analysis stops)",
        "",
        "| Code | Title | Exit code | Why it matters | What to try |",
        "|---|---|---|---|---|",
    ]
    for spec in ERROR_CATALOG.values():
        lines.append(
            f"| {spec.code} | {spec.title} | {int(spec.exit_code)} | {spec.why} | {spec.next_step} |"
        )
    lines += [
        "",
        "## Trace-quality warnings (analysis continues)",
        "",
        "These describe the input file, not the agent. They appear in the report's Trace quality section.",
        "",
        "| Code | Title | Meaning |",
        "|---|---|---|",
    ]
    for code, (title, text) in WARNING_CATALOG.items():
        lines.append(f"| {code} | {title} | {text} |")
    lines += [
        "",
        "## Exit codes",
        "",
        "| Code | Meaning |",
        "|---|---|",
        "| 0 | Analysis succeeded; no `--fail-on` threshold breached |",
        "| 1 | Analysis succeeded; `--fail-on` threshold breached |",
        "| 2 | Invalid input (trace, format, policy, config, or command option) |",
        "| 3 | Analysis could not complete (internal error) |",
        "| 4 | Output could not be written (exists without `--force`, or would overwrite the input) |",
        "",
    ]
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
