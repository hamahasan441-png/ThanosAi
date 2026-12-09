"""Trading sessions with daylight saving handled by ``zoneinfo``.

Session hours are conventions, recorded here so results can be reproduced:
Asia 09:00-18:00 Tokyo, London 08:00-16:30 London, New York 08:00-17:00 New
York. The FX trading day rolls at 17:00 New York. These are research
dimensions; no session is assumed to be profitable.
"""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import numpy as np

SESSIONS: dict[str, tuple[str, int, int]] = {
    # name: (zone, start minute of day, end minute of day) in local time
    "asia": ("Asia/Tokyo", 9 * 60, 18 * 60),
    "london": ("Europe/London", 8 * 60, 16 * 60 + 30),
    "new_york": ("America/New_York", 8 * 60, 17 * 60),
}
LABELS = ("overlap_london_new_york", "london", "new_york", "asia", "off_session")
DEFINITION = (
    "asia 09:00-18:00 Asia/Tokyo; london 08:00-16:30 Europe/London; new_york 08:00-17:00 "
    "America/New_York; overlap = london and new_york; local clocks include daylight saving"
)


def _offset(t: np.ndarray, zone: str) -> np.ndarray:
    """UTC offset in seconds for each timestamp, computed once per distinct hour."""
    tz = ZoneInfo(zone)
    hours = np.asarray(t, dtype=np.int64) // 3600
    uniq, inv = np.unique(hours, return_inverse=True)
    offs = np.array(
        [
            datetime.fromtimestamp(int(h) * 3600, tz=timezone.utc)
            .astimezone(tz)
            .utcoffset()
            .total_seconds()
            for h in uniq
        ],
        dtype=np.int64,
    )
    return offs[inv]


def _minutes(t: np.ndarray, zone: str) -> np.ndarray:
    local = np.asarray(t, dtype=np.int64) + _offset(t, zone)
    return (local % 86400) // 60


def session_flags(t: np.ndarray) -> dict[str, np.ndarray]:
    flags = {}
    for name, (zone, start, end) in SESSIONS.items():
        m = _minutes(t, zone)
        flags[name] = (m >= start) & (m < end)
    flags["overlap_london_new_york"] = flags["london"] & flags["new_york"]
    return flags


def session_labels(t: np.ndarray) -> np.ndarray:
    """One label per bar open time, by priority overlap > london > new_york > asia."""
    f = session_flags(t)
    out = np.full(len(t), "off_session", dtype=object)
    for name in ("asia", "new_york", "london", "overlap_london_new_york"):
        out[f[name]] = name
    return out


def fx_day(t: np.ndarray) -> np.ndarray:
    """FX trading-day id: a day starts at 17:00 New York (seven hours before
    local midnight), so the id is the shifted local date."""
    local = np.asarray(t, dtype=np.int64) + _offset(t, "America/New_York") + 7 * 3600
    return local // 86400
