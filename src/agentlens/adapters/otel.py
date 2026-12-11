"""OpenTelemetry OTLP/JSON traces (AgentLens-native adapter).

Built from public specifications, not ported: the OTLP/JSON encoding
(resourceSpans -> scopeSpans -> spans), the OpenTelemetry GenAI semantic
conventions (``gen_ai.operation.name``, ``gen_ai.tool.name``, ...), and the
OpenInference conventions used by Arize Phoenix (``openinference.span.kind``,
``tool.name``, ``input.value``, ``output.value``). It has not yet been verified
against real exports, so check the adapter notes on your first run.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from agentlens.adapters._util import EventBuilder, as_dict, iso, json_arguments, opt_str
from agentlens.adapters.base import Adapter, Converted, Sniff, no, yes
from agentlens.ingestion.loader import RawTrace

TOOL_OPS = {"execute_tool"}
MODEL_OPS = {"chat", "text_completion", "generate_content", "completion"}


def _payloads(raw: RawTrace) -> list[dict[str, Any]]:
    """OTLP export: one object, or JSONL with one ExportTraceServiceRequest per line."""
    items = raw.data if isinstance(raw.data, list) else [raw.data]
    return [i for i in items if isinstance(i, dict) and isinstance(i.get("resourceSpans"), list)]


def sniff_otlp(raw: RawTrace) -> Sniff:
    payloads = _payloads(raw)
    items = raw.data if isinstance(raw.data, list) else [raw.data]
    if payloads and len(payloads) == len(items):
        return yes(95, "OTLP/JSON 'resourceSpans'")
    return no("no OTLP 'resourceSpans'")


def _value(v: Any) -> Any:
    """Decode an OTLP AnyValue."""
    if not isinstance(v, dict):
        return v
    for key in ("stringValue", "boolValue", "doubleValue"):
        if key in v:
            return v[key]
    if "intValue" in v:
        try:
            return int(v["intValue"])
        except (TypeError, ValueError):
            return v["intValue"]
    if "arrayValue" in v:
        return [_value(x) for x in v["arrayValue"].get("values", [])]
    if "kvlistValue" in v:
        return _attrs(v["kvlistValue"].get("values", []))
    return None


def _attrs(items: Any) -> dict[str, Any]:
    if not isinstance(items, list):
        return {}
    return {i["key"]: _value(i.get("value")) for i in items if isinstance(i, dict) and "key" in i}


def _nanos_to_iso(value: Any) -> str | None:
    try:
        nanos = int(value)
    except (TypeError, ValueError):
        return None
    if nanos <= 0:
        return None
    return iso(datetime.fromtimestamp(nanos / 1e9, tz=UTC))


def _status(span: dict[str, Any]) -> tuple[str | None, str | None]:
    status = as_dict(span.get("status"))
    code = status.get("code")
    if code in (2, "STATUS_CODE_ERROR", "ERROR"):
        return "failure", opt_str(status.get("message"))
    if code in (1, "STATUS_CODE_OK", "OK"):
        return "success", None
    return None, None


def convert_otlp(raw: RawTrace) -> Converted:
    builder = EventBuilder()
    trace_ids: set[str] = set()
    services: set[str] = set()
    spans: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for payload in _payloads(raw):
        for resource_spans in payload["resourceSpans"]:
            if not isinstance(resource_spans, dict):
                continue
            resource = _attrs((resource_spans.get("resource") or {}).get("attributes"))
            if resource.get("service.name"):
                services.add(str(resource["service.name"]))
            scopes = (
                resource_spans.get("scopeSpans")
                or resource_spans.get("instrumentationLibrarySpans")
                or []
            )
            for scope in scopes:
                for span in scope.get("spans", []) if isinstance(scope, dict) else []:
                    if isinstance(span, dict):
                        spans.append((span, resource))
    # OTLP does not guarantee order; sort by start time, keeping export order for ties.
    spans.sort(key=lambda pair: int(pair[0].get("startTimeUnixNano") or 0))
    for span, resource in spans:
        a = _attrs(span.get("attributes"))
        trace_ids.add(str(span.get("traceId", "")))
        op = str(a.get("gen_ai.operation.name") or "").lower()
        kind = str(a.get("openinference.span.kind") or "").upper()
        status, message = _status(span)
        start, end = span.get("startTimeUnixNano"), span.get("endTimeUnixNano")
        try:
            duration = (int(end) - int(start)) / 1e6 if start and end else None
        except (TypeError, ValueError):
            duration = None
        common: dict[str, Any] = {
            "event_id": opt_str(span.get("spanId")),
            "parent_event_id": opt_str(span.get("parentSpanId")),
            "timestamp": _nanos_to_iso(start),
            "duration_ms": duration if duration is not None and duration >= 0 else None,
            "status": status,
            "attributes": {
                "source_format": "otlp",
                "span_name": span.get("name"),
                "status_message": message,
                "otel_attributes": a,
                "service": resource.get("service.name"),
            },
        }
        input_value = a.get("input.value") or a.get("gen_ai.prompt")
        output_value = a.get("output.value") or a.get("gen_ai.completion")
        if op in TOOL_OPS or kind == "TOOL":
            builder.add(
                "tool_call",
                actor="agent",
                tool_name=opt_str(
                    a.get("gen_ai.tool.name") or a.get("tool.name") or span.get("name")
                ),
                tool_arguments=json_arguments(a.get("gen_ai.tool.call.arguments") or input_value),
                output=a.get("gen_ai.tool.call.result") or output_value or message,
                **{
                    **common,
                    "attributes": {
                        **common["attributes"],
                        "call_id": opt_str(a.get("gen_ai.tool.call.id")),
                    },
                },
            )
        elif op in MODEL_OPS or kind == "LLM":
            builder.add(
                "model_call",
                actor="agent",
                name=opt_str(a.get("gen_ai.request.model") or a.get("llm.model_name")),
                input=input_value,
                output=output_value,
                **common,
            )
        elif kind == "RETRIEVER" or "retriev" in op:
            builder.add(
                "retrieval",
                actor="tool",
                name=opt_str(span.get("name")),
                input=input_value,
                output=output_value,
                **common,
            )
        elif "handoff" in op:
            builder.add("handoff", actor="agent", name=opt_str(span.get("name")), **common)
        else:
            # Generic spans (chains, agents, HTTP calls) keep their failure in `status`.
            builder.add(
                "unknown",
                actor="agent",
                name=opt_str(a.get("gen_ai.agent.name") or span.get("name")),
                input=input_value,
                output=output_value or message,
                **common,
            )
    notes = builder.notes()
    if len(trace_ids) > 1:
        notes.append(
            f"the file contains {len(trace_ids)} OTel trace IDs; they are analyzed together as one run"
        )
    return Converted(
        events=builder.events,
        trace_id=next(iter(trace_ids)) if len(trace_ids) == 1 else None,
        framework=", ".join(sorted(services)) or "opentelemetry",
        notes=notes,
    )


OTLP_JSON = Adapter(
    name="otlp-json",
    title="OpenTelemetry OTLP/JSON",
    framework="opentelemetry",
    description="OTLP/JSON trace exports (resourceSpans). Reads GenAI (gen_ai.*) and OpenInference span attributes.",
    origin="agentlens",
    provenance="Public OTLP/JSON, OpenTelemetry GenAI, and OpenInference specs; not yet checked against real exports",
    sniff=sniff_otlp,
    convert=convert_otlp,
)
