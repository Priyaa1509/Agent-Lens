"""Framework log exports: OpenAI Agents spans, CrewAI events, LangChain/LangGraph callbacks,
WebShop pages, and GAIA Open Deep Research runs.

Detection rules and field mappings are ported from AgentDebugX
``ingest/adapters/importers.py`` and ``ingest/adapters/gaia_odr.py`` (MIT License,
Copyright (c) 2024 Haofei Yu). AgentLens changes:
- A completed tool span becomes a single self-contained tool_call (arguments and
  output together) so policy checks can see which tool ran.
- LangChain start/end callbacks share a run_id, which links them via attributes.call_id.
- The GAIA parser never evaluates trace text (AgentDebugX uses ast.literal_eval);
  it extracts fields with regular expressions instead.
"""

from __future__ import annotations

import re
from typing import Any

from agentlens.adapters._util import EventBuilder, as_dict, json_arguments, opt_str, parse_iso, top
from agentlens.adapters.base import Adapter, Converted, Sniff, no, yes
from agentlens.ingestion.loader import RawTrace


def _items(raw: RawTrace, key: str) -> list[dict[str, Any]] | None:
    data = top(raw)
    if data is not None and isinstance(data.get(key), list):
        items = data[key]
    elif isinstance(raw.data, list):
        items = raw.data
    else:
        return None
    return items if items and all(isinstance(i, dict) for i in items) else None


def _label(item: dict[str, Any]) -> str:
    return str(item.get("event") or item.get("type") or item.get("name") or "").lower()


# ---------------------------------------------------------------- OpenAI Agents SDK spans
def sniff_spans(raw: RawTrace) -> Sniff:
    data = top(raw)
    if data is not None and isinstance(data.get("spans"), list):
        return yes(70, "top-level 'spans' list")
    items = _items(raw, "spans")
    if items and all(
        "span_id" in i or "span_data" in i or i.get("object") == "trace.span" for i in items
    ):
        return yes(65, "every item is a span (span_id / span_data)")
    return no("needs a 'spans' list or a list of span objects")


def convert_spans(raw: RawTrace) -> Converted:
    data = top(raw) or {}
    builder = EventBuilder()
    for span in _items(raw, "spans") or []:
        inner = as_dict(span.get("span_data"), span)
        kind = str(inner.get("type") or span.get("span_type") or inner.get("name") or "").lower()
        error = span.get("error") or inner.get("error")
        error_text = opt_str(error.get("message") if isinstance(error, dict) else error)
        started, ended = parse_iso(span.get("started_at")), parse_iso(span.get("ended_at"))
        common: dict[str, Any] = {
            "event_id": opt_str(span.get("span_id") or span.get("id")),
            "parent_event_id": opt_str(span.get("parent_id") or span.get("parent_span_id")),
            "timestamp": started,
            "duration_ms": span.get("duration_ms")
            if isinstance(span.get("duration_ms"), (int, float))
            else None,
            "status": "failure" if error_text else ("success" if ended else None),
            "attributes": {
                "source_format": "openai-agents-spans",
                "span_type": kind,
                "error": error_text,
                "ended_at": ended,
            },
        }
        output = inner.get("output", inner.get("result"))
        if "tool" in kind or "function" in kind:
            builder.add(
                "tool_call",
                actor="agent",
                tool_name=opt_str(inner.get("name") or span.get("name")),
                tool_arguments=json_arguments(inner.get("input", inner.get("arguments"))),
                output=output if output is not None else error_text,
                **common,
            )
        elif any(k in kind for k in ("generation", "llm", "chat", "response")):
            builder.add(
                "model_call",
                actor="agent",
                name=opt_str(inner.get("model")) or "generation",
                input=inner.get("input"),
                output=output,
                **common,
            )
        elif "handoff" in kind:
            builder.add(
                "handoff",
                actor="agent",
                name=opt_str(inner.get("to_agent") or inner.get("name")),
                input=inner.get("from_agent"),
                output=inner.get("to_agent"),
                **common,
            )
        else:
            builder.add(
                "unknown",
                actor="agent",
                name=opt_str(inner.get("name") or span.get("agent")) or kind,
                input=inner.get("input"),
                output=output,
                **common,
            )
    return Converted(
        events=builder.events,
        trace_id=opt_str(data.get("trace_id")),
        framework="openai-agents",
        notes=builder.notes(),
    )


# ---------------------------------------------------------------- CrewAI events
def _looks_crewai(item: dict[str, Any]) -> bool:
    text = _label(item)
    return (
        "crewai" in text
        or "task" in text
        or "crew" in item
        or text.startswith(("tool_usage", "agent_execution"))
    )


def sniff_crewai(raw: RawTrace) -> Sniff:
    items = _items(raw, "events")
    if items and all(_looks_crewai(i) for i in items):
        return yes(
            80, f"every event looks like a CrewAI event bus record (e.g. '{_label(items[0])}')"
        )
    return no("events do not look like CrewAI records (crew/task/tool_usage names)")


def convert_crewai(raw: RawTrace) -> Converted:
    data = top(raw) or {}
    builder = EventBuilder()
    for item in _items(raw, "events") or []:
        name = _label(item)
        error = opt_str(item.get("error") or item.get("exception"))
        ts = parse_iso(item.get("timestamp"))
        base = {
            "source_format": "crewai-events",
            "crewai_event": name,
            "error": error,
            "agent": opt_str(item.get("agent") or item.get("agent_name") or item.get("crew")),
        }
        if "tool" in name:
            tool = opt_str(item.get("tool_name") or item.get("tool"))
            if any(w in name for w in ("finished", "completed", "error", "failed")):
                builder.add(
                    "tool_result",
                    actor="tool",
                    tool_name=tool,
                    timestamp=ts,
                    output=item.get("output", item.get("result")) if not error else error,
                    status="failure" if error or "error" in name or "failed" in name else "success",
                    attributes=base,
                )
            else:
                builder.add(
                    "tool_call",
                    actor="agent",
                    tool_name=tool,
                    timestamp=ts,
                    tool_arguments=json_arguments(
                        item.get("tool_args", item.get("args", item.get("input")))
                    ),
                    attributes=base,
                )
        elif "llm" in name:
            builder.add(
                "model_call",
                actor="agent",
                name="llm",
                timestamp=ts,
                input=item.get("input"),
                output=item.get("output", item.get("response")),
                status="failure" if error else None,
                attributes=base,
            )
        else:
            builder.add(
                "error" if error else "model_call",
                actor="agent",
                name=name,
                timestamp=ts,
                input=item.get("input", item.get("task")),
                output=item.get("output", item.get("result")) or error,
                attributes=base,
            )
    return Converted(
        events=builder.events,
        trace_id=opt_str(data.get("trace_id")),
        framework="crewai",
        notes=builder.notes(),
    )


# ---------------------------------------------------------------- LangChain / LangGraph callbacks
def _looks_langchain(item: dict[str, Any]) -> bool:
    text = _label(item)
    return (text.startswith("on_") or "run_id" in item or "parent_run_id" in item) and any(
        t in text for t in ("chain", "tool", "llm", "chat", "graph", "retriever")
    )


def sniff_langchain(raw: RawTrace) -> Sniff:
    items = _items(raw, "events")
    if items and all(_looks_langchain(i) for i in items):
        return yes(85, f"every record is a LangChain callback (e.g. '{_label(items[0])}')")
    return no("records are not LangChain callbacks (on_tool_start, on_llm_end, ... with run_id)")


def convert_langchain(raw: RawTrace) -> Converted:
    data = top(raw) or {}
    builder = EventBuilder()
    start_ids: dict[str, str] = {}
    for item in _items(raw, "events") or []:
        name = _label(item)
        run_id = opt_str(item.get("run_id"))
        payload = as_dict(item.get("data"), item)
        inputs = payload.get("inputs", payload.get("input", item.get("input_str")))
        outputs = payload.get("outputs", payload.get("output"))
        error = opt_str(item.get("error") or payload.get("error"))
        parent = opt_str(item.get("parent_run_id"))
        if parent is None and isinstance(item.get("parent_ids"), list) and item["parent_ids"]:
            parent = opt_str(item["parent_ids"][-1])
        event_id = f"{run_id}:{name}" if run_id else None
        base = {
            "source_format": "langchain-callbacks",
            "callback": name,
            "call_id": run_id,
            "error": error,
        }
        common: dict[str, Any] = {
            "event_id": event_id,
            "parent_event_id": start_ids.get(parent or ""),
            "timestamp": parse_iso(item.get("timestamp")),
            "attributes": base,
        }
        node = opt_str(item.get("name") or item.get("node") or item.get("agent"))
        if "tool" in name:
            if "start" in name:
                eid = builder.add(
                    "tool_call",
                    actor="agent",
                    tool_name=node,
                    tool_arguments=json_arguments(inputs),
                    **common,
                )
                if run_id:
                    start_ids[run_id] = eid
            else:
                builder.add(
                    "tool_result",
                    actor="tool",
                    tool_name=node,
                    output=outputs if not error else error,
                    status="failure" if error or "error" in name else "success",
                    **common,
                )
        elif "retriever" in name and "end" in name:
            builder.add("retrieval", actor="tool", name=node, output=outputs, **common)
        elif any(t in name for t in ("llm", "chat")):
            builder.add(
                "model_call",
                actor="agent",
                name=node,
                input=inputs if "start" in name else None,
                output=outputs,
                status="failure" if error else None,
                **common,
            )
        else:
            eid = builder.add(
                "error" if error else "unknown",
                actor="agent",
                name=node or name,
                input=inputs,
                output=outputs or error,
                **common,
            )
            if run_id and "start" in name:
                start_ids[run_id] = eid
    return Converted(
        events=builder.events,
        trace_id=opt_str(data.get("trace_id")),
        framework="langgraph",
        notes=builder.notes(),
    )


# ---------------------------------------------------------------- WebShop pages
def _looks_page(item: Any) -> bool:
    return (
        isinstance(item, dict)
        and ("page" in item or "url" in item)
        and any(k in item for k in ("content", "text", "goal", "observation"))
    )


def sniff_webshop(raw: RawTrace) -> Sniff:
    items = raw.data if isinstance(raw.data, list) else [raw.data]
    if items and all(_looks_page(i) for i in items):
        return yes(60, "every record is a web page observation (url/page + content)")
    return no("records are not web pages with url/page and content")


def convert_webshop(raw: RawTrace) -> Converted:
    items = raw.data if isinstance(raw.data, list) else [raw.data]
    builder = EventBuilder()
    goal = None
    for page in items:
        goal = goal or opt_str(page.get("goal") or page.get("instruction"))
        builder.add(
            "retrieval",
            actor="tool",
            name="web_page",
            input={"url": page.get("url"), "page": page.get("page")},
            output=page.get("content") or page.get("text") or page.get("observation"),
            attributes={"source_format": "webshop-pages"},
        )
    first = items[0] if items else {}
    return Converted(
        events=builder.events,
        trace_id=opt_str(first.get("task_id") or first.get("asin")),
        framework="webshop",
        metadata={"goal": goal} if goal else {},
        notes=builder.notes(),
    )


# ---------------------------------------------------------------- GAIA Open Deep Research
ROLE_RE = re.compile(r"role=<MessageRole\.[^:]+: '([^']+)'>")
TEXT_RE = re.compile(r"'text': '((?:[^'\\]|\\.)*)'")
TOOL_NAME_RE = re.compile(r"'name': '([^']+)'")
ESCAPES = {"\\n": "\n", "\\t": "\t", "\\'": "'", '\\"': '"', "\\\\": "\\"}


def _unescape(text: str) -> str:
    return re.sub(r"\\[nt'\"\\]", lambda m: ESCAPES[m.group(0)], text)


def sniff_gaia(raw: RawTrace) -> Sniff:
    data = top(raw)
    if data is None:
        return no("needs a single top-level object")
    if isinstance(data.get("intermediate_steps"), list) and ("task_id" in data or "task" in data):
        return yes(90, "has GAIA ODR 'intermediate_steps' and a task")
    if isinstance(data.get("task"), dict) and "Question" in data["task"] and "task_id" in data:
        return yes(85, "has a GAIA task with a 'Question'")
    return no("no GAIA 'intermediate_steps' or task 'Question'")


def convert_gaia(raw: RawTrace) -> Converted:
    data = top(raw) or {}
    task = as_dict(data.get("task"))
    builder = EventBuilder()
    notes: list[str] = []
    question = opt_str(task.get("Question"))
    if question:
        builder.add(
            "user_input", actor="user", input=question, attributes={"source_format": "gaia-odr"}
        )
    unparsed = 0
    for blob in data.get("intermediate_steps") or []:
        if not isinstance(blob, str):
            continue
        role_match = ROLE_RE.search(blob)
        texts = [_unescape(t) for t in TEXT_RE.findall(blob)]
        if not role_match:
            unparsed += 1
            builder.add(
                "unknown",
                name="unparsed_step",
                output=blob[:4000],
                attributes={"source_format": "gaia-odr"},
            )
            continue
        role, text = role_match.group(1), "\n".join(texts) or None
        base = {"source_format": "gaia-odr", "role": role}
        if role == "user":
            builder.add("user_input", actor="user", input=text, attributes=base)
        elif role == "system":
            builder.add(
                "unknown", actor="system", name="system_prompt", output=text, attributes=base
            )
        elif role == "tool-call":
            names = TOOL_NAME_RE.findall(blob)
            builder.add(
                "tool_call",
                actor="agent",
                tool_name=names[0] if names else None,
                output=text,
                attributes=base,
            )
        elif role == "tool-response":
            builder.add("tool_result", actor="tool", output=text, attributes=base)
        else:
            builder.add("model_call", actor="agent", output=text, attributes=base)
    status = opt_str(data.get("status"))
    if status == "ok":
        builder.add(
            "final",
            actor="agent",
            output=data.get("prediction"),
            status="success",
            attributes={"source_format": "gaia-odr", "gold": data.get("gold")},
        )
    elif status is not None:
        builder.add(
            "error",
            actor="system",
            output=data.get("error") or status,
            status="failure",
            attributes={"source_format": "gaia-odr", "status": status},
        )
    if unparsed:
        notes.append(f"{unparsed} intermediate step(s) could not be parsed and are kept as text")
    metadata = {
        k: data.get(k)
        for k in ("level", "status", "prediction", "gold", "elapsed_seconds")
        if data.get(k) is not None
    }
    if question:
        metadata["goal"] = question
    return Converted(
        events=builder.events,
        trace_id=opt_str(data.get("task_id")) or raw.path.stem,
        framework="gaia-open-deep-research",
        metadata=metadata,
        notes=[
            *builder.notes(),
            *notes,
            "message text is extracted with patterns, never evaluated as code",
        ],
    )


OPENAI_AGENTS_SPANS = Adapter(
    name="openai-agents-spans",
    title="OpenAI Agents SDK spans",
    framework="openai-agents",
    description="Span dumps from the OpenAI Agents SDK tracing processor (generation, function, handoff spans).",
    origin="agentdebugx",
    provenance="AgentDebugX 'openai_agents_spans' importer and OpenAI Agents span shape",
    sniff=sniff_spans,
    convert=convert_spans,
)
CREWAI_EVENTS = Adapter(
    name="crewai-events",
    title="CrewAI event bus log",
    framework="crewai",
    description="CrewAI event bus records (task, LLM, and tool_usage started/finished/error events).",
    origin="agentdebugx",
    provenance="AgentDebugX 'crewai_events' importer and its tests (synthetic samples)",
    sniff=sniff_crewai,
    convert=convert_crewai,
)
LANGCHAIN_CALLBACKS = Adapter(
    name="langchain-callbacks",
    title="LangChain / LangGraph callbacks",
    framework="langgraph",
    description="Callback or astream_events records such as on_tool_start / on_tool_end with run_id links.",
    origin="agentdebugx",
    provenance="AgentDebugX 'langgraph_callbacks' importer and LangChain callback names",
    sniff=sniff_langchain,
    convert=convert_langchain,
)
WEBSHOP_PAGES = Adapter(
    name="webshop-pages",
    title="WebShop page log",
    framework="webshop",
    description="A list of web pages the agent visited (url/page plus content). Pages are treated as untrusted content.",
    origin="agentdebugx",
    provenance="AgentDebugX 'webshop_pages' importer",
    sniff=sniff_webshop,
    convert=convert_webshop,
)
GAIA_ODR = Adapter(
    name="gaia-odr",
    title="GAIA Open Deep Research run",
    framework="gaia-open-deep-research",
    description="GAIA harness output: a task, smolagents ChatMessage step strings, prediction, and status.",
    origin="agentdebugx",
    provenance="AgentDebugX 'gaia_odr' importer and its tests (synthetic samples)",
    sniff=sniff_gaia,
    convert=convert_gaia,
)
