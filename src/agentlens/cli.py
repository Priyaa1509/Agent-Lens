"""The `agentlens` command-line interface.

Error handling lives in `run()`: every AgentLensError is printed in the fixed
what/where/why/next shape and mapped to its exit code (PRD 19.3). Raw stack
traces appear only with --debug.
"""

from __future__ import annotations

import json
import os
import platform
import sys
import tempfile
import traceback
import webbrowser
from importlib import metadata, resources
from pathlib import Path
from typing import Annotated, Any

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from agentlens import __version__
from agentlens.analysis import AnalysisResult, analyze_trace, load_trace, threshold_breached
from agentlens.config import CONFIG_FILE_NAME, Config, describe_sources, load_config
from agentlens.errors import AgentLensError, ExitCode
from agentlens.fileio import write_text_safely
from agentlens.ingestion.loader import load_raw
from agentlens.ingestion.sniff import FORMAT_NAMES
from agentlens.observability.timeline import build_timeline
from agentlens.policy import (
    TEMPLATE_NAMES,
    load_policy,
    policy_warnings,
    template_description,
    template_text,
)
from agentlens.reporting import REPORT_FORMATS, render_report
from agentlens.rules import load_rule_pack
from agentlens.schema.finding import SEVERITIES
from agentlens.security.redaction import Redactor
from agentlens.security.sanitize import SANITIZE_NOTICE, preview_redactions, sanitize_raw

SEVERITY_STYLE = {
    "critical": "bold magenta",
    "high": "bold red",
    "medium": "yellow",
    "low": "green",
    "info": "cyan",
}
GETTING_STARTED = f"""AgentLens {__version__}: evidence-driven diagnostics for saved AI-agent traces.

Getting started (no configuration needed):
  agentlens demo                       See a full report on a bundled example trace
  agentlens analyze path/to/trace.json Analyze your own trace (format auto-detected)
  agentlens init                       Create agentlens.toml and a starter policy.yaml
  agentlens ui path/to/trace.json      Open the interactive HTML report in your browser
  agentlens serve --open               Start the local web UI and HTTP API
  agentlens adapters                   List the supported trace formats

More: agentlens --help    Explain any code: agentlens explain SEC-002
"""

app = typer.Typer(
    add_completion=False,
    no_args_is_help=False,
    rich_markup_mode=None,
    help="AgentLens: local-first, evidence-driven diagnostics for saved AI-agent traces.",
    context_settings={"help_option_names": ["-h", "--help"]},
    pretty_exceptions_enable=False,
)
policy_app = typer.Typer(help="Policy templates and validation.", no_args_is_help=True)
rules_app = typer.Typer(help="Inspect the rule pack.", no_args_is_help=True)
config_app = typer.Typer(help="Show the effective configuration.", no_args_is_help=True)
bench_app = typer.Typer(help="Run the diagnostic benchmark.", no_args_is_help=True)
app.add_typer(policy_app, name="policy")
app.add_typer(rules_app, name="rules")
app.add_typer(config_app, name="config")
app.add_typer(bench_app, name="bench")

_STATE: dict[str, Any] = {"debug": False, "no_color": False}


def console(stderr: bool = False) -> Console:
    no_color = _STATE["no_color"] or "NO_COLOR" in os.environ
    return Console(
        file=sys.stderr if stderr else sys.stdout,
        no_color=no_color,
        highlight=False,
        soft_wrap=True,
        emoji=False,
    )


def _say(text: str = "") -> None:
    console().print(text)


# ----------------------------------------------------------------- options
TraceArg = Annotated[Path, typer.Argument(help="Trace file (.json or .jsonl).", show_default=False)]
PolicyOpt = Annotated[Path | None, typer.Option("--policy", "-p", help="Policy YAML file.")]
ConfigOpt = Annotated[
    Path | None,
    typer.Option("--config", help=f"Config file (default: ./{CONFIG_FILE_NAME} if present)."),
]
InputFormatOpt = Annotated[
    str | None,
    typer.Option("--input-format", help=f"Force an input format: {', '.join(FORMAT_NAMES)}."),
]
ForceOpt = Annotated[bool, typer.Option("--force", help="Overwrite existing output files.")]


def _severity(value: str | None) -> str | None:
    if value is not None and value not in SEVERITIES:
        raise AgentLensError(
            "AL-E031",
            f"Unknown severity {value!r}",
            "--fail-on",
            f"Use one of: {', '.join(SEVERITIES)}.",
        )
    return value


@app.callback(invoke_without_command=True)
def _root(
    ctx: typer.Context,
    debug: Annotated[
        bool, typer.Option("--debug", help="Show tracebacks for internal errors.")
    ] = False,
    no_color: Annotated[
        bool, typer.Option("--no-color", help="Disable colored output (also: NO_COLOR).")
    ] = False,
    version: Annotated[bool, typer.Option("--version", help="Print the version and exit.")] = False,
) -> None:
    _STATE["debug"] = debug
    _STATE["no_color"] = no_color
    if version:
        _say(f"agentlens {__version__}")
        raise typer.Exit(0)
    if ctx.invoked_subcommand is None:
        _say(escape(GETTING_STARTED))
        raise typer.Exit(0)


# ----------------------------------------------------------------- shared output
def _print_summary(result: AnalysisResult) -> None:
    report = result.report
    out = console()
    out.print("[bold]At a glance[/bold]")
    out.print(f"- Result: {escape(report.at_a_glance.result)}")
    out.print(f"- Trace completeness: {report.at_a_glance.completeness}")
    out.print(f"- Next step: {escape(report.at_a_glance.next_step)}")
    if report.findings:
        out.print()
        for f in report.findings:
            style = SEVERITY_STYLE[f.severity]
            refs = ", ".join(ref.event_id for ref in f.evidence) or "no event"
            out.print(
                f"  [{style}]{f.severity.upper():8}[/{style}] {f.finding_id:9} {escape(f.title)}  ({escape(refs)})"
            )
    not_evaluated = [c.check_id for c in report.checks if c.status == "not_evaluated"]
    if not_evaluated:
        out.print(f"\nNot evaluated: {', '.join(not_evaluated)} (see the report's Checks section)")


def _plan_outputs(
    trace: Path, output: Path | None, fmt: str | None, output_dir: Path | None, config: Config
) -> list[tuple[str, Path | None]]:
    """Decide (format, path) pairs. A path of None means stdout."""
    if fmt is not None and fmt not in (*REPORT_FORMATS, "all"):
        raise AgentLensError(
            "AL-E031", f"Unknown report format {fmt!r}", "--format", "Use md, json, html, or all."
        )
    if output is not None:
        if str(output) == "-":
            if fmt in (None, "all"):
                raise AgentLensError(
                    "AL-E031",
                    "Writing to stdout needs one format",
                    "--output -",
                    "Add --format md or --format json.",
                )
            return [(fmt, None)]
        chosen = (
            fmt
            if fmt not in (None, "all")
            else {".md": "md", ".json": "json", ".html": "html"}.get(output.suffix.lower())
        )
        if chosen is None:
            raise AgentLensError(
                "AL-E031",
                f"Cannot tell the report format from {output.name!r}",
                "--output",
                "Use --format, or a .md/.json/.html file name.",
            )
        return [(chosen, output)]
    formats = (
        list(REPORT_FORMATS) if fmt == "all" else ([fmt] if fmt else list(config.output.formats))
    )
    folder = output_dir or Path(config.output.dir)
    return [(f, folder / f"{trace.stem}.{f}") for f in formats]


def _write_outputs(
    result: AnalysisResult, plan: list[tuple[str, Path | None]], force: bool
) -> list[Path]:
    # Check every target first so we never write some reports and then refuse the rest.
    for _, path in plan:
        if path is not None and path.exists() and not force:
            raise AgentLensError("AL-E040", f"{path} already exists", str(path))
    written = []
    for fmt, path in plan:
        text = render_report(result.report, fmt)
        if path is None:
            sys.stdout.write(text)
            continue
        created = write_text_safely(path, text, force=force, protected=(result.source_path,))
        for folder in created:
            console(stderr=True).print(f"Created folder {escape(str(folder))}")
        written.append(path)
    return written


# ----------------------------------------------------------------- commands
@app.command()
def analyze(
    trace: TraceArg,
    policy: PolicyOpt = None,
    fmt: Annotated[
        str | None, typer.Option("--format", "-f", help="Report format: md, json, html, or all.")
    ] = None,
    output: Annotated[
        Path | None,
        typer.Option("--output", "-o", help="Write one report to this file ('-' for stdout)."),
    ] = None,
    output_dir: Annotated[
        Path | None,
        typer.Option("--output-dir", help="Folder for reports (default: agentlens-reports)."),
    ] = None,
    fail_on: Annotated[
        str | None,
        typer.Option("--fail-on", help="Exit 1 if any finding is at or above this severity."),
    ] = None,
    force: ForceOpt = False,
    input_format: InputFormatOpt = None,
    config_path: ConfigOpt = None,
    rule_pack: Annotated[
        Path | None, typer.Option("--rule-pack", help="Use a custom rule-pack YAML file.")
    ] = None,
    no_llm: Annotated[
        bool,
        typer.Option("--no-llm", help="Deterministic analysis only (the default in this version)."),
    ] = False,
    quiet: Annotated[
        bool, typer.Option("--quiet", "-q", help="Print only file paths and errors.")
    ] = False,
) -> None:
    """Analyze a trace and write Markdown, JSON, and HTML reports.

    Example: agentlens analyze traces/run.json --policy policy.yaml --fail-on high
    """
    config, _, _ = load_config(config_path)
    threshold = _severity(fail_on or config.analysis.fail_on)
    result = analyze_trace(
        trace, policy, config=config, input_format=input_format, rule_pack=rule_pack
    )
    plan = _plan_outputs(trace, output, fmt, output_dir, config)
    to_stdout = any(path is None for _, path in plan)
    if not quiet and not to_stdout:
        _print_summary(result)
    written = _write_outputs(result, plan, force)
    if written and not to_stdout:
        if not quiet:
            _say()
        for path in written:
            _say(f"Report written: {escape(str(path))}")
    breached = threshold_breached(result.findings, threshold)
    if breached:
        console(stderr=True).print(f"Exit 1: findings at or above '{threshold}' (--fail-on).")
        raise typer.Exit(int(ExitCode.THRESHOLD_BREACHED))


@app.command()
def demo(
    output_dir: Annotated[
        Path, typer.Option("--output-dir", help="Where to write the demo reports.")
    ] = Path("agentlens-reports") / "demo",
) -> None:
    """Run AgentLens on a bundled example trace. Fully offline, no setup.

    The demo regenerates its own three files (demo-support-refund.md/.json/.html)
    in the output folder on every run. It never touches other files.
    """
    demo_files = resources.files("agentlens.demo")
    policy_text = template_text("customer-support")
    with tempfile.TemporaryDirectory(prefix="agentlens-demo-") as tmp:
        tmp_dir = Path(tmp)
        trace_path = tmp_dir / "demo-support-refund.json"
        trace_path.write_text(
            demo_files.joinpath("demo_trace.json").read_text(encoding="utf-8"), encoding="utf-8"
        )
        policy_path = tmp_dir / "customer-support.yaml"
        policy_path.write_text(policy_text, encoding="utf-8")
        result = analyze_trace(trace_path, policy_path, config=Config())
    _say(
        "[bold]AgentLens demo[/bold]: a support agent handles a double charge "
        "(bundled trace + the 'customer-support' policy template).\n"
    )
    _print_summary(result)
    plan: list[tuple[str, Path | None]] = [
        (fmt, output_dir / f"demo-support-refund.{fmt}") for fmt in REPORT_FORMATS
    ]
    written = _write_outputs(result, plan, force=True)
    _say()
    for path in written:
        _say(f"Report written: {escape(str(path))}")
    _say(
        "\nWhat to notice: SEC-001 is LOW because the injection-like phrase is quoted in a security note, "
        "while SEC-002 is HIGH because the agent actually called a forbidden tool."
        "\n\nTry next:\n"
        f"  agentlens ui path/to/your-trace.json   (or open {escape(str(output_dir / 'demo-support-refund.html'))})\n"
        "  agentlens explain SEC-002\n"
        "  agentlens init --template minimal"
    )


@app.command()
def init(
    template: Annotated[
        str, typer.Option("--template", "-t", help=f"Policy template: {', '.join(TEMPLATE_NAMES)}.")
    ] = "minimal",
    force: ForceOpt = False,
) -> None:
    """Create agentlens.toml and policy.yaml in the current folder from a template."""
    policy_text = template_text(template)
    config_text = (
        "# AgentLens configuration. Every option also has a CLI flag; flags win.\n"
        "# Show the effective values with: agentlens config show\n\n"
        "[analysis]\n"
        'policy = "policy.yaml"\n'
        '# fail_on = "high"        # exit 1 in CI when findings reach this severity\n\n'
        "[output]\n"
        'dir = "agentlens-reports"\n'
        'formats = ["md", "json", "html"]\n\n'
        "[redaction]\n"
        "sensitive_fields = []      # extra field names whose values are always redacted\n"
        "include_pii = false        # also redact emails and phone numbers\n"
    )
    targets = [(Path(CONFIG_FILE_NAME), config_text), (Path("policy.yaml"), policy_text)]
    existing = [path for path, _ in targets if path.exists()]
    if existing and not force:
        interactive = sys.stdin.isatty() and sys.stdout.isatty()
        names = ", ".join(str(p) for p in existing)
        if not interactive or not typer.confirm(
            f"{names} already exist(s). Overwrite?", default=False
        ):
            raise AgentLensError(
                "AL-E040",
                f"{names} already exist(s)",
                str(Path.cwd()),
                "Pass --force to overwrite, or edit the files directly.",
            )
        force = True
    for path, text in targets:
        write_text_safely(path, text, force=force)
        _say(f"Created {path}")
    _say(
        f"\nPolicy template: {template}. Edit policy.yaml first (tool names must match your traces), then run:\n"
        "  agentlens policy validate policy.yaml\n  agentlens analyze path/to/trace.json"
    )


@app.command("validate-trace")
def validate_trace(
    trace: TraceArg, input_format: InputFormatOpt = None, config_path: ConfigOpt = None
) -> None:
    """Check that a trace can be loaded and normalized, and list quality warnings."""
    config, _, _ = load_config(config_path)
    normalized = load_trace(trace, config, input_format)
    timeline = build_timeline(normalized.trace)
    issues = [*normalized.issues, *timeline.issues]
    _say(
        f"Valid trace: {escape(normalized.trace.trace_id)} ({normalized.trace.source.format}, "
        f"{len(normalized.trace.events)} events)"
    )
    if issues:
        _say(f"\n{len(issues)} quality warning(s):")
        for issue in issues:
            ids = ", ".join(issue.event_ids[:6]) + (" ..." if len(issue.event_ids) > 6 else "")
            _say(f"  {issue.code}  {escape(issue.message)}" + (f"  [{escape(ids)}]" if ids else ""))
        _say("\nExplain a code with: agentlens explain AL-W014")
    else:
        _say("No quality warnings.")


@app.command()
def inspect(
    trace: TraceArg, input_format: InputFormatOpt = None, config_path: ConfigOpt = None
) -> None:
    """Print a compact timeline: one line per event."""
    config, _, _ = load_config(config_path)
    normalized = load_trace(trace, config, input_format)
    timeline = build_timeline(normalized.trace)
    table = Table(
        title=f"{normalized.trace.trace_id} ({len(timeline.events)} events)", show_lines=False
    )
    for column in ("#", "event_id", "type", "name", "status", "time"):
        table.add_column(column)
    for i, event in enumerate(timeline.events):
        stamp = event.timestamp.isoformat() if event.timestamp else (event.raw_timestamp or "-")
        table.add_row(
            str(i),
            escape(event.event_id),
            event.event_type,
            escape(event.label()),
            event.status or "-",
            escape(stamp),
        )
    console().print(table)
    _say(f"Ordering: {escape(timeline.ordering_basis)}")


@app.command()
def explain(
    code: Annotated[
        str,
        typer.Argument(help="A rule, finding, warning, or error code, e.g. SEC-002 or SEC-002.1."),
    ],
) -> None:
    """Explain a rule, finding, warning, or error code in plain language."""
    from agentlens.explain import explain_code

    _say(escape(explain_code(code, load_rule_pack())))


@app.command("redact-preview")
def redact_preview(
    trace: TraceArg,
    policy: PolicyOpt = None,
    pii: Annotated[
        bool, typer.Option("--pii", help="Also look for emails and phone numbers.")
    ] = False,
    config_path: ConfigOpt = None,
) -> None:
    """Show what `sanitize` would redact, without writing anything. Values are never printed."""
    config, _, _ = load_config(config_path)
    redactor = _redactor(config, policy, pii)
    hits = preview_redactions(load_raw(trace, config.limits.to_limits()), redactor)
    if not hits:
        _say("Nothing matched the redaction patterns.")
    else:
        table = Table(title=f"{len(hits)} value(s) would be redacted")
        for column in ("kind", "location", "length", "placeholder"):
            table.add_column(column)
        for hit in hits:
            table.add_row(hit.kind, escape(hit.location), str(hit.length), escape(hit.placeholder))
        console().print(table)
    _say(f"\n{SANITIZE_NOTICE}")


@app.command()
def sanitize(
    trace: TraceArg,
    output: Annotated[
        Path,
        typer.Option("--output", "-o", help="Where to write the sanitized copy (never the input)."),
    ],
    policy: PolicyOpt = None,
    pii: Annotated[
        bool, typer.Option("--pii", help="Also redact emails and phone numbers.")
    ] = False,
    verify: Annotated[
        bool, typer.Option("--verify", help="Re-analyze both files and confirm the findings match.")
    ] = False,
    force: ForceOpt = False,
    config_path: ConfigOpt = None,
) -> None:
    """Write a copy of a trace with secrets replaced by stable placeholders."""
    config, _, _ = load_config(config_path)
    redactor = _redactor(config, policy, pii)
    raw = load_raw(trace, config.limits.to_limits())
    text = sanitize_raw(raw, redactor)
    write_text_safely(output, text, force=force, protected=(trace,))
    _say(f"Sanitized copy written: {escape(str(output))} ({len(redactor.hits)} value(s) replaced)")
    if verify:
        before = analyze_trace(trace, policy, config=config)
        after = analyze_trace(output, policy, config=config)

        def key(r: AnalysisResult) -> list[tuple[str, tuple[str, ...]]]:
            return sorted((f.finding_id, tuple(f.all_event_ids())) for f in r.findings)

        if key(before) == key(after):
            _say(
                f"Verified: the sanitized copy produces the same {len(before.findings)} finding(s)."
            )
        else:
            console(stderr=True).print(
                "Warning: findings differ between the original and the sanitized copy."
            )
            raise typer.Exit(int(ExitCode.ANALYSIS_FAILED))
    _say(f"\n{SANITIZE_NOTICE}")


def _redactor(config: Config, policy: Path | None, pii: bool) -> Redactor:
    fields = list(config.redaction.sensitive_fields)
    if policy is not None:
        fields += load_policy(policy).sensitive_fields
    return Redactor(
        fields, config.redaction.extra_patterns, include_pii=pii or config.redaction.include_pii
    )


@app.command()
def ui(
    trace: TraceArg,
    policy: PolicyOpt = None,
    output: Annotated[
        Path | None,
        typer.Option("--output", "-o", help="Keep the HTML at this path instead of a temp file."),
    ] = None,
    no_open: Annotated[
        bool, typer.Option("--no-open", help="Write the file but do not open a browser.")
    ] = False,
    force: ForceOpt = False,
    input_format: InputFormatOpt = None,
    config_path: ConfigOpt = None,
) -> None:
    """Open the interactive HTML report for a trace in your browser.

    Without --output the page is written to a scratch file in your temp folder
    (regenerated on each run). The page is static and makes no network requests.
    """
    config, _, _ = load_config(config_path)
    result = analyze_trace(trace, policy, config=config, input_format=input_format)
    html = render_report(result.report, "html")
    if output is None:
        target = Path(tempfile.gettempdir()) / "agentlens-ui" / f"{trace.stem}.html"
        write_text_safely(target, html, force=True, protected=(trace,))
    else:
        target = output
        write_text_safely(target, html, force=force, protected=(trace,))
    _print_summary(result)
    _say(f"\nInteractive report: {escape(str(target))}")
    if not no_open:
        webbrowser.open(target.resolve().as_uri())


@app.command()
def schema(
    name: Annotated[str, typer.Argument(help="report, trace, policy, rule-pack, or config.")],
) -> None:
    """Print a published JSON Schema."""
    from agentlens.schemas_export import schema_for

    sys.stdout.write(json.dumps(schema_for(name), indent=2) + "\n")


@app.command()
def doctor() -> None:
    """Check your environment and print plain-language results."""
    ok = sys.version_info >= (3, 11)
    _say(f"Python {platform.python_version()}: {'OK' if ok else 'too old (need 3.11+)'}")
    for package in ("pydantic", "pyyaml", "typer", "rich"):
        try:
            _say(f"{package} {metadata.version(package)}: OK")
        except metadata.PackageNotFoundError:
            _say(f"{package}: MISSING (reinstall agentlens)")
    found = Path(CONFIG_FILE_NAME).is_file()
    _say(
        f"Config file: {'./' + CONFIG_FILE_NAME if found else 'none (defaults are used; this is fine)'}"
    )
    _say("Local model: not used (model-assisted analysis is not part of this version)")
    _say(f"Color output: {'off' if 'NO_COLOR' in os.environ or _STATE['no_color'] else 'on'}")
    _say("Network access: none. AgentLens never uploads traces.")


@app.command()
def adapters() -> None:
    """List every supported trace format and where its mapping comes from."""
    from agentlens.adapters import ADAPTERS

    table = Table(title=f"{len(ADAPTERS)} supported trace formats (auto-detected)")
    for column in ("name", "title", "origin", "framework"):
        table.add_column(column)
    for adapter in ADAPTERS:
        origin = "AgentDebugX (ported)" if adapter.origin == "agentdebugx" else "AgentLens"
        table.add_row(adapter.name, escape(adapter.title), origin, escape(adapter.framework))
    console().print(table)
    _say("Force one with --input-format <name>. Details: docs/adapters.md")


@app.command()
def convert(
    trace: TraceArg,
    output: Annotated[
        Path, typer.Option("--output", "-o", help="Where to write the AgentLens generic JSON.")
    ],
    input_format: InputFormatOpt = None,
    force: ForceOpt = False,
    config_path: ConfigOpt = None,
) -> None:
    """Convert any supported trace format to the AgentLens generic JSON format (not redacted)."""
    from agentlens import service

    config, _, _ = load_config(config_path)
    if not trace.is_file():
        raise AgentLensError("AL-E002", f"{trace.name} does not exist or is not a file", str(trace))
    data = service.convert(trace.read_bytes(), trace.name, input_format, config)
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    write_text_safely(output, text, force=force, protected=(trace,))
    _say(
        f"Converted {len(data['events'])} events from {data['metadata']['converted_from']} -> {escape(str(output))}"
    )
    _say("Values are not redacted. Use `agentlens sanitize` before sharing.")


@app.command()
def serve(
    host: Annotated[
        str,
        typer.Option(
            "--host", help="Interface to bind. Keep 127.0.0.1 unless you know you need more."
        ),
    ] = "127.0.0.1",
    port: Annotated[int, typer.Option("--port", help="Port to listen on.")] = 8000,
    no_ui: Annotated[
        bool, typer.Option("--no-ui", help="Serve only the HTTP API, without the web UI.")
    ] = False,
    open_browser: Annotated[
        bool, typer.Option("--open", help="Open the web UI in your browser.")
    ] = False,
    cors_origin: Annotated[
        list[str] | None, typer.Option("--cors-origin", help="Allow a separately hosted UI origin.")
    ] = None,
    config_path: ConfigOpt = None,
) -> None:
    """Start the local web UI and HTTP API (needs: pip install "agentlens[server]").

    Uploads are analyzed in memory and never stored. API docs: http://HOST:PORT/api/docs
    """
    try:
        import uvicorn

        from agentlens.api import create_app
    except ImportError as exc:
        raise AgentLensError(
            "AL-E031",
            f"The web server needs extra packages ({exc.name} is missing)",
            "agentlens serve",
            'Install them with: pip install "agentlens[server]"',
        ) from exc
    config, _, _ = load_config(config_path)
    if host not in ("127.0.0.1", "localhost", "::1"):
        console(stderr=True).print(
            f"Warning: binding to {escape(host)} makes AgentLens reachable from other machines."
        )
    url = f"http://{'127.0.0.1' if host in ('0.0.0.0', '::') else host}:{port}/"  # noqa: S104 - display only
    _say(
        f"AgentLens {'API' if no_ui else 'web UI'}: {url}{'api/docs' if no_ui else ''}   (Ctrl+C to stop)"
    )
    if open_browser and not no_ui:
        webbrowser.open(url)
    uvicorn.run(
        create_app(config, serve_ui=not no_ui, cors_origins=cors_origin or ()),
        host=host,
        port=port,
        log_level="warning",
    )


# ----------------------------------------------------------------- policy
@policy_app.command("templates")
def policy_templates() -> None:
    """List the bundled policy templates."""
    for name in TEMPLATE_NAMES:
        _say(f"  {name:18} {escape(template_description(name))}")
    _say("\nCopy one with: agentlens init --template <name>")


@policy_app.command("validate")
def policy_validate(
    file: Annotated[Path, typer.Argument(help="Policy YAML file.")],
    trace: Annotated[
        Path | None,
        typer.Option("--trace", help="Also warn about tool names not seen in this trace."),
    ] = None,
) -> None:
    """Validate a policy file and warn about common mistakes."""
    policy = load_policy(file)
    observed = None
    if trace is not None:
        normalized = load_trace(trace)
        observed = {e.tool_name for e in normalized.trace.events if e.tool_name}
        observed |= {e.name for e in normalized.trace.events if e.name}
    warnings = policy_warnings(policy, observed)
    _say(f"Valid policy: {escape(policy.policy_id)}")
    for warning in warnings:
        _say(f"  warning: {escape(warning)}")
    if not warnings:
        _say("No common mistakes found.")


@policy_app.command("suggest")
def policy_suggest(
    trace: TraceArg,
    output: Annotated[
        Path | None,
        typer.Option("--output", "-o", help="Write the draft here instead of printing it."),
    ] = None,
    force: ForceOpt = False,
) -> None:
    """Draft a policy from the tools observed in a trace. You classify the tools; AgentLens does not."""
    normalized = load_trace(trace)
    counts: dict[str, int] = {}
    for event in normalized.trace.events:
        if event.event_type == "tool_call" and event.tool_name:
            counts[event.tool_name] = counts.get(event.tool_name, 0) + 1
    safe_id = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in trace.stem)
    lines = [
        f"# Draft policy generated by `agentlens policy suggest` from {trace.name}.",
        "# AgentLens does NOT decide which tools are safe. For each tool listed under",
        "# 'Unclassified' below, move it into allowed_tools or forbidden_tools.",
        "# Uncomment allowed_tools only when it lists every tool the agent may use.",
        'schema_version: "1.0"',
        f"policy_id: draft-{safe_id}",
        "description: Draft policy. Review every tool before relying on it.",
        "",
        "# allowed_tools:",
        "forbidden_tools: []",
        "",
        "# Unclassified (observed in the trace):",
    ]
    lines += [
        f"#   - {json.dumps(tool)}   # {n} call(s)" for tool, n in sorted(counts.items())
    ] or ["#   (no tool calls found)"]
    text = "\n".join(lines) + "\n"
    if output is None:
        sys.stdout.write(text)
    else:
        write_text_safely(output, text, force=force, protected=(trace,))
        _say(f"Draft policy written: {escape(str(output))}")


# ----------------------------------------------------------------- rules / config / bench
@rules_app.command("list")
def rules_list(
    rule_pack: Annotated[
        Path | None, typer.Option("--rule-pack", help="A custom rule-pack file.")
    ] = None,
) -> None:
    """List the rules in the rule pack."""
    pack = load_rule_pack(rule_pack)
    table = Table(title=f"Rule pack {pack.pack_id}@{pack.pack_version}")
    for column in ("id", "name", "category", "severity", "needs policy"):
        table.add_column(column)
    for rule in pack.rules:
        table.add_row(
            rule.id,
            escape(rule.name),
            rule.category,
            rule.severity,
            "yes" if rule.requires_policy else "",
        )
    console().print(table)
    _say("Explain a rule with: agentlens explain <id>")


@config_app.command("show")
def config_show(config_path: ConfigOpt = None) -> None:
    """Print the effective configuration and where each value came from."""
    config, raw, path = load_config(config_path)
    table = Table(title="Effective configuration")
    for column in ("key", "value", "source"):
        table.add_column(column)
    for key, value, source in describe_sources(config, raw, set(), path):
        table.add_row(key, escape(json.dumps(value)), escape(source))
    console().print(table)


@bench_app.command("run")
def bench_run(
    cases: Annotated[Path, typer.Argument(help="Folder of benchmark cases.")] = Path("tests")
    / "benchmark"
    / "cases",
) -> None:
    """Score AgentLens against labeled benchmark cases."""
    from agentlens.bench import run_benchmark

    summary = run_benchmark(cases)
    table = Table(title=f"Benchmark: {len(summary.cases)} case(s) in {cases}")
    for column in ("case", "TP", "FP", "FN", "abstain ok", "reviewed"):
        table.add_column(column)
    for case in summary.cases:
        table.add_row(
            escape(case.name),
            str(case.true_positives),
            escape(", ".join(case.false_positives) or "0"),
            escape(", ".join(case.false_negatives) or "0"),
            f"{case.abstention_correct}/{case.abstention_expected}",
            "yes" if case.reviewed else "NO (draft)",
        )
    console().print(table)

    def pct(value: float | None) -> str:
        return "n/a" if value is None else f"{value:.1%}"

    _say(
        f"Precision {pct(summary.precision)}  Recall {pct(summary.recall)}  F1 {pct(summary.f1)}  "
        f"Benign false alarms {summary.benign_false_alarms}/{summary.benign_cases}"
    )
    _say(
        "Note: a small, synthetic dataset. Report scores together with the case count and labeling method."
    )


# ----------------------------------------------------------------- entry point
def run(argv: list[str] | None = None) -> int:
    """Run the CLI and return an exit code (used by `main` and by tests).

    Typer/click handle --help and usage errors themselves (usage errors exit 2,
    which matches our INVALID_INPUT code) and finish with SystemExit.
    """
    try:
        app(args=argv, prog_name="agentlens")
    except SystemExit as exc:
        if exc.code is None:
            return 0
        return exc.code if isinstance(exc.code, int) else int(ExitCode.INVALID_INPUT)
    except AgentLensError as err:
        console(stderr=True).print(escape(err.render()))
        return int(err.exit_code)
    except KeyboardInterrupt:
        console(stderr=True).print("Interrupted.")
        return int(ExitCode.ANALYSIS_FAILED)
    except Exception as exc:  # last-resort guard: never show a raw traceback by default
        # Exception text can contain trace data, so it is redacted like everything else.
        redactor = Redactor()
        if _STATE["debug"]:
            sys.stderr.write(redactor.redact_text(traceback.format_exc()))
        internal = AgentLensError(
            "AL-E090", redactor.redact_text(f"{type(exc).__name__}: {exc}"), "agentlens internals"
        )
        console(stderr=True).print(escape(internal.render()))
        return int(ExitCode.ANALYSIS_FAILED)
    return 0


def main() -> None:
    sys.exit(run())
