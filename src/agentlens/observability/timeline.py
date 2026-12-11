"""Timeline ordering, trace-integrity checks, and the run summary (PRD 8.2).

Ordering rule (documented in docs/trace-schema.md):
- If *every* event has a readable timestamp and they are all comparable
  (all timezone-aware, or all naive), sort by (timestamp, file position).
- Otherwise keep file order and say so (AL-W016). Mixing timestamped and
  untimestamped events would mean guessing where the untimed ones belong.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from agentlens.ingestion.normalize import parse_timestamp
from agentlens.schema.trace import Event, QualityIssue, Trace


@dataclass(frozen=True)
class Timeline:
    events: list[Event]
    ordering_basis: str
    issues: list[QualityIssue]

    def position(self) -> dict[str, int]:
        """Map event_id -> position in the ordered timeline."""
        return {event.event_id: i for i, event in enumerate(self.events)}


def build_timeline(trace: Trace) -> Timeline:
    events = list(trace.events)
    issues: list[QualityIssue] = []
    stamps = [e.timestamp for e in events]
    all_present = bool(events) and all(ts is not None for ts in stamps)
    comparable = (
        all_present and len({ts.tzinfo is not None for ts in stamps if ts is not None}) == 1
    )

    if comparable:
        decreasing = [
            events[i].event_id
            for i in range(1, len(events))
            if stamps[i] < stamps[i - 1]  # type: ignore[operator]
        ]
        if decreasing:
            issues.append(
                QualityIssue(
                    code="AL-W013",
                    message="Timestamps go backwards in file order; timeline sorted by timestamp",
                    event_ids=decreasing,
                    field="timestamp",
                )
            )
        ordered = sorted(events, key=lambda e: (e.timestamp, e.source_index))
        basis = "Sorted by timestamp, ties broken by file position."
    else:
        ordered = sorted(events, key=lambda e: e.source_index)
        if not events:
            basis = "The trace has no events."
        elif all_present:
            basis = "File order: timestamps mix timezone-aware and naive values."
        else:
            basis = "File order: not every event has a readable timestamp."
        if events:
            issues.append(
                QualityIssue(
                    code="AL-W016",
                    message=basis,
                    event_ids=[e.event_id for e in events if e.timestamp is None],
                    field="timestamp",
                )
            )

    known = {e.event_id for e in events}
    orphans = [e.event_id for e in events if e.parent_event_id and e.parent_event_id not in known]
    if orphans:
        issues.append(
            QualityIssue(
                code="AL-W012",
                message="parent_event_id refers to an event that is not in the trace",
                event_ids=orphans,
                field="parent_event_id",
            )
        )
    return Timeline(events=ordered, ordering_basis=basis, issues=issues)


def event_type_counts(events: list[Event]) -> dict[str, int]:
    return dict(sorted(Counter(e.event_type for e in events).items()))


def compute_duration(trace: Trace, timeline: Timeline) -> tuple[float | None, str]:
    """Return (duration_ms, basis). Never estimates when the data is insufficient."""
    started = trace.metadata.get("started_at")
    ended = trace.metadata.get("ended_at")
    if isinstance(started, str) and isinstance(ended, str):
        start_ts, end_ts = parse_timestamp(started), parse_timestamp(ended)
        if start_ts and end_ts and (start_ts.tzinfo is None) == (end_ts.tzinfo is None):
            return (
                end_ts - start_ts
            ).total_seconds() * 1000, "metadata.ended_at - metadata.started_at"
    stamps = [e.timestamp for e in timeline.events]
    if timeline.ordering_basis.startswith("Sorted") and len(stamps) >= 2:
        first, last = stamps[0], stamps[-1]
        assert first is not None and last is not None  # guaranteed by the "Sorted" basis
        return (
            (last - first).total_seconds() * 1000,
            "Last event timestamp - first event timestamp (excludes the last event's own duration).",
        )
    return None, "Not calculated: insufficient timing data."
