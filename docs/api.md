# Web UI and HTTP API

```bash
pip install -e ".[server]"        # FastAPI, Uvicorn, python-multipart
agentlens serve --open            # UI at http://127.0.0.1:8000/  API docs at /api/docs
agentlens serve --no-ui           # API only
```

## Architecture: three layers, loosely coupled

```text
 webui/ (static HTML + vanilla JS, no build)      CLI (agentlens ...)      your code / tests
            |  fetch /api/v1/...                        |                        |
            v                                           |                        |
 api/  FastAPI routes: parse uploads, map errors to HTTP |                        |
            |                                           |                        |
            +----------------------+--------------------+------------------------+
                                   v
 service.py   plain functions: detect, analyze, convert, sanitize, ... (no HTTP, no UI)
                                   v
 adapters/ -> analysis.py -> rules/ -> reporting/
```

- **The UI only uses public API routes.** A test checks every route `app.js` calls exists.
  To host the UI elsewhere, set `<meta name="agentlens-api" content="https://host:port">` in
  `webui/index.html` and start the server with `--cors-origin https://your-ui-origin`.
- **The API is a thin wrapper.** Every route calls one `agentlens.service` function, so the
  same logic can be tested without HTTP (`from agentlens import service`).
- **Nothing is stored.** Uploads are analyzed in memory and discarded. The server binds to
  127.0.0.1 unless you pass `--host`, and it warns you when you do.

## The web app

MLflow-style layout: a left sidebar and one task per page.

| Page | What it does |
|---|---|
| **Analyze** | Three numbered steps: choose a trace (drop a file or pick a bundled sample), set options (format, policy), then follow the **pipeline**: Read file, Detect format, Validate and normalize, Run checks, Build report. Each stage shows its result and timing; a failure stops the pipeline and shows the four-part error. |
| **Runs** | This tab's analyses (kept in memory only). The sidebar lists the latest runs. |
| **Run page** | Header with format, outcome, and policy tags; actions (re-run with a policy, download, share, delete). Tabs: **Overview** (stat cards, "Needs attention" list, severity donut, findings by rule and category, check results, event types, run-at-a-glance strip, how the file was read), Findings, Timeline, Checks, Trace quality, Format detection, Details. Every chart segment is clickable and opens the matching filtered tab. |
| **Formats / Rules / Policies** | Searchable format catalog with "analyze the sample" buttons, the rule pack with explanations, and policy templates with a validator. |

Attention pop-ups: toasts for results and errors (errors stay until dismissed), and a dialog
when an analysis has high or critical findings. Sharing actions warn that redaction is best-effort.

Routes: `#/analyze`, `#/runs`, `#/runs/<id>?tab=findings`, `#/formats`, `#/rules`, `#/policies`.
Everything except the offline HTML report (which has the same Overview tab) lives in
`src/agentlens/webui/`: `index.html`, `app.js`, `ui.js`, `charts.js`, `report-view.js`, two CSS files.

## Endpoints (`/api/v1`)

| Method | Path | Body (multipart) | Returns |
|---|---|---|---|
| GET | `/health` | | `{status, version, adapters}` |
| GET | `/adapters` | | every format: name, title, framework, origin, provenance |
| GET | `/rules` | | rule pack with explanations |
| GET | `/explain/{code}` | | plain-language text for a rule, finding, warning, or error code |
| GET | `/policy-templates` / `/policy-templates/{name}` | | template list / template YAML |
| GET | `/schemas/{name}` | | JSON Schema (`report`, `trace`, `policy`, `rule-pack`, `config`) |
| GET | `/samples` / `/samples/{file}` | | bundled sample list / sample file |
| POST | `/detect` | `file`, optional `input_format` | detection (chosen adapter + all candidates), event count, quality warnings |
| POST | `/analyze?format=json\|md\|html` | `file`, optional `policy` (YAML file) **or** `policy_template`, optional `input_format` | JSON report (`schemas/report.schema.json`), or a Markdown/HTML download |
| POST | `/convert` | `file`, optional `input_format` | the trace in AgentLens generic JSON (not redacted) |
| POST | `/redact-preview` | `file`, optional `pii` | what would be redacted (never the values) |
| POST | `/sanitize` | `file`, optional `pii` | `{content, replaced, kind, notice}` |
| POST | `/policy/validate` | `policy`, optional `trace` | `{valid, policy, warnings}` |

### Errors

All errors use the CLI's four-part shape:

```json
{"error": {"code": "AL-E001", "title": "Invalid JSON", "what": "Expecting value",
           "where": "bad.json line 1, column 2", "why": "...", "next": "..."}}
```

HTTP status: `422` for invalid input (AL-E0xx with exit code 2), `500` for internal errors.
Request-shape problems (for example a missing `file`) use FastAPI's standard `422` validation body.

### Examples

```bash
curl -F file=@session.jsonl http://127.0.0.1:8000/api/v1/detect
curl -F file=@trace.json -F policy_template=read-only-agent http://127.0.0.1:8000/api/v1/analyze
curl -F file=@trace.json -F policy=@policy.yaml "http://127.0.0.1:8000/api/v1/analyze?format=md" -o report.md
```

```python
from fastapi.testclient import TestClient
from agentlens.api import create_app

client = TestClient(create_app(serve_ui=False))
report = client.post("/api/v1/analyze", files={"file": ("t.json", open("t.json", "rb"))}).json()
```

## Security

- UI pages are served with a strict Content-Security-Policy (`script-src 'self'`, no inline
  scripts or styles, `connect-src 'self'`), plus `nosniff` and `no-referrer`.
- All trace text in the UI is inserted with `textContent`, never as HTML.
- The HTML report download carries its own CSP and works offline.
- Upload size is limited by `[limits] max_file_mb` (AL-E003).
- `/api/docs` (Swagger UI) loads its JavaScript from a CDN in *your browser* when you open it.
  The rest of the UI and the API make no external requests.

## Deep links

`/?sample=otlp-genai.json&policy=sample` loads and analyzes a bundled sample.
`/?view=formats` opens the format catalog. You can also pass `format=<adapter>` and `policy=template:<name>`.
