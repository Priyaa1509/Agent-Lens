"""Chat-transcript formats: OpenAI-style messages, ShareGPT conversations, Hermes, TrajDebug.

Detection rules and field mappings are ported from AgentDebugX
``ingest/adapters/importers.py`` and ``ingest/adapters/trajdebug.py`` (MIT License,
Copyright (c) 2024 Haofei Yu). AgentLens additions: OpenAI ``tool_calls`` /
``tool_call_id`` become linked tool_call / tool_result events, and nothing is
marked as failed from prose alone (see the Hermes note).
"""

from __future__ import annotations

from typing import Any

from agentlens.adapters._util import (
    EventBuilder,
    as_dict,
    as_list,
    content_text,
    epoch_seconds,
    json_arguments,
    opt_str,
    parse_iso,
    top,
)
from agentlens.adapters.base import Adapter, Converted, Sniff, no, yes
from agentlens.ingestion.loader import RawTrace

USER_ROLES = {"user", "human"}
TOOL_ROLES = {"tool", "function"}


def _tool_calls(raw: Any) -> list[dict[str, Any]]:
    """OpenAI `tool_calls`: a list, or JSON text (as Hermes stores it in SQLite)."""
    parsed = json_arguments(raw) if isinstance(raw, str) else raw
    return [c for c in parsed if isinstance(c, dict)] if isinstance(parsed, list) else []


def _convert_messages(
    messages: list[Any],
    *,
    source_format: str,
    timestamp_of: Any = None,
    error_heuristic: bool = False,
) -> tuple[EventBuilder, list[str], dict[str, Any]]:
    """Shared OpenAI-chat mapping. Returns (events, notes, metadata)."""
    builder = EventBuilder()
    notes: list[str] = []
    metadata: dict[str, Any] = {}
    tool_names: dict[str, str] = {}
    flagged = 0
    for index, message in enumerate(messages):
        if not isinstance(message, dict):
            notes.append(f"message {index} is not an object and was skipped")
            continue
        role = (
            opt_str(message.get("role")) or opt_str(message.get("speaker")) or "assistant"
        ).lower()
        text = content_text(message.get("content"))
        ts = (
            timestamp_of(message.get("timestamp"))
            if timestamp_of
            else parse_iso(message.get("timestamp"))
        )
        base = {"source_format": source_format, "message_index": index, "role": role}
        if role == "system":
            metadata.setdefault("system_prompts", []).append(text or "")
            continue
        if role in USER_ROLES:
            builder.add("user_input", actor="user", input=text, timestamp=ts, attributes=base)
            continue
        if role in TOOL_ROLES:
            call_id = opt_str(message.get("tool_call_id"))
            name = opt_str(message.get("name") or message.get("tool_name")) or tool_names.get(
                call_id or ""
            )
            explicit_error = message.get("is_error") is True or bool(message.get("error"))
            looks_failed = error_heuristic and _looks_like_error(text)
            flagged += int(looks_failed and not explicit_error)
            builder.add(
                "tool_result",
                actor="tool",
                tool_name=name,
                output=text,
                status="failure" if explicit_error else None,
                timestamp=ts,
                attributes={**base, "call_id": call_id, "error_heuristic": looks_failed or None},
            )
            continue
        # assistant (or any other speaker): reasoning, text, then tool calls
        reasoning = opt_str(message.get("reasoning") or message.get("reasoning_content"))
        if reasoning:
            builder.add(
                "model_call",
                actor="agent",
                name="reasoning",
                output=reasoning,
                timestamp=ts,
                attributes=base,
            )
        if text:
            builder.add(
                "model_call",
                actor="agent",
                name=role if role != "assistant" else None,
                output=text,
                timestamp=ts,
                attributes={**base, "finish_reason": message.get("finish_reason")},
            )
        calls = _tool_calls(message.get("tool_calls"))
        legacy = message.get("function_call")
        if isinstance(legacy, dict):
            calls.append({"id": None, "function": legacy})
        for call in calls:
            function = as_dict(call.get("function"))
            name = opt_str(function.get("name")) or opt_str(call.get("name"))
            call_id = opt_str(call.get("id"))
            if call_id and name:
                tool_names[call_id] = name
            builder.add(
                "tool_call",
                actor="agent",
                tool_name=name,
                tool_arguments=json_arguments(function.get("arguments", call.get("arguments"))),
                timestamp=ts,
                attributes={**base, "call_id": call_id},
            )
    if flagged:
        notes.append(
            f"{flagged} tool result(s) start like an error message (for example 'Error:'). "
            "They are marked with attributes.error_heuristic but NOT as failed, because the format has no error flag"
        )
    return builder, notes, metadata


# ---------------------------------------------------------------- OpenAI-style messages
def _message_items(raw: RawTrace) -> list[Any] | None:
    data = top(raw)
    if data is not None and isinstance(data.get("messages"), list):
        return as_list(data["messages"])
    if isinstance(raw.data, list) and raw.data and all(isinstance(m, dict) for m in raw.data):
        return raw.data
    return None


def sniff_messages(raw: RawTrace) -> Sniff:
    data = top(raw)
    if data is not None and isinstance(data.get("messages"), list):
        return yes(70, "top-level 'messages' list")
    if isinstance(raw.data, list) and raw.data and all(isinstance(m, dict) for m in raw.data):
        if all("role" in m for m in raw.data):
            return yes(60, "every item has a 'role' (a bare message list)")
        return no("list items do not all have a 'role'")
    return no("needs a 'messages' list or a list of {role, content} objects")


def convert_messages(raw: RawTrace) -> Converted:
    data = top(raw) or {}
    builder, notes, metadata = _convert_messages(
        _message_items(raw) or [], source_format="chat-messages"
    )
    return Converted(
        events=builder.events,
        trace_id=opt_str(data.get("trace_id") or data.get("id") or data.get("task_id")),
        framework=opt_str(data.get("framework")) or "chat",
        metadata=metadata,
        notes=[*builder.notes(), *notes],
    )


# ---------------------------------------------------------------- Hermes
HERMES_SESSION_KEYS = {
    "source", "user_id", "session_key", "chat_id", "chat_type", "thread_id", "model",
    "model_config", "system_prompt", "parent_session_id", "started_at", "ended_at",
    "end_reason", "message_count", "tool_call_count", "input_tokens", "output_tokens",
    "cwd", "git_branch", "title", "api_call_count",
}  # fmt: skip
ERROR_PREFIXES = ("error", "traceback (most recent call last)", "exception", "fatal:",
                  "command failed", "command exited with code", "bash: ", "sh: ", "zsh: ")  # fmt: skip
ERROR_FIRST_LINE = (
    "command not found",
    "no such file or directory",
    "permission denied",
    "non-zero exit",
)


def _looks_like_error(text: str | None) -> bool:
    if not text:
        return False
    stripped = text.lstrip()
    if stripped[:80].lower().startswith(ERROR_PREFIXES):
        return True
    first = stripped.splitlines()[0].lower() if stripped else ""
    return any(marker in first for marker in ERROR_FIRST_LINE)


def _hermes_payload(raw: RawTrace) -> dict[str, Any] | None:
    data = top(raw)
    return data if data is not None and isinstance(data.get("messages"), list) else None


def sniff_hermes(raw: RawTrace) -> Sniff:
    data = _hermes_payload(raw)
    if data is None:
        return no("needs an object with a 'messages' list")
    if isinstance(data.get("hermes_session"), dict):
        return yes(95, "has a 'hermes_session' object")
    prompt = opt_str(data.get("system_prompt")) or ""
    if "Hermes Agent" in prompt or "hermes-agent" in prompt:
        return yes(95, "system prompt names Hermes Agent")
    if data.get("source") is not None and "started_at" in data and "message_count" in data:
        return yes(95, "has Hermes session columns: source, started_at, message_count")
    evidence = sorted(k for k in HERMES_SESSION_KEYS if k in data)
    if len(evidence) >= 3 and any(
        k in data for k in ("source", "started_at", "model_config", "tool_call_count")
    ):
        return yes(90, f"has Hermes session columns: {', '.join(evidence[:5])}")
    return no("messages present but no Hermes session columns")


def convert_hermes(raw: RawTrace) -> Converted:
    data = _hermes_payload(raw) or {}
    session = as_dict(data.get("hermes_session"), data)
    builder, notes, metadata = _convert_messages(
        data.get("messages", []),
        source_format="hermes",
        timestamp_of=_hermes_ts,
        error_heuristic=True,
    )
    for key, value in session.items():
        if key != "messages" and value is not None and not isinstance(value, (dict, list)):
            metadata[f"hermes_{key}"] = value
    started, ended = _hermes_ts(session.get("started_at")), _hermes_ts(session.get("ended_at"))
    if started:
        metadata["started_at"] = started
    if ended:
        metadata["ended_at"] = ended
    return Converted(
        events=builder.events,
        trace_id=opt_str(session.get("id")),
        framework="hermes",
        metadata=metadata,
        notes=[*builder.notes(), *notes],
    )


def _hermes_ts(value: Any) -> str | None:
    # Hermes stores Unix epoch seconds (SQLite REAL); its REST API may send ISO text.
    return epoch_seconds(value) or parse_iso(value)


# ---------------------------------------------------------------- ShareGPT conversations
TOOLISH_ACTIONS = (
    "search",
    "click",
    "open",
    "look",
    "go to",
    "goto",
    "use",
    "take",
    "put",
    "cool",
    "heat",
    "clean",
)


def sniff_conversations(raw: RawTrace) -> Sniff:
    data = top(raw)
    if data is not None and isinstance(data.get("conversations"), list):
        return yes(80, "top-level 'conversations' list (ShareGPT-style rollout)")
    return no("needs a top-level 'conversations' list")


def convert_conversations(raw: RawTrace) -> Converted:
    data = top(raw) or {}
    builder = EventBuilder()
    metadata: dict[str, Any] = {
        k: data.get(k) for k in ("reward", "success", "done") if data.get(k) is not None
    }
    seen_user = False
    heuristic_actions = 0
    pending_call: tuple[str, str] | None = None  # (call_id, tool name) awaiting its observation
    for index, turn in enumerate(data.get("conversations", [])):
        if not isinstance(turn, dict):
            continue
        role = (
            opt_str(turn.get("role") or turn.get("from") or turn.get("speaker")) or "agent"
        ).lower()
        text = content_text(turn.get("content") or turn.get("value") or turn.get("text")) or ""
        base = {"source_format": "conversations", "turn_index": index, "role": role}
        if role == "system":
            metadata.setdefault("system_prompts", []).append(text)
            continue
        if role in USER_ROLES:
            if not seen_user:
                builder.add("user_input", actor="user", input=text, attributes=base)
                seen_user = True
            elif pending_call is not None:
                # In these rollouts the turn after an Action is that action's observation.
                call_id, verb = pending_call
                builder.add(
                    "tool_result",
                    actor="tool",
                    tool_name=verb,
                    output=text,
                    attributes={**base, "call_id": call_id},
                )
                pending_call = None
            else:
                # Other later "human" turns are environment observations.
                builder.add(
                    "retrieval", actor="tool", name="observation", output=text, attributes=base
                )
            continue
        if "Action:" in text:
            before, action = text.split("Action:", 1)
            thought = before.replace("Thought:", "", 1).strip()
            action = action.strip()
            if thought:
                builder.add(
                    "model_call", actor="agent", name="thought", output=thought, attributes=base
                )
            if action:
                if action.lower().startswith(TOOLISH_ACTIONS):
                    heuristic_actions += 1
                    verb = action.split("[", 1)[0].split(" ", 1)[0].strip().lower() or "action"
                    call_id = f"turn-{index}"
                    builder.add(
                        "tool_call",
                        actor="agent",
                        tool_name=verb,
                        tool_arguments={"action": action},
                        attributes={**base, "call_id": call_id},
                    )
                    pending_call = (call_id, verb)
                else:
                    builder.add(
                        "model_call", actor="agent", name="action", output=action, attributes=base
                    )
            continue
        builder.add("model_call", actor="agent", output=text, attributes=base)
    notes = builder.notes()
    if heuristic_actions:
        notes.append(
            f"{heuristic_actions} 'Action:' line(s) were treated as tool calls because they start with an "
            "environment verb (search, click, ...); the tool name is that verb, and the next observation "
            "turn is linked as its result"
        )
    return Converted(
        events=builder.events,
        trace_id=opt_str(data.get("item_id") or data.get("task_id") or data.get("id")),
        framework=opt_str(data.get("framework")) or "conversation-rollout",
        metadata=metadata,
        notes=notes,
    )


# ---------------------------------------------------------------- TrajDebug unified
TRAJDEBUG_ROLES = {"user", "assistant", "tool", "system"}


def sniff_trajdebug(raw: RawTrace) -> Sniff:
    data = top(raw)
    if data is None:
        return no("needs a single top-level object")
    messages, metadata = data.get("messages"), data.get("metadata")
    if not isinstance(messages, list) or not messages or not isinstance(metadata, dict):
        return no("needs non-empty 'messages' and a 'metadata' object")
    if "dataset" not in metadata or metadata.get("reward") not in (0, 1):
        return no("metadata lacks TrajDebug's 'dataset' and binary 'reward'")
    first = messages[0]
    if (
        isinstance(first, dict)
        and isinstance(first.get("step"), int)
        and first.get("role") in TRAJDEBUG_ROLES
    ):
        return yes(
            96,
            f"TrajDebug unified trajectory (dataset {metadata.get('dataset')!r}, step-indexed messages)",
        )
    return no("messages are not step-indexed")


def convert_trajdebug(raw: RawTrace) -> Converted:
    data = top(raw) or {}
    meta = data.get("metadata", {})
    annotation = as_dict(meta.get("annotation"))
    builder = EventBuilder()
    notes = [
        "the TrajDebug format flattens tool arguments, errors, and timing into text, so typed checks find less here"
    ]
    metadata: dict[str, Any] = {
        "trajdebug_dataset": meta.get("dataset"),
        "trajdebug_reward": meta.get("reward"),
        # Benchmark ground truth, namespaced so it is never mistaken for an AgentLens finding.
        "trajdebug_critical_error_step": annotation.get("critical_error_step"),
        "trajdebug_critical_error_type": annotation.get("critical_error_type"),
        "goal": meta.get("task_description"),
    }
    task_id = opt_str(meta.get("task_id"))
    for index, message in enumerate(data.get("messages", [])):
        if not isinstance(message, dict):
            continue
        role = opt_str(message.get("role")) or "assistant"
        step = message.get("step") if isinstance(message.get("step"), int) else index
        if step != index:
            notes.append(f"message {index} has step {step}; TrajDebug requires step == index")
        text = (
            message.get("content")
            if isinstance(message.get("content"), str)
            else content_text(message.get("content"))
        )
        speaker = opt_str(message.get("name"))
        base = {"source_format": "trajdebug", "step": step, "role": role, "speaker": speaker}
        event_id = f"step{step}"
        if role == "system":
            metadata.setdefault("system_prompts", []).append(text)
        elif role == "user":
            builder.add("user_input", event_id=event_id, actor="user", input=text, attributes=base)
        elif role == "tool":
            builder.add(
                "tool_result", event_id=event_id, actor="tool", output=text, attributes=base
            )
        else:
            builder.add(
                "model_call",
                event_id=event_id,
                actor="agent",
                name=speaker,
                output=text,
                attributes=base,
            )
    return Converted(
        events=builder.events,
        trace_id=task_id,
        framework=f"trajdebug/{meta.get('dataset')}" if meta.get("dataset") else "trajdebug",
        metadata={k: v for k, v in metadata.items() if v is not None},
        notes=notes,
    )


CHAT_MESSAGES = Adapter(
    name="chat-messages",
    title="OpenAI-style chat messages",
    framework="chat",
    description="{'messages': [...]} or a list of {role, content}; OpenAI tool_calls and tool messages become linked tool events.",
    origin="agentdebugx",
    provenance="AgentDebugX 'messages'/'message_list' importer, plus the public OpenAI chat tool_calls format",
    sniff=sniff_messages,
    convert=convert_messages,
)
HERMES = Adapter(
    name="hermes",
    title="Hermes agent session",
    framework="hermes",
    description="NousResearch hermes-agent SessionDB export: session columns next to OpenAI-shaped messages.",
    origin="agentdebugx",
    provenance="AgentDebugX 'hermes' importer and its tests (synthetic samples)",
    sniff=sniff_hermes,
    convert=convert_hermes,
)
CONVERSATIONS = Adapter(
    name="conversations",
    title="ShareGPT conversations rollout",
    framework="conversation-rollout",
    description="{'conversations': [{from, value}, ...]} rollouts (ALFWorld/WebShop style) with Thought/Action turns.",
    origin="agentdebugx",
    provenance="AgentDebugX 'conversations' importer",
    sniff=sniff_conversations,
    convert=convert_conversations,
)
TRAJDEBUG = Adapter(
    name="trajdebug",
    title="TrajDebug / TRAJERRBENCH unified trajectory",
    framework="trajdebug",
    description="Step-indexed messages plus metadata with dataset, reward, and error annotations.",
    origin="agentdebugx",
    provenance="AgentDebugX 'trajdebug_unified' importer (format by THU-KEG/TrajDebug)",
    sniff=sniff_trajdebug,
    convert=convert_trajdebug,
)
