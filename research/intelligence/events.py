"""Point-in-time event records.

An event has an anchor bar (``index``, the bar it refers to) and a
confirmation bar (``confirm``, the first bar at whose close it is knowable).
``known_at`` is the close time of the confirmation bar. Every consumer, from
statistics to the chart, uses ``confirm``/``known_at``; nothing may act on an
event earlier.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from typing import Any

import numpy as np

from research.discovery.bars import Bars, dataset_label


@dataclass
class EventRecord:
    event_id: str
    name: str
    family: str
    instrument: str
    timeframe: str
    index: int
    confirm: int
    time: int
    known_at: int
    price: float
    direction: int
    algorithm: str
    algorithm_version: str
    status: str = "confirmed"
    evidence_score: float | None = None
    context: dict[str, Any] = field(default_factory=dict)
    invalidation: str = ""
    # Measured after ``known_at``. Research labels only, never inputs.
    outcome: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def make_event(
    bars: Bars,
    name: str,
    family: str,
    index: int,
    confirm: int,
    direction: int,
    price: float,
    *,
    algorithm: str,
    version: str,
    invalidation: str = "",
    context: dict[str, Any] | None = None,
    status: str = "confirmed",
    key: str = "",
) -> EventRecord:
    """``key`` separates events that share a name and bars but differ in
    subject, such as breaches of two different levels on the same bar."""
    if confirm < index:
        raise ValueError("an event cannot be confirmed before the bar it refers to")
    blob = json.dumps(
        [dataset_label(bars), name, int(bars.t[index]), int(bars.t[confirm]), algorithm, version]
        + ([key] if key else []),
        default=str,
    )
    return EventRecord(
        event_id="evt_" + hashlib.sha256(blob.encode()).hexdigest()[:16],
        name=name,
        family=family,
        instrument=bars.instrument,
        timeframe=bars.timeframe,
        index=int(index),
        confirm=int(confirm),
        time=int(bars.t[index]),
        known_at=int(bars.t[confirm]) + bars.step,
        price=float(price),
        direction=int(direction),
        algorithm=algorithm,
        algorithm_version=version,
        status=status,
        context=_clean(context or {}),
        invalidation=invalidation,
    )


def _clean(d: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in d.items():
        if isinstance(v, np.generic):
            v = v.item()
        if isinstance(v, float) and not np.isfinite(v):
            v = None
        out[k] = v
    return out


def events_hash(events: Iterable[EventRecord]) -> str:
    """Order-independent digest of event identities and positions; the chart
    and the numeric report both carry it so they can be compared."""
    rows = sorted(f"{e.event_id}|{e.index}|{e.confirm}|{e.price:.10g}" for e in events)
    return hashlib.sha256("\n".join(rows).encode()).hexdigest()


def by_name(events: Iterable[EventRecord]) -> dict[str, list[EventRecord]]:
    out: dict[str, list[EventRecord]] = {}
    for e in events:
        out.setdefault(e.name, []).append(e)
    return out


class Timeline:
    """Events ordered by the time they became known."""

    def __init__(self, events: Iterable[EventRecord]) -> None:
        self.events = sorted(events, key=lambda e: (e.known_at, e.event_id))
        self._known = np.array([e.known_at for e in self.events], dtype=np.int64)

    def known_by(self, t: int) -> list[EventRecord]:
        """Every event whose confirmation bar had closed by time ``t``."""
        return self.events[: int(np.searchsorted(self._known, t, side="right"))]

    def latest(self, t: int, name: str | None = None) -> EventRecord | None:
        for e in reversed(self.known_by(t)):
            if name is None or e.name == name:
                return e
        return None

    def __len__(self) -> int:
        return len(self.events)


def as_of(bars: Bars, t: int) -> Bars:
    """The bars whose close time is at or before ``t``: what existed then."""
    stop = int(np.searchsorted(bars.t + bars.step, t, side="right"))
    return bars.slice(0, stop)
