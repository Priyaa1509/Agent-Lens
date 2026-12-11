"""Safe output writing (engineering-practices skill, section 5).

- Never overwrite without `force` (AL-E040, exit code 4).
- Never write onto the input file (AL-E042).
- Write atomically: a temporary file in the same folder, then `os.replace`,
  so a crash can never leave a half-written report behind.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from agentlens.errors import AgentLensError


def write_text_safely(
    path: Path,
    text: str,
    *,
    force: bool = False,
    protected: tuple[Path, ...] = (),
) -> list[Path]:
    """Write `text` to `path`. Returns the folders that had to be created."""
    target = path.resolve()
    for other in protected:
        if target == other.resolve():
            raise AgentLensError("AL-E042", f"{path} is the input file", str(path))
    if target.exists() and not force:
        raise AgentLensError("AL-E040", f"{path} already exists", str(path))
    if target.exists() and target.is_dir():
        raise AgentLensError("AL-E041", f"{path} is a folder, not a file", str(path))

    created: list[Path] = []
    missing = [p for p in [target.parent, *target.parent.parents] if not p.exists()]
    try:
        for folder in reversed(missing):
            folder.mkdir()
            created.append(folder)
        fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=target.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
            os.replace(tmp_name, target)
        except BaseException:
            Path(tmp_name).unlink(missing_ok=True)
            raise
    except OSError as exc:
        raise AgentLensError(
            "AL-E041", f"Could not write {path.name}: {exc.strerror or exc}", str(path)
        ) from exc
    return created
