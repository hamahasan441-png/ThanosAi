"""Data quality gate. Invalid data is rejected, never repaired silently.

``assess`` returns a report with a 0-100 score. A dataset with any critical
issue, or a score under the threshold, is ``accepted=False`` and
``require_accepted`` raises; the dataset store refuses to serve rejected
versions to research or backtests.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field

import numpy as np

from research.discovery.bars import Bars, bucket_start

CRITICAL = "critical"
WARNING = "warning"
INFO = "info"

PENALTY = {CRITICAL: 40.0, WARNING: 6.0, INFO: 0.0}
MIN_SCORE = 70.0

EARLIEST = 631_152_000  # 1990-01-01 UTC


class DataRejected(ValueError):
    def __init__(self, report: QualityReport) -> None:
        codes = ", ".join(i.code for i in report.issues if i.severity == CRITICAL) or "low score"
        super().__init__(f"dataset rejected: {codes} (score {report.score:.1f})")
        self.report = report


@dataclass
class InstrumentSpec:
    symbol: str
    tick_size: float
    # FX and metals trade around the clock on weekdays; equities would not.
    session: str = "fx_24x5"
    max_spread: float | None = None


SPECS: dict[str, InstrumentSpec] = {
    "EURUSD": InstrumentSpec("EURUSD", 0.00001),
    "GBPUSD": InstrumentSpec("GBPUSD", 0.00001),
    "USDJPY": InstrumentSpec("USDJPY", 0.001),
    "XAUUSD": InstrumentSpec("XAUUSD", 0.01),
    "XAGUSD": InstrumentSpec("XAGUSD", 0.001),
    # Crypto trades every day, so a weekend gap is missing data, not a close.
    "BTCUSD": InstrumentSpec("BTCUSD", 0.01, session="crypto_24x7"),
    "ETHUSD": InstrumentSpec("ETHUSD", 0.01, session="crypto_24x7"),
    # Binance spot symbols (quote USDT). Without these a crypto weekend gap
    # fell through to the FX weekend-closure rule.
    "BTCUSDT": InstrumentSpec("BTCUSDT", 0.01, session="crypto_24x7"),
    "ETHUSDT": InstrumentSpec("ETHUSDT", 0.01, session="crypto_24x7"),
}


@dataclass
class Issue:
    code: str
    severity: str
    count: int
    detail: str
    sample: list[int] = field(default_factory=list)


@dataclass
class QualityReport:
    instrument: str
    timeframe: str
    rows: int
    content_hash: str
    score: float
    accepted: bool
    issues: list[Issue]
    checks: list[str]
    checked_at: float

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def _weekend_gap(t0: int, t1: int) -> bool:
    """True when the gap (t0, t1) is the FX weekend close: Friday ~21-22 UTC
    to Sunday ~21-22 UTC. Allows up to 56 hours and requires a Saturday inside."""
    if t1 - t0 > 56 * 3600:
        return False
    for t in range(t0, t1, 3600):
        if time.gmtime(t).tm_wday == 5:
            return True
    return False


def _weekly_open_offset(t: int) -> int:
    """Hours between a weekly open and the Sunday 17:00 New York open nearest it."""
    from datetime import datetime, timedelta, timezone
    from zoneinfo import ZoneInfo

    ny = ZoneInfo("America/New_York")
    local = datetime.fromtimestamp(t, tz=timezone.utc).astimezone(ny)
    best = None
    for shift in (-7, 0, 7):
        day = local.date() + timedelta(days=shift)
        sunday = day - timedelta(days=(day.weekday() + 1) % 7)
        expected = datetime(sunday.year, sunday.month, sunday.day, 17, tzinfo=ny).timestamp()
        diff = (t - expected) / 3600
        if best is None or abs(diff) < abs(best):
            best = diff
    return int(round(best or 0.0))


def _add(issues: list[Issue], code: str, sev: str, idx: np.ndarray, detail: str) -> None:
    idx = np.asarray(idx)
    if len(idx):
        issues.append(Issue(code, sev, int(len(idx)), detail, [int(i) for i in idx[:10]]))


def assess(
    bars: Bars,
    *,
    spec: InstrumentSpec | None = None,
    jump_sigmas: float = 12.0,
    stale_run: int = 30,
    now: float | None = None,
    min_score: float = MIN_SCORE,
) -> QualityReport:
    spec = spec or SPECS.get(bars.instrument.upper())
    issues: list[Issue] = []
    checks: list[str] = []
    n = len(bars)
    now = time.time() if now is None else now

    checks.append("non_empty")
    if n < 2:
        issues.append(Issue("too_few_rows", CRITICAL, n, "fewer than 2 rows", []))
        return _finish(bars, issues, checks, min_score)

    checks.append("finite_values")
    cols = np.vstack([bars.open, bars.high, bars.low, bars.close])
    _add(
        issues,
        "non_finite",
        CRITICAL,
        np.flatnonzero(~np.isfinite(cols).all(axis=0)),
        "NaN or infinite price",
    )
    _add(
        issues,
        "non_positive_price",
        CRITICAL,
        np.flatnonzero((np.nan_to_num(cols, nan=1.0) <= 0).any(axis=0)),
        "price <= 0",
    )

    checks.append("ohlc_consistency")
    with np.errstate(invalid="ignore"):
        bad = (
            (bars.high < np.maximum(bars.open, bars.close))
            | (bars.low > np.minimum(bars.open, bars.close))
            | (bars.high < bars.low)
        )
    _add(
        issues,
        "invalid_ohlc",
        CRITICAL,
        np.flatnonzero(bad),
        "high below open/close, low above open/close, or high < low",
    )

    checks.append("timestamps")
    dt = np.diff(bars.t)
    _add(
        issues,
        "non_monotonic_time",
        CRITICAL,
        np.flatnonzero(dt < 0) + 1,
        "timestamp earlier than the previous row",
    )
    _add(issues, "duplicate_time", CRITICAL, np.flatnonzero(dt == 0) + 1, "repeated timestamp")
    _add(
        issues,
        "misaligned_time",
        CRITICAL,
        np.flatnonzero(bucket_start(bars.t, bars.timeframe) != bars.t),
        f"timestamp not on a {bars.timeframe} boundary (expect UTC epoch seconds at bar open)",
    )
    _add(
        issues,
        "implausible_time",
        CRITICAL,
        np.flatnonzero((bars.t < EARLIEST) | (bars.t > now + 86400)),
        "timestamp before 1990 or in the future (milliseconds or local time?)",
    )

    checks.append("missing_bars")
    gap_idx = np.flatnonzero(dt > bars.step)
    unexpected = []
    closed = []
    for i in gap_idx:
        t0, t1 = int(bars.t[i]), int(bars.t[i + 1])
        if (spec is None or spec.session == "fx_24x5") and _weekend_gap(t0, t1):
            closed.append(i + 1)
        else:
            unexpected.append(i + 1)
    missing = int(sum((bars.t[i] - bars.t[i - 1]) // bars.step - 1 for i in unexpected))
    if unexpected:
        sev = CRITICAL if missing > 0.05 * n else WARNING
        issues.append(
            Issue(
                "missing_bars",
                sev,
                missing,
                f"{missing} bars missing in {len(unexpected)} gaps outside market close",
                [int(i) for i in unexpected[:10]],
            )
        )
    if closed:
        issues.append(
            Issue(
                "market_closed_gaps",
                INFO,
                len(closed),
                "weekend closures",
                [int(i) for i in closed[:10]],
            )
        )
        if bars.step <= 3600 and len(closed) >= 2:
            checks.append("session_alignment")
            offsets = [_weekly_open_offset(int(bars.t[i])) for i in closed]
            values, counts = np.unique(offsets, return_counts=True)
            common = int(values[np.argmax(counts)])
            if common != 0:
                issues.append(
                    Issue(
                        "timezone_offset_suspected",
                        WARNING,
                        int(counts.max()),
                        f"weekly opens sit {common:+d}h from Sunday 17:00 New York; "
                        "timestamps may not be UTC",
                        [int(i) for i in closed[:10]],
                    )
                )
            elif len(values) > 1 and counts.max() < 0.8 * len(offsets):
                issues.append(
                    Issue(
                        "timezone_inconsistent",
                        WARNING,
                        len(offsets),
                        f"weekly open offsets vary ({values.tolist()} h); a daylight-saving "
                        "shift may have been applied to stored times",
                        [int(i) for i in closed[:10]],
                    )
                )

    finite = np.isfinite(bars.close) & (bars.close > 0)
    if finite.all():
        checks.append("price_jumps")
        r = np.diff(np.log(bars.close))
        mad = np.median(np.abs(r - np.median(r))) * 1.4826
        if mad > 0:
            _add(
                issues,
                "price_jump",
                WARNING,
                np.flatnonzero(np.abs(r) > jump_sigmas * mad) + 1,
                f"close-to-close move above {jump_sigmas} robust sigma",
            )
        checks.append("range_outliers")
        rng_ = bars.high - bars.low
        med = np.median(rng_)
        if med > 0:
            _add(
                issues,
                "range_outlier",
                WARNING,
                np.flatnonzero(rng_ > 25 * med),
                "bar range above 25x the median range",
            )
        checks.append("stale_feed")
        flat = (bars.high == bars.low) & (bars.open == bars.close)
        runs = _runs(flat, stale_run)
        _add(
            issues,
            "stale_prices",
            WARNING,
            np.array(runs, dtype=int),
            f"runs of {stale_run}+ bars with no price change",
        )

    checks.append("volume")
    _add(issues, "negative_volume", CRITICAL, np.flatnonzero(bars.volume < 0), "volume < 0")
    if np.all(bars.volume == 0):
        issues.append(
            Issue("no_volume", INFO, n, "volume column is all zero; volume studies skip", [])
        )

    if bars.spread is not None:
        checks.append("spread")
        _add(issues, "negative_spread", CRITICAL, np.flatnonzero(bars.spread < 0), "spread < 0")
        med = np.median(bars.spread)
        if med > 0:
            _add(
                issues,
                "spread_spike",
                WARNING,
                np.flatnonzero(bars.spread > 20 * med),
                "spread above 20x median",
            )
        if spec and spec.max_spread is not None:
            _add(
                issues,
                "spread_above_limit",
                WARNING,
                np.flatnonzero(bars.spread > spec.max_spread),
                "spread above instrument limit",
            )

    if spec is not None and bars.series != "synthetic":
        checks.append("tick_size")
        with np.errstate(invalid="ignore"):
            ticks = cols / spec.tick_size
            off = np.abs(ticks - np.round(ticks)) > 1e-3
        _add(
            issues,
            "off_tick_price",
            WARNING,
            np.flatnonzero(off.any(axis=0)),
            f"price not a multiple of tick size {spec.tick_size}",
        )
    elif spec is None:
        issues.append(
            Issue(
                "unknown_instrument_spec",
                INFO,
                0,
                "no instrument specification; tick and session checks skipped",
                [],
            )
        )

    checks.append("survivorship")
    if bars.meta.get("universe_as_of") is None and bars.meta.get("universe_selection"):
        issues.append(
            Issue(
                "survivorship_unknown",
                WARNING,
                0,
                "instrument was chosen from a universe without a point-in-time date",
                [],
            )
        )
    return _finish(bars, issues, checks, min_score)


def _runs(flags: np.ndarray, length: int) -> list[int]:
    starts = []
    run = 0
    for i, f in enumerate(flags):
        run = run + 1 if f else 0
        if run == length:
            starts.append(i - length + 1)
    return starts


def _finish(bars: Bars, issues: list[Issue], checks: list[str], min_score: float) -> QualityReport:
    score = 100.0
    for issue in issues:
        score -= PENALTY[issue.severity]
    score = max(0.0, score)
    accepted = score >= min_score and not any(i.severity == CRITICAL for i in issues)
    return QualityReport(
        instrument=bars.instrument,
        timeframe=bars.timeframe,
        rows=len(bars),
        content_hash=bars.content_hash(),
        score=score,
        accepted=accepted,
        issues=issues,
        checks=checks,
        checked_at=time.time(),
    )


def require_accepted(report: QualityReport) -> None:
    if not report.accepted:
        raise DataRejected(report)


def check_lookahead(
    feature: Callable[[Bars], np.ndarray],
    bars: Bars,
    *,
    probes: int = 8,
    seed: int = 0,
) -> list[int]:
    """Indices where a feature changes when later bars are removed.

    A causal feature gives the same value at i on bars[: i + 1] and on the
    full series. Any index returned here is look-ahead or leakage.
    """
    full = feature(bars)
    rng = np.random.default_rng(seed)
    lo = min(len(bars) - 1, 50)
    cuts = sorted(set(rng.integers(lo, len(bars), size=probes).tolist()))
    leaks = []
    for cut in cuts:
        part = feature(bars.slice(0, cut + 1))
        a, b = part[cut], full[cut]
        if not (np.isnan(a) and np.isnan(b)) and not np.isclose(a, b, rtol=1e-9, atol=1e-12):
            leaks.append(int(cut))
    return leaks


def compare_sources(a: Bars, b: Bars, tick_size: float) -> dict[str, float]:
    """Broker or feed inconsistency on shared timestamps, in ticks."""
    common, ia, ib = np.intersect1d(a.t, b.t, return_indices=True)
    if len(common) == 0:
        return {
            "shared_bars": 0.0,
            "median_close_diff_ticks": float("nan"),
            "mismatch_fraction": float("nan"),
        }
    diff = np.abs(a.close[ia] - b.close[ib]) / tick_size
    return {
        "shared_bars": float(len(common)),
        "median_close_diff_ticks": float(np.median(diff)),
        "p99_close_diff_ticks": float(np.quantile(diff, 0.99)),
        "mismatch_fraction": float(np.mean(diff > 10)),
        "only_in_a": float(len(a.t) - len(common)),
        "only_in_b": float(len(b.t) - len(common)),
    }


def check_split_leakage(train_t: np.ndarray, test_t: np.ndarray, embargo: int = 0) -> bool:
    """True when train and test overlap in time (including an embargo window)."""
    if len(train_t) == 0 or len(test_t) == 0:
        return False
    return bool(train_t.max() + embargo >= test_t.min() and test_t.max() + embargo >= train_t.min())
