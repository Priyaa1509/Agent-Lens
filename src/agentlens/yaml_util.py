"""Safe YAML loading with line numbers for validation errors.

`yaml.safe_load` only builds plain data (dicts, lists, strings, numbers), never
Python objects, so a YAML file cannot run code. We also compose the node tree
to map a field path such as ``("rules", 2, "severity")`` back to its line.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from agentlens.errors import AgentLensError

MAX_YAML_BYTES = 1_000_000


def load_yaml(path: Path, parse_code: str) -> tuple[Any, yaml.Node | None]:
    """Return (data, node_tree) for a YAML file. Raises AL-E002 or `parse_code` on failure."""
    try:
        size = path.stat().st_size
        if size > MAX_YAML_BYTES:
            raise AgentLensError(
                parse_code, f"File is {size:,} bytes; limit is {MAX_YAML_BYTES:,}", str(path)
            )
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError as exc:
        raise AgentLensError("AL-E002", f"{path.name} does not exist", str(path)) from exc
    except OSError as exc:
        raise AgentLensError(
            "AL-E002", f"Cannot read {path.name}: {exc.strerror}", str(path)
        ) from exc
    except UnicodeDecodeError as exc:
        raise AgentLensError("AL-E009", "File is not valid UTF-8", str(path)) from exc
    return parse_yaml_text(text, str(path), parse_code)


def parse_yaml_text(text: str, where: str, parse_code: str) -> tuple[Any, yaml.Node | None]:
    """Safely parse YAML text already in memory (for example an uploaded policy)."""
    if len(text.encode("utf-8")) > MAX_YAML_BYTES:
        raise AgentLensError(parse_code, f"YAML is larger than {MAX_YAML_BYTES:,} bytes", where)
    try:
        data = yaml.safe_load(text)
        node = yaml.compose(text, Loader=yaml.SafeLoader)
    except yaml.MarkedYAMLError as exc:
        mark = exc.problem_mark
        located = f"{where} line {mark.line + 1}, column {mark.column + 1}" if mark else where
        raise AgentLensError(parse_code, str(exc.problem or exc), located) from exc
    except yaml.YAMLError as exc:
        raise AgentLensError(parse_code, str(exc), where) from exc
    return data, node


def line_for_path(node: yaml.Node | None, path: tuple[int | str, ...]) -> int | None:
    """Best-effort 1-based line number for a field path, or None."""
    current = node
    line = current.start_mark.line + 1 if current is not None else None
    for part in path:
        if isinstance(current, yaml.MappingNode):
            for key_node, value_node in current.value:
                if key_node.value == part:
                    current = value_node
                    line = key_node.start_mark.line + 1
                    break
            else:
                return line
        elif isinstance(current, yaml.SequenceNode) and isinstance(part, int):
            if part >= len(current.value):
                return line
            current = current.value[part]
            line = current.start_mark.line + 1
        else:
            return line
    return line


def raise_validation_error(
    exc: ValidationError, path: Path, node: yaml.Node | None, code: str
) -> None:
    """Turn the first Pydantic error into a located AgentLensError."""
    problems = []
    first_line: int | None = None
    for error in exc.errors():
        loc = tuple(error["loc"])
        line = line_for_path(node, loc)
        first_line = first_line or line
        field = ".".join(str(p) for p in loc) or "(top level)"
        message = "unknown field" if error["type"] == "extra_forbidden" else error["msg"]
        problems.append(f"{field}: {message}" + (f" (line {line})" if line else ""))
    where = f"{path} line {first_line}" if first_line else str(path)
    raise AgentLensError(code, "; ".join(problems), where) from exc
