"""Five-field cron expressions evaluated in an IANA time zone.

Fields: minute hour day-of-month month day-of-week. Supported syntax per
field: ``*``, ``n``, ``a-b``, ``*/s``, ``a-b/s`` and comma lists; month and
weekday names (jan..dec, sun..sat). When both day fields are restricted a day
matches either one, as in classic cron.

Daylight saving: a wall time that does not exist (the spring-forward gap) is
skipped, and a wall time that occurs twice (fall-back) fires once, at the
first occurrence.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

UTC = timezone.utc

_MONTHS = {
    m: i + 1
    for i, m in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
    )
}
_DAYS = {d: i for i, d in enumerate(["sun", "mon", "tue", "wed", "thu", "fri", "sat"])}
_SEARCH_DAYS = 366 * 5


class CronError(ValueError):
    pass


def zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise CronError(f"unknown time zone {name!r}") from exc


def _field(text: str, lo: int, hi: int, names: dict[str, int] | None) -> frozenset[int]:
    out: set[int] = set()
    for part in text.lower().split(","):
        if not part:
            raise CronError("empty cron list item")
        step = 1
        if "/" in part:
            part, raw_step = part.split("/", 1)
            if not raw_step.isdigit() or int(raw_step) < 1:
                raise CronError(f"bad step {raw_step!r}")
            step = int(raw_step)
        if part == "*":
            start, end = lo, hi
        elif "-" in part:
            a, b = part.split("-", 1)
            start, end = _value(a, names), _value(b, names)
        else:
            start = _value(part, names)
            end = hi if step > 1 else start
        if not (lo <= start <= hi and lo <= end <= hi) or start > end:
            raise CronError(f"value out of range {lo}-{hi}: {text!r}")
        out.update(range(start, end + 1, step))
    return frozenset(out)


def _value(token: str, names: dict[str, int] | None) -> int:
    if names and token in names:
        return names[token]
    if not token.isdigit():
        raise CronError(f"bad cron value {token!r}")
    return int(token)


@dataclass(frozen=True)
class Cron:
    minutes: frozenset[int]
    hours: frozenset[int]
    days: frozenset[int]
    months: frozenset[int]
    weekdays: frozenset[int]  # 0 = Sunday
    dom_any: bool
    dow_any: bool

    def day_matches(self, d: date) -> bool:
        if d.month not in self.months:
            return False
        dom = d.day in self.days
        dow = (d.isoweekday() % 7) in self.weekdays
        if self.dom_any and self.dow_any:
            return True
        if self.dom_any:
            return dow
        if self.dow_any:
            return dom
        return dom or dow


def parse(expr: str) -> Cron:
    parts = expr.split()
    if len(parts) != 5:
        raise CronError("a cron expression has five fields: minute hour day month weekday")
    minute, hour, dom, month, dow = parts
    weekdays = _field(dow.replace("7", "0") if dow != "*/7" else dow, 0, 6, _DAYS)
    return Cron(
        minutes=_field(minute, 0, 59, None),
        hours=_field(hour, 0, 23, None),
        days=_field(dom, 1, 31, None),
        months=_field(month, 1, 12, _MONTHS),
        weekdays=weekdays,
        dom_any=dom == "*",
        dow_any=dow == "*",
    )


def _to_utc(wall: datetime, tz: ZoneInfo) -> datetime | None:
    """UTC instant of a local wall time, or None when it does not exist."""
    local = wall.replace(tzinfo=tz, fold=0)
    utc = local.astimezone(timezone.utc)
    if utc.astimezone(tz).replace(tzinfo=None) != wall:
        return None
    return utc


def next_after(cron: Cron, after: datetime, tz_name: str) -> datetime | None:
    """First fire time strictly after ``after`` (aware), in UTC."""
    tz = zone(tz_name)
    after = after.astimezone(timezone.utc)
    local_after = after.astimezone(tz)
    day = local_after.date()
    hours = sorted(cron.hours)
    minutes = sorted(cron.minutes)
    for _ in range(_SEARCH_DAYS):
        if cron.day_matches(day):
            for h in hours:
                for m in minutes:
                    wall = datetime.combine(day, time(h, m))
                    utc = _to_utc(wall, tz)
                    if utc is not None and utc > after:
                        return utc
        day += timedelta(days=1)
    return None


def next_interval(anchor: datetime, interval_s: float, after: datetime) -> datetime:
    """First ``anchor + k * interval`` strictly after ``after``."""
    if after < anchor:
        return anchor
    k = int((after - anchor).total_seconds() // interval_s) + 1
    return anchor + timedelta(seconds=k * interval_s)
