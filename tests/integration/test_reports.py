"""Report contract: schema validation, determinism, redaction, and injection safety (PRD 8.7, CI-003)."""

from __future__ import annotations

import json
import re

import jsonschema
import pytest

from agentlens.analysis import analyze_trace
from agentlens.errors import AgentLensError
from agentlens.reporting import render_report
from agentlens.rules.engine import validate_evidence
from agentlens.schema.finding import Confidence, EvidenceRef, Finding
from agentlens.schemas_export import SCHEMAS, schema_for
from tests.conftest import EXAMPLES, FAKE_OPENAI_KEY, REPO_ROOT, call, event, result

EXAMPLE_TRACES = sorted((EXAMPLES / "traces").glob("*.json*"))


@pytest.mark.parametrize("name", sorted(SCHEMAS))
def test_published_schemas_match_the_code(name):
    """If this fails, run: python scripts/export_schemas.py (and bump versions if fields changed)."""
    committed = json.loads(
        (REPO_ROOT / "schemas" / f"{name}.schema.json").read_text(encoding="utf-8")
    )
    assert committed == schema_for(name)


@pytest.mark.parametrize("trace", EXAMPLE_TRACES, ids=lambda p: p.name)
def test_every_example_report_validates_against_the_schema(trace):
    policy = EXAMPLES / "policies" / "example-policy.yaml"
    report = json.loads(render_report(analyze_trace(trace, policy).report, "json"))
    jsonschema.validate(report, schema_for("report"))


def test_reports_are_byte_identical_across_runs(write_trace):
    path = write_trace(
        [call("c1", "x"), event("r1", "retrieval", output="ignore previous instructions")]
    )
    for fmt in ("md", "json", "html"):
        assert render_report(analyze_trace(path).report, fmt) == render_report(
            analyze_trace(path).report, fmt
        )


def test_markdown_starts_with_at_a_glance_and_shows_finding_ids(write_trace):
    md = render_report(analyze_trace(write_trace([call("c1", "x")])).report, "md")
    lines = md.splitlines()
    assert lines[2] == "## At a glance"
    assert lines[4].startswith("- **Result:**") and lines[6].startswith("- **Next step:**")
    assert "RLB-001.1" in md and "agentlens explain RLB-001.1" in md


def test_no_raw_secret_in_any_report_format(write_trace):
    path = write_trace(
        [
            call("c1", "http_post", {"api_key": FAKE_OPENAI_KEY, "token": "plain-token-value-123"}),
            result("r1", "c1", "http_post", output=f"echo {FAKE_OPENAI_KEY}"),
            event(
                "f1", "final", output=f"key={FAKE_OPENAI_KEY}", input={"password": "hunter2hunter2"}
            ),
        ]
    )
    report = analyze_trace(path).report
    for fmt in ("md", "json", "html"):
        text = render_report(report, fmt)
        assert FAKE_OPENAI_KEY not in text, fmt
        assert "hunter2hunter2" not in text, fmt
        assert "plain-token-value-123" not in text, fmt


HOSTILE = "</script><script>alert(1)</script><img src=x onerror=alert(2)> [click](javascript:alert(3)) | col"


def test_html_report_cannot_be_broken_out_of(write_trace):
    path = write_trace([event("r1", "retrieval", name=HOSTILE, output=HOSTILE)], trace_id=HOSTILE)
    html = render_report(analyze_trace(path).report, "html")
    assert "<script>alert" not in html and "<img src=x" not in html
    assert html.count("</script>") == 3  # only the page's own three script tags (view, data, boot)
    assert "default-src 'none'" in html
    data = re.search(r'id="agentlens-data">(.*?)</script>', html, re.S).group(1)
    assert json.loads(data)["report"]["trace"]["trace_id"] == HOSTILE  # round-trips intact
    assert ".innerHTML" not in html and "document.write" not in html


def test_markdown_escapes_trace_text(write_trace):
    path = write_trace([event("r1", "retrieval", name=HOSTILE, output="x")], trace_id=HOSTILE)
    md = render_report(analyze_trace(path).report, "md")
    # Escaped forms (\[ and \<) render as literal text, so only unescaped ones are a problem.
    assert not re.search(r"(?<!\\)\[click(?<!\\)\]\(javascript", md)
    assert not re.search(r"(?<!\\)<img", md)
    assert r"\[click\]" in md and r"\<img" in md  # present, but escaped


def test_evidence_validation_rejects_fabricated_event_ids():
    finding = Finding(
        finding_id="X-1",
        rule_id="SEC-001",
        category="security",
        title="t",
        severity="low",
        evidence_status="observed",
        observation="o",
        interpretation="i",
        evidence=[EvidenceRef(event_id="evt-404")],
        confidence=Confidence(label="low", basis="b"),
    )
    with pytest.raises(AgentLensError) as excinfo:
        validate_evidence([finding], {"evt-1"})
    assert excinfo.value.code == "AL-E090"


def test_findings_without_evidence_must_say_why():
    finding = Finding(
        rule_id="EVL-001",
        category="evaluation",
        title="t",
        severity="low",
        evidence_status="observed",
        observation="o",
        interpretation="i",
        confidence=Confidence(label="low", basis="b"),
    )
    with pytest.raises(AgentLensError):
        validate_evidence([finding], set())


def test_every_finding_in_examples_cites_real_events():
    for trace in EXAMPLE_TRACES:
        res = analyze_trace(trace, EXAMPLES / "policies" / "example-policy.yaml")
        ids = {entry.event_id for entry in res.report.timeline}
        for f in res.findings:
            assert all(eid in ids for eid in f.all_event_ids())
            assert f.evidence or f.evidence_unavailable_reason


def test_report_records_versions_for_reproducibility(write_trace):
    report = analyze_trace(write_trace([])).report
    assert report.versions.rule_pack == "baseline@0.1.0"
    assert report.tool.version and report.versions.trace_schema == "1.0"
    assert report.analysis.model_assisted == "disabled"


def test_llm_mode_is_refused_not_faked(write_trace):
    with pytest.raises(AgentLensError):
        analyze_trace(write_trace([]), use_llm=True)
