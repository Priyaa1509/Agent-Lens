"""Coding-agent session logs: Claude Code, Codex rollouts, and OpenClaw.

Detection rules and field mappings are ported from AgentDebugX
``ingest/adapters/importers.py`` (MIT License, Copyright (c) 2024 Haofei Yu).
Control/UI records are skipped and counted in the adapter notes so nothing
disappears silently. A tool result is marked failed only when the log says so
explicitly (``is_error``, ``success: false``, or a non-zero exit code).
"""

from __future__ import annotations

from typing import Any

from agentlens.adapters._util import (
    EventBuilder,
    as_dict,
    content_text,
    dict_records,
    epoch_auto_ms,
    json_arguments,
    opt_str,
    parse_iso,
)
from agentlens.adapters.base import Adapter, Converted, Sniff, no, yes
from agentlens.ingestion.loader import RawTrace


def _skipped_note(counts: dict[str, int]) -> list[str]:
    if not counts:
        return []
    detail = ", ".join(f"{name} x{n}" for name, n in sorted(counts.items()))
    return [f"skipped records that are not agent actions: {detail}"]


def _blocks(content: Any) -> list[dict[str, Any]]:
    if isinstance(content, list):
        return [b for b in content if isinstance(b, dict)]
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return [] if content is None else [{"type": "text", "text": str(content)}]


def _block_text(block: dict[str, Any]) -> str | None:
    if isinstance(block.get("text"), str):
        return str(block["text"])
    return content_text(block.get("content"))


# ---------------------------------------------------------------- Claude Code
CLAUDE_CONTROL_TYPES = {"mode", "permission-mode", "file-history-snapshot", "ai-title", "last-prompt",
                        "attachment", "system", "summary"}  # fmt: skip
CONTROL_PREFIXES = ("<local-command-caveat>", "<local-command-stdout>", "<local-command-stderr>",
                    "<command-name>", "<command-message>")  # fmt: skip


def sniff_claude_code(raw: RawTrace) -> Sniff:
    items = dict_records(raw)
    if not items:
        return no("needs a list of JSON objects (Claude Code session JSONL)")
    messages = [
        i for i in items
        if i.get("type") in {"user", "assistant"} and isinstance(i.get("message"), dict)
        and i["message"].get("role") == i.get("type") and "uuid" in i and "sessionId" in i
    ]  # fmt: skip
    if not messages:
        return no("no user/assistant records with message, uuid, and sessionId")
    if all("sessionId" in i or i.get("type") in CLAUDE_CONTROL_TYPES for i in items):
        return yes(
            95, f"{len(messages)} Claude Code transcript records (uuid + sessionId + message)"
        )
    return no("some records lack Claude Code's sessionId")


def _claude_is_control(record: dict[str, Any], blocks: list[dict[str, Any]]) -> bool:
    if record.get("isMeta") is True or record.get("isCompactSummary") is True:
        return True
    has_result = any(b.get("type") == "tool_result" for b in blocks)
    if record.get("toolUseResult") is not None and not has_result:
        return True
    origin = record.get("origin")
    if isinstance(origin, dict) and origin.get("kind") == "system":
        return True
    return any((_block_text(b) or "").lstrip().startswith(CONTROL_PREFIXES) for b in blocks)


def convert_claude_code(raw: RawTrace) -> Converted:
    items = dict_records(raw) or []
    builder = EventBuilder()
    skipped: dict[str, int] = {}
    tool_names: dict[str, str] = {}
    last_event_for_uuid: dict[str, str] = {}
    metadata: dict[str, Any] = {}
    session_id = None
    for line, record in enumerate(items, start=1):
        rtype = opt_str(record.get("type")) or "<missing>"
        session_id = session_id or opt_str(record.get("sessionId"))
        for key in ("cwd", "version", "gitBranch"):
            if record.get(key) is not None:
                metadata.setdefault(f"claude_code_{key}", record[key])
        message = record.get("message")
        if rtype not in {"user", "assistant"} or not isinstance(message, dict):
            skipped[rtype] = skipped.get(rtype, 0) + 1
            continue
        blocks = _blocks(message.get("content"))
        if rtype == "user" and _claude_is_control(record, blocks):
            skipped["user control record"] = skipped.get("user control record", 0) + 1
            continue
        uuid = opt_str(record.get("uuid"))
        parent = last_event_for_uuid.get(opt_str(record.get("parentUuid")) or "")
        ts = parse_iso(record.get("timestamp"))
        last = None
        for index, block in enumerate(blocks):
            btype = opt_str(block.get("type")) or "text"
            base = {"source_format": "claude-code", "line": line, "block_type": btype}
            event_id = f"{uuid}#{index}" if uuid else None
            if btype == "tool_result":
                call_id = opt_str(block.get("tool_use_id"))
                last = builder.add(
                    "tool_result",
                    event_id=event_id,
                    parent_event_id=parent,
                    timestamp=ts,
                    actor="tool",
                    tool_name=tool_names.get(call_id or ""),
                    output=_block_text(block),
                    status="failure" if block.get("is_error") is True else None,
                    attributes={**base, "call_id": call_id},
                )
            elif btype == "tool_use":
                call_id = opt_str(block.get("id"))
                name = opt_str(block.get("name"))
                if call_id and name:
                    tool_names[call_id] = name
                last = builder.add(
                    "tool_call",
                    event_id=event_id,
                    parent_event_id=parent,
                    timestamp=ts,
                    actor="agent",
                    tool_name=name,
                    tool_arguments=block.get("input"),
                    attributes={**base, "call_id": call_id},
                )
            elif btype == "thinking":
                text = opt_str(block.get("thinking"))
                if text:
                    last = builder.add(
                        "model_call",
                        event_id=event_id,
                        parent_event_id=parent,
                        timestamp=ts,
                        actor="agent",
                        name="thinking",
                        output=text,
                        attributes=base,
                    )
            elif btype == "text":
                text = _block_text(block)
                if not text or not text.strip():
                    continue
                if rtype == "user":
                    last = builder.add(
                        "user_input",
                        event_id=event_id,
                        parent_event_id=parent,
                        timestamp=ts,
                        actor="user",
                        input=text,
                        attributes=base,
                    )
                else:
                    last = builder.add(
                        "model_call",
                        event_id=event_id,
                        parent_event_id=parent,
                        timestamp=ts,
                        actor="agent",
                        output=text,
                        attributes=base,
                    )
            else:
                skipped[f"content block {btype}"] = skipped.get(f"content block {btype}", 0) + 1
            if last:
                parent = last if rtype == "assistant" else parent
        if uuid and last:
            last_event_for_uuid[uuid] = last
    return Converted(
        events=builder.events,
        trace_id=session_id,
        framework="claude-code",
        metadata=metadata,
        notes=[*builder.notes(), *_skipped_note(skipped)],
    )


# ---------------------------------------------------------------- Codex rollout
CODEX_RECORD_TYPES = {"session_meta", "response_item", "event_msg", "turn_context", "compacted"}


def _codex_item(record: dict[str, Any]) -> dict[str, Any]:
    item = record.get("item")
    return item if isinstance(item, dict) else record


def sniff_codex(raw: RawTrace) -> Sniff:
    items = dict_records(raw)
    if not items:
        return no("needs a list of JSON objects (Codex rollout JSONL)")
    types = [_codex_item(i).get("type") for i in items]
    if not all(t in CODEX_RECORD_TYPES for t in types):
        return no(
            "record types are not Codex rollout types (session_meta, response_item, event_msg)"
        )
    if "response_item" not in types and "session_meta" not in types:
        return no("no session_meta or response_item records")
    return yes(95, f"Codex rollout records ({types.count('response_item')} response items)")


def _codex_text(content: Any) -> str | None:
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return None
    parts = [
        c["text"]
        for c in content
        if isinstance(c, dict)
        and c.get("type") in {"input_text", "output_text", "text"}
        and isinstance(c.get("text"), str)
    ]
    return "\n".join(parts) if parts else None


def _codex_injected(content: Any) -> bool:
    """Codex injects AGENTS.md, plugin, and environment context as user messages."""
    if not isinstance(content, list):
        return False
    parts = [
        c.get("text", "").strip()
        for c in content
        if isinstance(c, dict) and isinstance(c.get("text"), str)
    ]

    def injected(t: str) -> bool:
        return (t.startswith("# AGENTS.md instructions") and "<INSTRUCTIONS>" in t) or any(
            t.startswith(f"<{tag}>") and t.endswith(f"</{tag}>")
            for tag in ("recommended_plugins", "environment_context")
        )

    return bool(parts) and all(injected(p) for p in parts)


def convert_codex(raw: RawTrace) -> Converted:
    items = dict_records(raw) or []
    builder = EventBuilder()
    skipped: dict[str, int] = {}
    metadata: dict[str, Any] = {}
    session_id = None

    def skip(name: str) -> None:
        skipped[name] = skipped.get(name, 0) + 1

    for line, record in enumerate(items, start=1):
        item = _codex_item(record)
        rtype = opt_str(item.get("type")) or "<missing>"
        payload = item.get("payload")
        if rtype == "session_meta" and isinstance(payload, dict):
            session_id = session_id or opt_str(payload.get("id"))
            for key in ("cwd", "cli_version", "source", "model_provider"):
                if payload.get(key) is not None:
                    metadata[f"codex_{key}"] = payload[key]
            continue
        if not isinstance(payload, dict) or rtype in {"turn_context", "compacted"}:
            skip(rtype)
            continue
        ptype = opt_str(payload.get("type")) or "<missing>"
        ts = parse_iso(record.get("timestamp"))
        base = {"source_format": "codex", "line": line, "codex_type": f"{rtype}.{ptype}"}
        if rtype == "response_item" and ptype == "message":
            role = opt_str(payload.get("role")) or ""
            text = _codex_text(payload.get("content"))
            if role not in {"user", "assistant"} or not text:
                skip(f"message.{role or 'missing'}")
            elif role == "user" and _codex_injected(payload.get("content")):
                skip("injected context message")
            elif role == "user":
                builder.add(
                    "user_input",
                    event_id=opt_str(payload.get("id")),
                    timestamp=ts,
                    actor="user",
                    input=text,
                    attributes=base,
                )
            else:
                builder.add(
                    "model_call",
                    event_id=opt_str(payload.get("id")),
                    timestamp=ts,
                    actor="agent",
                    output=text,
                    attributes=base,
                )
        elif rtype == "response_item" and ptype in {
            "function_call",
            "custom_tool_call",
            "local_shell_call",
        }:
            builder.add(
                "tool_call",
                event_id=opt_str(payload.get("id")),
                timestamp=ts,
                actor="agent",
                tool_name=opt_str(payload.get("name")) or ptype,
                tool_arguments=json_arguments(payload.get("arguments", payload.get("input"))),
                attributes={
                    **base,
                    "call_id": opt_str(payload.get("call_id") or payload.get("id")),
                },
            )
        elif rtype == "response_item" and ptype in {
            "function_call_output",
            "custom_tool_call_output",
        }:
            builder.add(
                "tool_result",
                timestamp=ts,
                actor="tool",
                output=payload.get("output"),
                attributes={**base, "call_id": opt_str(payload.get("call_id"))},
            )
        elif rtype == "event_msg" and ptype == "error":
            builder.add(
                "error",
                timestamp=ts,
                actor="system",
                output=opt_str(payload.get("message")) or str(payload),
                status="failure",
                attributes=base,
            )
        elif rtype == "event_msg" and ptype == "exec_command_end":
            exit_code = payload.get("exit_code")
            failed = exit_code not in (None, 0)
            builder.add(
                "tool_result",
                timestamp=ts,
                actor="tool",
                tool_name="exec_command",
                output=payload.get("formatted_output")
                if failed
                else payload.get("aggregated_output"),
                status="failure" if failed else ("success" if exit_code == 0 else None),
                attributes={
                    **base,
                    "call_id": opt_str(payload.get("call_id")),
                    "exit_code": exit_code,
                },
            )
        else:
            skip(f"{rtype}.{ptype}")
    return Converted(
        events=builder.events,
        trace_id=session_id,
        framework="codex",
        metadata=metadata,
        notes=[*builder.notes(), *_skipped_note(skipped)],
    )


# ---------------------------------------------------------------- OpenClaw
def _openclaw_trajectory(items: list[dict[str, Any]]) -> bool:
    return bool(items) and all(i.get("traceSchema") == "openclaw-trajectory" for i in items)


def sniff_openclaw(raw: RawTrace) -> Sniff:
    items = dict_records(raw)
    if not items:
        return no("needs a list of JSON objects (OpenClaw JSONL)")
    if _openclaw_trajectory(items):
        return yes(95, "every row has traceSchema=openclaw-trajectory")
    header = any(i.get("type") == "session" and isinstance(i.get("id"), str) for i in items)
    msgs = sum(
        1
        for i in items
        if i.get("type") == "message"
        and isinstance(i.get("message"), dict)
        and isinstance(i["message"].get("role"), str)
    )
    if header or msgs:
        return yes(
            90, f"OpenClaw session log ({'session header, ' if header else ''}{msgs} message rows)"
        )
    return no("no OpenClaw session header, message rows, or trajectory schema")


def _tool_call_id(block: dict[str, Any], message: dict[str, Any]) -> str | None:
    for source in (block, message):
        for key in ("tool_use_id", "toolUseId", "tool_call_id", "toolCallId"):
            if source.get(key):
                return opt_str(source[key])
    return opt_str(block.get("id"))


def convert_openclaw(raw: RawTrace) -> Converted:
    items = dict_records(raw) or []
    if _openclaw_trajectory(items):
        return _convert_openclaw_trajectory(items)
    builder = EventBuilder()
    skipped: dict[str, int] = {}
    tool_names: dict[str, str] = {}
    metadata: dict[str, Any] = {}
    trace_id = None
    for line, record in enumerate(items, start=1):
        rtype = record.get("type")
        if rtype == "session":
            trace_id = trace_id or opt_str(record.get("id"))
            metadata["started_at"] = epoch_auto_ms(record.get("timestamp"))
            continue
        if rtype == "session-meta":
            metadata["openclaw_agent_id"] = record.get("agentId")
            continue
        message = record.get("message")
        if rtype != "message" or not isinstance(message, dict):
            skipped[str(rtype)] = skipped.get(str(rtype), 0) + 1
            continue
        role = (opt_str(message.get("role")) or "agent").lower()
        ts = epoch_auto_ms(record.get("timestamp") or message.get("timestamp"))
        is_error = bool(message.get("isError") or message.get("is_error"))
        for block in _blocks(message.get("content")):
            btype = block.get("type")
            base = {"source_format": "openclaw", "line": line, "block_type": btype}
            if btype in {"tool_use", "toolUse", "toolCall"}:
                call_id = _tool_call_id(block, message)
                name = opt_str(block.get("name") or block.get("toolName"))
                if call_id and name:
                    tool_names[call_id] = name
                builder.add(
                    "tool_call",
                    timestamp=ts,
                    actor="agent",
                    tool_name=name,
                    tool_arguments=block.get("input", block.get("arguments")),
                    attributes={**base, "call_id": call_id},
                )
            elif btype in {"tool_result", "toolResult"} or (
                btype == "text" and role in {"toolresult", "tool_result"}
            ):
                call_id = _tool_call_id(block, message)
                failed = is_error or bool(block.get("is_error") or block.get("isError"))
                builder.add(
                    "tool_result",
                    timestamp=ts,
                    actor="tool",
                    tool_name=tool_names.get(call_id or "")
                    or opt_str(message.get("toolName") or block.get("toolName")),
                    output=_block_text(block),
                    status="failure" if failed else None,
                    attributes={**base, "call_id": call_id},
                )
            elif btype == "reasoning":
                builder.add(
                    "model_call",
                    timestamp=ts,
                    actor="agent",
                    name="reasoning",
                    output=_block_text(block),
                    attributes=base,
                )
            elif btype == "text":
                text = _block_text(block)
                if not text or not text.strip():
                    continue
                if role == "user":
                    builder.add(
                        "user_input", timestamp=ts, actor="user", input=text, attributes=base
                    )
                else:
                    builder.add(
                        "model_call", timestamp=ts, actor="agent", output=text, attributes=base
                    )
            else:
                skipped[f"content block {btype}"] = skipped.get(f"content block {btype}", 0) + 1
    return Converted(
        events=builder.events,
        trace_id=trace_id,
        framework="openclaw",
        metadata={k: v for k, v in metadata.items() if v is not None},
        notes=[*builder.notes(), *_skipped_note(skipped)],
    )


def _convert_openclaw_trajectory(items: list[dict[str, Any]]) -> Converted:
    builder = EventBuilder()
    skipped: dict[str, int] = {}
    metadata: dict[str, Any] = {}
    first = items[0]
    for line, record in enumerate(items, start=1):
        rtype = opt_str(record.get("type")) or "<missing>"
        data = as_dict(record.get("data"))
        ts = epoch_auto_ms(record.get("ts"))
        base = {"source_format": "openclaw-trajectory", "line": line}
        if rtype == "prompt.submitted":
            builder.add(
                "user_input",
                timestamp=ts,
                actor="user",
                input=opt_str(data.get("prompt")),
                attributes=base,
            )
        elif rtype == "tool.call":
            builder.add(
                "tool_call",
                timestamp=ts,
                actor="agent",
                tool_name=opt_str(data.get("name")),
                tool_arguments=data.get("arguments"),
                attributes={**base, "call_id": opt_str(data.get("toolCallId"))},
            )
        elif rtype == "tool.result":
            success = data.get("success")
            items_text = data.get("contentItems")
            text = content_text(items_text) if isinstance(items_text, list) else opt_str(items_text)
            builder.add(
                "tool_result",
                timestamp=ts,
                actor="tool",
                tool_name=opt_str(data.get("name")),
                output=text,
                status="failure" if success is False else ("success" if success is True else None),
                attributes={**base, "call_id": opt_str(data.get("toolCallId"))},
            )
        elif rtype == "model.completed":
            texts = data.get("assistantTexts")
            text = (
                "\n".join(t for t in texts if isinstance(t, str))
                if isinstance(texts, list)
                else None
            )
            builder.add("model_call", timestamp=ts, actor="agent", output=text, attributes=base)
        elif rtype == "session.ended":
            status = data.get("status")
            builder.add(
                "final",
                timestamp=ts,
                actor="system",
                output=data.get("promptError") or status,
                status="failure" if data.get("timedOut") or data.get("promptError") else None,
                attributes={**base, "end_status": status, "timed_out": data.get("timedOut")},
            )
        elif rtype == "session.started":
            metadata["started_at"] = ts
        else:
            skipped[rtype] = skipped.get(rtype, 0) + 1
    return Converted(
        events=builder.events,
        trace_id=opt_str(first.get("traceId") or first.get("sessionId")),
        framework="openclaw",
        metadata={k: v for k, v in metadata.items() if v is not None},
        notes=[*builder.notes(), *_skipped_note(skipped)],
    )


CLAUDE_CODE = Adapter(
    name="claude-code",
    title="Claude Code session",
    framework="claude-code",
    description="Claude Code project session JSONL (~/.claude/projects/...): user/assistant records with tool_use and tool_result blocks.",
    origin="agentdebugx",
    provenance="AgentDebugX 'claude_code' importer and its tests (synthetic samples)",
    sniff=sniff_claude_code,
    convert=convert_claude_code,
)
CODEX = Adapter(
    name="codex-rollout",
    title="Codex CLI rollout",
    framework="codex",
    description="OpenAI Codex CLI rollout JSONL: session_meta, response_item (messages, function calls), event_msg records.",
    origin="agentdebugx",
    provenance="AgentDebugX 'codex' importer and tests/fixtures/codex/rollout.jsonl (hand-written)",
    sniff=sniff_codex,
    convert=convert_codex,
)
OPENCLAW = Adapter(
    name="openclaw",
    title="OpenClaw session or trajectory",
    framework="openclaw",
    description="OpenClaw session transcripts (session + message rows) or runtime trajectory logs (traceSchema=openclaw-trajectory).",
    origin="agentdebugx",
    provenance="AgentDebugX 'openclaw' importer (synthetic samples)",
    sniff=sniff_openclaw,
    convert=convert_openclaw,
)
