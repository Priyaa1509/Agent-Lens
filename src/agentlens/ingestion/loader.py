"""Read a trace file from disk into plain Python data, safely.

This is the trust boundary for trace files. Everything here is about refusing
bad input early (PRD TR-001..TR-009): size limits are checked *before* reading,
encoding and JSON errors carry line/column positions, and nesting depth and
field length are bounded. Nothing in the file is ever executed.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from agentlens.errors import AgentLensError

JSONL_SUFFIXES = {".jsonl", ".ndjson"}


@dataclass(frozen=True)
class Limits:
    """Resource limits. Defaults are generous for ordinary traces; all are configurable."""

    max_file_bytes: int = 50 * 1024 * 1024
    max_events: int = 100_000
    max_field_chars: int = 1_000_000
    max_depth: int = 64


@dataclass(frozen=True)
class RawTrace:
    """Parsed-but-not-normalized input. For JSONL, `line_numbers[i]` is the line of record i."""

    path: Path
    kind: Literal["json", "jsonl"]
    data: Any
    line_numbers: list[int] | None = None


def _reject_constant(name: str) -> Any:
    # json accepts NaN/Infinity by default; they are not valid JSON and break comparisons.
    raise ValueError(f"non-standard JSON constant {name}")


def _read_bytes(path: Path, limits: Limits) -> bytes:
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise AgentLensError(
            "AL-E002", f"Cannot open {path.name}: {exc.strerror}", str(path)
        ) from exc
    if not path.is_file():
        raise AgentLensError("AL-E002", f"{path.name} is not a file", str(path))
    if size > limits.max_file_bytes:
        raise AgentLensError(
            "AL-E003",
            f"File is {size:,} bytes; the limit is {limits.max_file_bytes:,} bytes",
            str(path),
        )
    try:
        return path.read_bytes()
    except OSError as exc:
        raise AgentLensError(
            "AL-E002", f"Cannot read {path.name}: {exc.strerror}", str(path)
        ) from exc


def _decode(raw: bytes, where: str) -> str:
    try:
        return raw.decode("utf-8-sig")  # tolerate a UTF-8 byte-order mark
    except UnicodeDecodeError as exc:
        raise AgentLensError(
            "AL-E009", f"Byte {exc.start} is not valid UTF-8", f"{where} (byte offset {exc.start})"
        ) from exc


def _parse_json(text: str, where: str) -> Any:
    try:
        return json.loads(text, parse_constant=_reject_constant)
    except json.JSONDecodeError as exc:
        raise AgentLensError(
            "AL-E001", exc.msg, f"{where} line {exc.lineno}, column {exc.colno}"
        ) from exc
    except ValueError as exc:
        raise AgentLensError("AL-E001", str(exc), where) from exc
    except RecursionError as exc:
        raise AgentLensError("AL-E006", "JSON nesting exceeds the parser's limit", where) from exc


def check_structure(value: Any, limits: Limits, where: str) -> None:
    """Walk the data iteratively and enforce depth and string-length limits."""
    stack: list[tuple[Any, int, str]] = [(value, 1, "$")]
    while stack:
        item, depth, path = stack.pop()
        if depth > limits.max_depth:
            raise AgentLensError(
                "AL-E006", f"Nesting depth exceeds {limits.max_depth}", f"{where} at {path}"
            )
        if isinstance(item, str):
            if len(item) > limits.max_field_chars:
                raise AgentLensError(
                    "AL-E005",
                    f"A text field has {len(item):,} characters; "
                    f"the limit is {limits.max_field_chars:,}",
                    f"{where} at {path}",
                )
        elif isinstance(item, dict):
            for key, child in item.items():
                if isinstance(key, str) and len(key) > limits.max_field_chars:
                    raise AgentLensError(
                        "AL-E005", "A field name is too long", f"{where} at {path}"
                    )
                stack.append((child, depth + 1, f"{path}.{key}"))
        elif isinstance(item, list):
            for index, child in enumerate(item):
                stack.append((child, depth + 1, f"{path}[{index}]"))


def _load_jsonl(path: Path, text: str, limits: Limits) -> RawTrace:
    records: list[Any] = []
    line_numbers: list[int] = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        if len(records) >= limits.max_events:
            raise AgentLensError(
                "AL-E004", f"More than {limits.max_events:,} events", f"{path} line {line_no}"
            )
        try:
            record = _parse_json(line, str(path))
        except AgentLensError as err:
            if err.code != "AL-E001":
                raise
            raise AgentLensError(
                "AL-E001",
                f"{err.what} (JSONL expects one JSON object per line)",
                f"{path} line {line_no}",
            ) from err
        check_structure(record, limits, f"{path} line {line_no}")
        records.append(record)
        line_numbers.append(line_no)
    return RawTrace(path=path, kind="jsonl", data=records, line_numbers=line_numbers)


def load_raw(path: Path, limits: Limits | None = None) -> RawTrace:
    """Load a JSON or JSONL file from disk (size is checked before reading)."""
    limits = limits or Limits()
    return load_raw_bytes(_read_bytes(path, limits), path, limits)


def load_raw_bytes(raw: bytes, name: str | Path, limits: Limits | None = None) -> RawTrace:
    """Load JSON or JSONL from bytes already in memory (for example an uploaded file).

    `name` is only used for messages, the default trace ID, and the JSONL hint:
    `.jsonl`/`.ndjson` force JSONL; otherwise JSON is tried first.
    """
    limits = limits or Limits()
    path = Path(name)
    if len(raw) > limits.max_file_bytes:
        raise AgentLensError(
            "AL-E003",
            f"File is {len(raw):,} bytes; the limit is {limits.max_file_bytes:,} bytes",
            str(path),
        )
    text = _decode(raw, str(path))
    if not text.strip():
        raise AgentLensError("AL-E001", "The file is empty", str(path))
    if path.suffix.lower() in JSONL_SUFFIXES:
        return _load_jsonl(path, text, limits)
    try:
        data = json.loads(text, parse_constant=_reject_constant)
    except json.JSONDecodeError as exc:
        # "Extra data" after a complete first value is the signature of JSONL.
        if exc.msg == "Extra data":
            return _load_jsonl(path, text, limits)
        raise AgentLensError(
            "AL-E001", exc.msg, f"{path} line {exc.lineno}, column {exc.colno}"
        ) from exc
    except ValueError as exc:
        raise AgentLensError("AL-E001", str(exc), str(path)) from exc
    except RecursionError as exc:
        raise AgentLensError(
            "AL-E006", "JSON nesting exceeds the parser's limit", str(path)
        ) from exc
    check_structure(data, limits, str(path))
    events = data.get("events") if isinstance(data, dict) else data
    if isinstance(events, list) and len(events) > limits.max_events:
        raise AgentLensError(
            "AL-E004", f"{len(events):,} events; limit is {limits.max_events:,}", str(path)
        )
    return RawTrace(path=path, kind="json", data=data)
