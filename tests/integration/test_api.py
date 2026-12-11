"""HTTP API tests (FastAPI TestClient). The UI is not needed for any of these."""

from __future__ import annotations

import json
import re

import jsonschema
import pytest
from fastapi.testclient import TestClient

from agentlens import service
from agentlens.api import API_PREFIX, create_app
from agentlens.config import Config, LimitsSettings
from agentlens.schemas_export import schema_for
from tests.conftest import FAKE_OPENAI_KEY, call, event

V = API_PREFIX


@pytest.fixture(scope="module")
def client():
    return TestClient(create_app())


@pytest.fixture(scope="module")
def api_only():
    return TestClient(create_app(serve_ui=False))


def upload(name: str, content: bytes | dict | list):
    data = content if isinstance(content, bytes) else json.dumps(content).encode()
    return {"file": (name, data, "application/json")}


def sample(name: str):
    return upload(name, service.get_sample(name))


# ---------------------------------------------------------------- catalog
def test_health_and_catalog(client):
    health = client.get(f"{V}/health").json()
    assert health["status"] == "ok" and health["adapters"] == 17
    adapters = client.get(f"{V}/adapters").json()
    assert {"name", "title", "origin", "provenance"} <= set(adapters[0])
    assert any(a["origin"] == "agentdebugx" for a in adapters)
    assert len(client.get(f"{V}/rules").json()["rules"]) == 13
    assert "Tool policy violation" in client.get(f"{V}/explain/SEC-002.1").json()["text"]
    assert [t["name"] for t in client.get(f"{V}/policy-templates").json()] == [
        "minimal",
        "read-only-agent",
        "customer-support",
    ]
    assert "forbidden_tools" in client.get(f"{V}/policy-templates/minimal").json()["yaml"]
    assert client.get(f"{V}/schemas/report").json()["title"] == "AgentLens report"


def test_samples_listing_and_safe_download(client):
    samples = client.get(f"{V}/samples").json()
    assert len(samples) == 17
    assert client.get(f"{V}/samples/{samples[0]['file']}").status_code == 200
    for bad in ("..%2Fpyproject.toml", "index.json", "__init__.py", "nope.json"):
        response = client.get(f"{V}/samples/{bad}")
        assert response.status_code in (404, 422), bad


def test_catalog_errors_are_structured(client):
    response = client.get(f"{V}/explain/NOPE")
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "AL-E051" and error["what"] and error["why"] and error["next"]
    assert client.get(f"{V}/policy-templates/basic").json()["error"]["code"] == "AL-E050"


# ---------------------------------------------------------------- detection
@pytest.mark.parametrize("item", service.list_samples(), ids=lambda s: s["adapter"])
def test_detect_every_sample_over_http(client, item):
    response = client.post(f"{V}/detect", files=sample(item["file"]))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["detection"]["adapter"]["name"] == item["adapter"]
    assert body["trace"]["event_count"] >= 1


def test_detect_with_forced_format(client):
    files = sample("openai-chat-tools.json")
    ok = client.post(f"{V}/detect", files=files, data={"input_format": "chat-messages"})
    assert ok.json()["detection"]["forced"] is True
    bad = client.post(
        f"{V}/detect", files=sample("openai-chat-tools.json"), data={"input_format": "claude-code"}
    )
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "AL-E007"


# ---------------------------------------------------------------- analysis
def test_analyze_returns_schema_valid_report_with_detection(client):
    response = client.post(
        f"{V}/analyze", files=sample("otlp-genai.json"), data={"policy_template": "minimal"}
    )
    assert response.status_code == 200, response.text
    report = response.json()
    jsonschema.validate(report, schema_for("report"))
    assert report["analysis"]["detection"]["adapter"]["name"] == "otlp-json"
    assert report["analysis"]["policy"]["policy_id"] == "minimal"


def test_analyze_with_uploaded_policy(client):
    files = {
        **sample("openai-chat-tools.json"),
        "policy": ("p.yaml", service.get_sample("sample-policy.yaml"), "text/yaml"),
    }
    report = client.post(f"{V}/analyze", files=files).json()
    assert {f["rule_id"] for f in report["findings"]} >= {"SEC-001", "SEC-002", "SEC-004"}


def test_analyze_markdown_and_html_downloads(client):
    md = client.post(f"{V}/analyze?format=md", files=sample("claude-code-session.jsonl"))
    assert md.status_code == 200 and md.text.startswith("# AgentLens report")
    assert "attachment" in md.headers["content-disposition"]
    html = client.post(f"{V}/analyze?format=html", files=sample("claude-code-session.jsonl"))
    assert html.status_code == 200 and "agentlens-data" in html.text
    assert "unsafe-inline" in html.headers["content-security-policy"]  # the report's own policy
    assert (
        client.post(
            f"{V}/analyze?format=pdf", files=sample("claude-code-session.jsonl")
        ).status_code
        == 422
    )


def test_analysis_errors_have_four_parts(client):
    response = client.post(f"{V}/analyze", files=upload("bad.json", b"{nope"))
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "AL-E001" and "line 1" in error["where"]
    both = client.post(
        f"{V}/analyze",
        files={
            **sample("openai-chat-tools.json"),
            "policy": ("p.yaml", b"schema_version: '1.0'\npolicy_id: p\n", "text/yaml"),
        },
        data={"policy_template": "minimal"},
    )
    assert both.json()["error"]["code"] == "AL-E031"
    bad_policy = client.post(
        f"{V}/analyze",
        files={
            **sample("openai-chat-tools.json"),
            "policy": (
                "p.yaml",
                b"schema_version: '1.0'\npolicy_id: p\nforbiden: [x]\n",
                "text/yaml",
            ),
        },
    )
    assert (
        bad_policy.json()["error"]["code"] == "AL-E021"
        and "line 3" in bad_policy.json()["error"]["where"]
    )


def test_upload_size_limit():
    small = TestClient(create_app(Config(limits=LimitsSettings(max_file_mb=0.001)), serve_ui=False))
    response = small.post(
        f"{V}/analyze", files=upload("big.json", {"events": [], "pad": "x" * 5000})
    )
    assert response.status_code == 422 and response.json()["error"]["code"] == "AL-E003"


def test_missing_file_field_is_a_validation_error(client):
    assert client.post(f"{V}/analyze").status_code == 422


# ---------------------------------------------------------------- conversion and sharing
def test_convert_returns_generic_json(client):
    data = client.post(f"{V}/convert", files=sample("crewai-events.json")).json()
    assert (
        data["source"]["format"] == "generic-json"
        and data["metadata"]["converted_from"] == "crewai-events"
    )
    redetected = client.post(f"{V}/detect", files=upload("c.json", data)).json()
    assert redetected["detection"]["adapter"]["name"] == "generic-json"


def test_redact_preview_and_sanitize_never_return_secrets(client):
    trace = {
        "events": [
            call("c1", "http_post", {"key": FAKE_OPENAI_KEY}, status="success"),
            event("f1", "final", output=f"done {FAKE_OPENAI_KEY}", status="success"),
        ]
    }
    preview = client.post(f"{V}/redact-preview", files=upload("t.json", trace))
    assert preview.status_code == 200 and FAKE_OPENAI_KEY not in preview.text
    assert preview.json()["count"] == 2 and "best-effort" in preview.json()["notice"]
    sanitized = client.post(f"{V}/sanitize", files=upload("t.json", trace)).json()
    assert FAKE_OPENAI_KEY not in sanitized["content"] and sanitized["replaced"] == 2
    report = client.post(f"{V}/analyze", files=upload("t.json", trace)).text
    assert FAKE_OPENAI_KEY not in report


def test_policy_validate(client):
    files = {
        "policy": (
            "p.yaml",
            b"schema_version: '1.0'\npolicy_id: p\nallowed_tools: [a]\nforbidden_tools: [a]\n",
            "text/yaml",
        ),
        "trace": (
            "t.json",
            json.dumps({"events": [call("c1", "b", status="success")]}).encode(),
            "application/json",
        ),
    }
    body = client.post(f"{V}/policy/validate", files=files).json()
    assert body["valid"] and any("both allowed and forbidden" in w for w in body["warnings"])
    assert any("never appears" in w for w in body["warnings"])


# ---------------------------------------------------------------- UI decoupling and headers
def test_ui_is_served_with_a_strict_csp(client):
    page = client.get("/")
    assert page.status_code == 200 and "agentlens-api" in page.text
    csp = page.headers["content-security-policy"]
    assert "script-src 'self'" in csp and "unsafe-inline" not in csp
    assert (
        client.get("/app.js").status_code == 200
        and client.get("/report-view.js").status_code == 200
    )
    assert page.headers["x-content-type-options"] == "nosniff"


def test_api_works_without_the_ui(api_only):
    assert api_only.get("/").status_code == 404
    assert api_only.get(f"{V}/health").status_code == 200
    assert api_only.post(f"{V}/analyze", files=sample("hermes-session.json")).status_code == 200


def test_ui_code_uses_only_documented_api_routes():
    """The UI must stay a thin client: every route it calls must exist in the API."""
    from importlib import resources

    js = resources.files("agentlens.webui").joinpath("app.js").read_text(encoding="utf-8")
    routes = {r.path for r in create_app(serve_ui=False).routes}
    import re

    called = set(re.findall(r'(?:getJSON|post)\("(/[a-z\-/]+)', js)) | {"/samples/{file_name}"}
    for path in called:
        assert any(r.startswith(V + path.rstrip("/").split("?")[0]) for r in routes), path
    assert ".innerHTML" not in js and "eval(" not in js


def test_service_layer_is_usable_without_http():
    """The same operations, called directly, as any other front end would."""
    content = service.get_sample("langgraph-callbacks.json")
    assert (
        service.detect(content, "lg.json")["detection"]["adapter"]["name"] == "langchain-callbacks"
    )
    result = service.analyze(content, "lg.json", policy_template="read-only-agent")
    assert result.report.analysis.policy.policy_id == "read-only-agent"
    assert service.render(result, "md").startswith("# AgentLens report")


# ---------------------------------------------------------------- web app structure
def _webui(name: str) -> str:
    from importlib import resources

    return resources.files("agentlens.webui").joinpath(name).read_text(encoding="utf-8")


def test_ui_assets_referenced_by_index_are_served(client):
    import re

    html = _webui("index.html")
    refs = re.findall(r'(?:src|href)="([a-z\-]+\.(?:js|css))"', html)
    assert {"app.js", "ui.js", "charts.js", "report-view.js", "app.css", "report-view.css"} <= set(
        refs
    )
    for ref in refs:
        assert client.get(f"/{ref}").status_code == 200, ref


def test_ui_is_compatible_with_a_strict_csp():
    """No inline styles or scripts, and no HTML injection sinks, anywhere in the UI sources."""
    html = _webui("index.html")
    assert "style=" not in html and "<style" not in html and "onclick=" not in html
    assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", html)  # only external scripts
    for name in ("app.js", "ui.js", "charts.js", "report-view.js"):
        source = _webui(name)
        for sink in (
            ".innerHTML",
            "outerHTML",
            "insertAdjacentHTML",
            "document.write",
            "eval(",
            "new Function",
        ):
            assert sink not in source, (name, sink)
        assert 'setAttribute("style"' not in source and "'style'" not in source, name


def test_every_ui_route_is_a_real_page():
    source = _webui("app.js")
    for view in ("analyze", "runs", "formats", "rules", "policies"):
        assert f'data-route="{view}"' in _webui("index.html")
        assert view in source
