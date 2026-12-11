"""Adapter registry and automatic format detection.

How detection works (documented in docs/adapters.md):
1. Every adapter "sniffs" the parsed file and returns a score (0 = no match).
2. The highest score wins. Specific signatures (Claude Code, OTLP, Hermes ...)
   score higher than loose fallbacks (event-list, message lists).
3. A tie at the top is never guessed: AL-E007 lists the tied formats and asks
   for --input-format.
4. The full candidate list (scores and reasons) is returned so reports and the
   UI can show *why* a format was chosen.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from agentlens.adapters.agentdebugx import AGENTDEBUGX_TRAJECTORY, EVENT_LIST
from agentlens.adapters.base import Adapter, Sniff
from agentlens.adapters.chat import CHAT_MESSAGES, CONVERSATIONS, HERMES, TRAJDEBUG
from agentlens.adapters.frameworks import (
    CREWAI_EVENTS,
    GAIA_ODR,
    LANGCHAIN_CALLBACKS,
    OPENAI_AGENTS_SPANS,
    WEBSHOP_PAGES,
)
from agentlens.adapters.generic import GENERIC_JSON, GENERIC_JSONL
from agentlens.adapters.hosts import CLAUDE_CODE, CODEX, OPENCLAW
from agentlens.adapters.otel import OTLP_JSON
from agentlens.errors import AgentLensError
from agentlens.ingestion.loader import RawTrace
from agentlens.ingestion.normalize import NormalizedTrace

ADAPTERS: list[Adapter] = [
    GENERIC_JSON,
    GENERIC_JSONL,
    OTLP_JSON,
    AGENTDEBUGX_TRAJECTORY,
    CHAT_MESSAGES,
    HERMES,
    TRAJDEBUG,
    CONVERSATIONS,
    OPENAI_AGENTS_SPANS,
    LANGCHAIN_CALLBACKS,
    CREWAI_EVENTS,
    CLAUDE_CODE,
    CODEX,
    OPENCLAW,
    GAIA_ODR,
    WEBSHOP_PAGES,
    EVENT_LIST,
]
ADAPTERS_BY_NAME = {a.name: a for a in ADAPTERS}
FORMAT_NAMES = [a.name for a in ADAPTERS]

# Errors a sniffer/converter may hit on oddly shaped (but valid JSON) input.
_SHAPE_ERRORS = (TypeError, AttributeError, KeyError, ValueError, IndexError)


@dataclass(frozen=True)
class Candidate:
    adapter: str
    title: str
    score: int
    reason: str

    @property
    def matched(self) -> bool:
        return self.score > 0


@dataclass(frozen=True)
class Detection:
    adapter: Adapter
    candidates: list[Candidate]
    forced: bool

    def normalize(self, raw: RawTrace) -> NormalizedTrace:
        try:
            return self.adapter.normalize(raw)
        except AgentLensError:
            raise
        except _SHAPE_ERRORS as exc:
            raise AgentLensError(
                "AL-E008",
                f"The {self.adapter.title} adapter could not read this file: {type(exc).__name__}: {exc}",
                str(raw.path),
                "Check the file is a complete export, or choose another format with --input-format.",
            ) from exc

    def to_dict(self) -> dict[str, Any]:
        return {
            "adapter": self.adapter.describe(),
            "forced": self.forced,
            "candidates": [
                {
                    "adapter": c.adapter,
                    "title": c.title,
                    "score": c.score,
                    "matched": c.matched,
                    "reason": c.reason,
                }
                for c in self.candidates
            ],
        }


def _safe_sniff(adapter: Adapter, raw: RawTrace) -> Sniff:
    try:
        return adapter.sniff(raw)
    except _SHAPE_ERRORS as exc:
        return Sniff(0, f"could not inspect the file ({type(exc).__name__})")


def detect_format(raw: RawTrace, forced: str | None = None) -> Detection:
    """Score every adapter and choose one, or raise AL-E007 / AL-E031 with the reasons."""
    results = [(adapter, _safe_sniff(adapter, raw)) for adapter in ADAPTERS]
    ranked = sorted(
        results, key=lambda pair: -pair[1].score
    )  # stable: registry order breaks display ties
    candidates = [Candidate(a.name, a.title, s.score, s.reason) for a, s in ranked]

    if forced is not None:
        adapter = ADAPTERS_BY_NAME.get(forced)
        if adapter is None:
            raise AgentLensError(
                "AL-E031",
                f"Unknown input format {forced!r}",
                "--input-format",
                f"Use one of: {', '.join(FORMAT_NAMES)}.",
            )
        sniff = dict((a.name, s) for a, s in results)[forced]
        if not sniff.matched:
            raise AgentLensError(
                "AL-E007", f"The file does not look like {forced}: {sniff.reason}", str(raw.path)
            )
        return Detection(adapter, candidates, forced=True)

    best_adapter, best = ranked[0]
    if not best.matched:
        tried = "; ".join(f"{c.adapter}: {c.reason}" for c in candidates)
        raise AgentLensError(
            "AL-E007", f"No supported format matched. Tried -> {tried}", str(raw.path)
        )
    tied = [a.name for a, s in ranked if s.score == best.score]
    if len(tied) > 1:
        raise AgentLensError(
            "AL-E007",
            f"More than one format matched equally (score {best.score}): {', '.join(tied)}",
            str(raw.path),
            "Choose one explicitly with --input-format.",
        )
    return Detection(best_adapter, candidates, forced=False)


__all__ = ["ADAPTERS", "FORMAT_NAMES", "Adapter", "Candidate", "Detection", "detect_format"]
