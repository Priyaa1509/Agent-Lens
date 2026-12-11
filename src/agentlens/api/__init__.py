"""HTTP API for AgentLens (FastAPI). Install with: pip install "agentlens[server]".

Design rules:
- Every route is a thin wrapper around a function in `agentlens.service`. No
  analysis logic lives here, and none of it depends on the web UI.
- The web UI is optional (`serve_ui=False` gives a pure API) and talks to the
  API only through these documented routes.
- Errors are AgentLensError rendered as JSON with the same what/where/why/next
  parts as the CLI.
- Nothing is stored: uploads are analyzed in memory and discarded. The server
  binds to 127.0.0.1 by default (see `agentlens serve`).

Interactive API docs are served at /api/docs.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from importlib import resources
from typing import Annotated, Any

from fastapi import FastAPI, File, Form, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles

from agentlens import __version__, service
from agentlens.config import Config
from agentlens.errors import AgentLensError, ExitCode

API_PREFIX = "/api/v1"
UI_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
)
REPORT_CSP = (
    "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:"
)
STATUS_FOR_EXIT = {
    ExitCode.INVALID_INPUT: 422,
    ExitCode.OUTPUT_FAILED: 409,
    ExitCode.ANALYSIS_FAILED: 500,
}

UploadArg = Annotated[
    UploadFile, File(description="Trace file (.json or .jsonl), any supported format.")
]
FormatArg = Annotated[
    str | None, Form(description="Force an adapter by name; omit to auto-detect.")
]


def error_body(err: AgentLensError) -> dict[str, Any]:
    return {
        "error": {
            "code": err.code,
            "title": err.spec.title,
            "what": err.what,
            "where": err.where,
            "why": err.spec.why,
            "next": err.next_step,
        }
    }


def create_app(
    config: Config | None = None, *, serve_ui: bool = True, cors_origins: Sequence[str] = ()
) -> FastAPI:
    """Build the app. Tests call this directly with FastAPI's TestClient."""
    config = config or Config()
    max_bytes = config.limits.to_limits().max_file_bytes
    app = FastAPI(
        title="AgentLens API",
        version=__version__,
        description="Evidence-driven diagnostics for saved AI-agent traces. Local-first; nothing is stored.",
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    if cors_origins:
        # Only for running the UI from a different origin during development.
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(cors_origins),
            allow_methods=["GET", "POST"],
            allow_headers=["*"],
        )

    @app.middleware("http")
    async def security_headers(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if not request.url.path.startswith("/api/docs"):
            response.headers.setdefault("Content-Security-Policy", UI_CSP)
        return response

    @app.exception_handler(AgentLensError)
    async def agentlens_error(_: Request, err: AgentLensError) -> JSONResponse:
        return JSONResponse(error_body(err), status_code=STATUS_FOR_EXIT.get(err.exit_code, 500))

    async def read_upload(upload: UploadFile) -> bytes:
        data = await upload.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise AgentLensError(
                "AL-E003", f"Upload is larger than {max_bytes:,} bytes", upload.filename or "upload"
            )
        return data

    async def read_text(upload: UploadFile | None) -> str | None:
        if upload is None:
            return None
        try:
            return (await read_upload(upload)).decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise AgentLensError(
                "AL-E009", "Policy file is not valid UTF-8", upload.filename or "policy"
            ) from exc

    # ------------------------------------------------------------- catalog
    @app.get(f"{API_PREFIX}/health", tags=["catalog"])
    def health() -> dict[str, Any]:
        return service.health()

    @app.get(f"{API_PREFIX}/adapters", tags=["catalog"])
    def adapters() -> list[dict[str, str]]:
        """Every supported trace format, with where its mapping comes from."""
        return service.list_adapters()

    @app.get(f"{API_PREFIX}/rules", tags=["catalog"])
    def rules() -> dict[str, Any]:
        return service.list_rules()

    @app.get(f"{API_PREFIX}/explain/{{code}}", tags=["catalog"])
    def explain(code: str) -> dict[str, str]:
        return service.explain(code)

    @app.get(f"{API_PREFIX}/policy-templates", tags=["policy"])
    def policy_templates() -> list[dict[str, str]]:
        return service.list_policy_templates()

    @app.get(f"{API_PREFIX}/policy-templates/{{name}}", tags=["policy"])
    def policy_template(name: str) -> dict[str, str]:
        return service.get_policy_template(name)

    @app.get(f"{API_PREFIX}/schemas/{{name}}", tags=["catalog"])
    def schema(name: str) -> dict[str, Any]:
        return service.get_schema(name)

    @app.get(f"{API_PREFIX}/samples", tags=["samples"])
    def samples() -> list[dict[str, str]]:
        return service.list_samples()

    @app.get(f"{API_PREFIX}/samples/{{file_name}}", tags=["samples"])
    def sample(file_name: str) -> Response:
        return Response(
            service.get_sample(file_name),
            media_type="application/octet-stream",
            headers={"Content-Disposition": f'attachment; filename="{file_name}"'},
        )

    # ------------------------------------------------------------- traces
    @app.post(f"{API_PREFIX}/detect", tags=["traces"])
    async def detect(file: UploadArg, input_format: FormatArg = None) -> dict[str, Any]:
        """Which adapter would read this file, every format's score, and trace-quality warnings."""
        return service.detect(
            await read_upload(file), file.filename or "upload.json", input_format, config
        )

    @app.post(f"{API_PREFIX}/analyze", tags=["traces"], response_model=None)
    async def analyze(
        file: UploadArg,
        policy: Annotated[UploadFile | None, File(description="Optional policy YAML.")] = None,
        policy_template: Annotated[
            str | None, Form(description="Or a bundled template name.")
        ] = None,
        input_format: FormatArg = None,
        fmt: Annotated[str, Query(alias="format", pattern="^(json|md|html)$")] = "json",
    ) -> Response | dict[str, Any]:
        """Run every check. Returns the JSON report (schemas/report.schema.json), or Markdown/HTML."""
        result = service.analyze(
            await read_upload(file),
            file.filename or "upload.json",
            policy_text=await read_text(policy),
            policy_name=policy.filename if policy else None,
            policy_template=policy_template or None,
            input_format=input_format or None,
            config=config,
        )
        stem = (file.filename or "trace").rsplit(".", 1)[0] or "trace"
        if fmt == "md":
            return PlainTextResponse(
                service.render(result, "md"),
                media_type="text/markdown",
                headers={"Content-Disposition": f'attachment; filename="{stem}.md"'},
            )
        if fmt == "html":
            return HTMLResponse(
                service.render(result, "html"),
                headers={
                    "Content-Disposition": f'attachment; filename="{stem}.html"',
                    "Content-Security-Policy": REPORT_CSP,
                },
            )
        return result.report.model_dump(mode="json")

    @app.post(f"{API_PREFIX}/convert", tags=["traces"])
    async def convert(file: UploadArg, input_format: FormatArg = None) -> dict[str, Any]:
        """Convert any supported format to the AgentLens generic JSON format."""
        return service.convert(
            await read_upload(file), file.filename or "upload.json", input_format, config
        )

    @app.post(f"{API_PREFIX}/redact-preview", tags=["sharing"])
    async def redact_preview(
        file: UploadArg, pii: Annotated[bool, Form()] = False
    ) -> dict[str, Any]:
        return service.redact_preview(
            await read_upload(file), file.filename or "upload.json", pii, config
        )

    @app.post(f"{API_PREFIX}/sanitize", tags=["sharing"])
    async def sanitize(file: UploadArg, pii: Annotated[bool, Form()] = False) -> dict[str, Any]:
        """Return a copy with secrets replaced by stable placeholders. Review it before sharing."""
        return service.sanitize(
            await read_upload(file), file.filename or "upload.json", pii, config
        )

    @app.post(f"{API_PREFIX}/policy/validate", tags=["policy"])
    async def policy_validate(
        policy: Annotated[UploadFile, File(description="Policy YAML.")],
        trace: Annotated[
            UploadFile | None, File(description="Optional trace to check tool names against.")
        ] = None,
    ) -> dict[str, Any]:
        text = await read_text(policy)
        assert text is not None
        trace_bytes = await read_upload(trace) if trace is not None else None
        return service.validate_policy(
            text,
            policy.filename or "policy.yaml",
            trace_bytes,
            trace.filename if trace and trace.filename else "trace.json",
        )

    if serve_ui:
        ui_dir = resources.files("agentlens").joinpath("webui")
        app.mount("/", StaticFiles(directory=str(ui_dir), html=True), name="ui")
    return app


__all__ = ["API_PREFIX", "create_app"]
