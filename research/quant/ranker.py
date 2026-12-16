"""Source ranker: the best source for an instrument, timeframe and window (WP1).

Pure policy: it reads the instrument registry, the provider facts and the
request, and returns a :class:`Plan` with the chosen source, why, the
acquisition windows (split by the provider's own ``max_days``), the
alternatives and the caveat labels. It never fetches, writes or registers
anything.

Policy (Master Plan v1.0 §4.2, in order):

1. FX and metals with ``spread`` or ``ticks`` and a window of at most 31 days
   use Dukascopy ticks (native M1, resampled).
2. FX and metals otherwise use Dukascopy minute candles (resampled). A window
   longer than the 31-day tick limit carries ``spread_unavailable`` and
   offers the last 31 days as a separate ``tick_sample`` acquisition.
3. Crypto uses Binance.
4. Kraken is used only when the requested start is inside its most recent
   720 bars; the plan is labelled ``window_limited`` and names the first bar.
5. An operator MT5 export is used when it is configured.
6. The ECB reference rate is never a price source; it is listed as
   ``crosscheck_only`` for supported pairs.

``single_source`` is true when exactly one installed, configured price source
serves the instrument and timeframe. ``crosscheck_with`` names a second
price source that covers the window, and the ECB when the pair has a
reference rate.
"""

from __future__ import annotations

import time
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any

from research.discovery.bars import timeframe_seconds
from research.quant import instruments, reference

NEEDS = ("spread", "flow", "ticks", "follow")
_NEED_TEXT = {
    "spread": "quoted spreads",
    "flow": "taker-buy volume (signed order flow)",
    "ticks": "tick data",
    "follow": "live following of closed bars",
}
WINDOWS = {
    "1y": 365 * 86400,
    "6m": 182 * 86400,
    "30d": 30 * 86400,
}
DEFAULT_WINDOW = "30d"
TICK_MAX_DAYS = 31
DEFAULT_MAX_DAYS = {
    "dukascopy": 400,
    "dukascopy_ticks": 31,
    "binance": 3 * 366,
    "kraken": 400,
    "mt5_export": 3660,
}
_FX = ("forex", "precious_metal")
_PREFERENCE = {
    "fx": ("dukascopy_ticks", "dukascopy", "kraken", "mt5_export"),
    "crypto": ("binance", "kraken", "mt5_export", "dukascopy", "dukascopy_ticks"),
    "other": ("dukascopy", "binance", "kraken", "mt5_export", "dukascopy_ticks"),
}
_FAMILY = {"dukascopy": "dukascopy", "dukascopy_ticks": "dukascopy"}


class RankerError(ValueError):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


@dataclass
class Plan:
    instrument: str
    timeframe: str
    start: int
    end: int
    needs: list[str]
    chosen: str | None
    native_timeframe: str | None
    resample_to: str | None
    acquisitions: list[dict[str, Any]] = field(default_factory=list)
    reason: str = ""
    alternatives: list[dict[str, Any]] = field(default_factory=list)
    single_source: bool = False
    single_source_reason: str = ""
    crosscheck_with: list[str] = field(default_factory=list)
    labels: list[str] = field(default_factory=list)
    first_bar: str | None = None
    window_limited: bool = False
    tick_sample: bool = False

    def to_dict(self) -> dict[str, Any]:
        out = asdict(self)
        out["window_days"] = round((self.end - self.start) / 86400, 3)
        return out


# ----------------------------------------------------------------- windows
def _epoch(value: Any) -> int:
    if isinstance(value, bool):
        raise RankerError("invalid_window", "window bound must be a date or epoch seconds")
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, str):
        try:
            stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise RankerError("invalid_window", f"cannot read date {value!r}") from exc
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        return int(stamp.timestamp())
    if hasattr(value, "year"):
        return int(datetime(value.year, value.month, value.day, tzinfo=timezone.utc).timestamp())
    raise RankerError("invalid_window", f"cannot read window bound {value!r}")


def settlement_seconds(asset_class: str | Mapping[str, Any], provider_id: str | None = None) -> int:
    """A bar is settled whole days for Dukascopy candles, otherwise whole hours."""
    if provider_id == "dukascopy":
        return 86400
    if isinstance(asset_class, Mapping):
        asset_class = str(asset_class.get("asset_class", ""))
    if asset_class in _FX and provider_id is None:
        return 86400
    return 3600


def settled_end(asset_class: str, now: int, provider_id: str | None = None) -> int:
    step = settlement_seconds(asset_class, provider_id)
    return now - now % step


def parse_window(
    window: Any,
    *,
    asset_class: str = "forex",
    now: int | None = None,
    clock: Any = None,
) -> tuple[int, int]:
    """Turn ``1y | 6m | 30d | {"from", "to"}`` into a settled ``(start, end)``."""
    current = int(clock() if callable(clock) else time.time()) if now is None else int(now)
    end_ceiling = settled_end(asset_class, current)
    if window is None or window == "":
        window = DEFAULT_WINDOW
    if isinstance(window, str):
        key = window.strip().lower()
        if key not in WINDOWS:
            raise RankerError(
                "invalid_window",
                f"window must be one of {list(WINDOWS)} or {{from, to}}, not {window!r}",
            )
        end = end_ceiling
        start = end - WINDOWS[key]
        return start, end
    if isinstance(window, Mapping):
        unknown = set(window) - {"from", "to"}
        if unknown:
            raise RankerError("invalid_window", f"unknown window keys: {sorted(unknown)}")
        if "from" not in window or "to" not in window:
            raise RankerError("invalid_window", "a window object needs from and to")
        start = _epoch(window["from"])
        end = _epoch(window["to"])
        if end > current:
            end = current
        end = settled_end(asset_class, end)
        if end <= start:
            raise RankerError("invalid_window", "window end must be after start")
        return start, end
    raise RankerError("invalid_window", "window must be a duration string or {from, to}")


# --------------------------------------------------------------- providers
@dataclass
class _Facts:
    installed: bool
    configured: bool
    note: str
    followable: bool
    max_days: int
    provider: Any = None


def _facts(pid: str, providers: Any, live_tested: Any) -> _Facts:
    p = None
    if providers is not None:
        if isinstance(providers, Mapping):
            p = providers.get(pid)
        else:
            try:
                p = providers[pid]
            except (KeyError, TypeError):
                p = None
    if p is None:
        return _Facts(False, False, "provider is not installed here", False,
                      DEFAULT_MAX_DAYS.get(pid, 400))
    if isinstance(p, Mapping):
        installed = bool(p.get("installed", True))
        configured = bool(p.get("configured", False))
        note = str(p.get("configuration_note", "") or "")
        followable = bool(p.get("followable", False))
        caps = p.get("capabilities")
        if isinstance(caps, Mapping) and "follow" in caps:
            followable = bool(caps["follow"])
        max_days = int(p.get("max_days") or DEFAULT_MAX_DAYS.get(pid, 400))
        return _Facts(installed, configured, note, followable, max_days, p)
    installed = True
    configured = True
    note = ""
    cfg = getattr(p, "configured", None)
    try:
        if callable(cfg):
            res = cfg()
            if isinstance(res, tuple) and len(res) == 2:
                configured, note = bool(res[0]), str(res[1] or "")
            else:
                configured = bool(res)
        elif cfg is not None:
            configured = bool(cfg)
    except Exception as exc:  # a provider that cannot answer is not configured
        configured, note = False, f"{type(exc).__name__}: {exc}"
    followable = bool(getattr(p, "followable", False))
    max_days = int(getattr(p, "max_days", DEFAULT_MAX_DAYS.get(pid, 400)))
    return _Facts(installed, configured, note, followable, max_days, p)


def _native(mapping: instruments.ProviderSymbol, tf: str) -> str | None:
    if tf in mapping.timeframes:
        return tf
    step = timeframe_seconds(tf)
    for src in mapping.timeframes:
        s = timeframe_seconds(src)
        if s < step and step % s == 0:
            return src
    return None


def _caps(mapping: instruments.ProviderSymbol, facts: _Facts) -> dict[str, bool]:
    types = set(mapping.data_types)
    return {
        "spread": "spread_observations" in types,
        "flow": "taker_buy_volume" in types,
        "ticks": "tick_data" in types,
        "follow": facts.followable,
    }


def _missing_needs(caps: Mapping[str, bool], needs: list[str]) -> list[str]:
    return [n for n in needs if not caps.get(n, False)]


def _iso(ts: int) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()


def _kraken_oldest(facts: _Facts, pid: str, native_tf: str, clock: Any) -> int | None:
    """Kraken serves only the most recent 720 bars of each interval."""
    p = facts.provider
    fn = getattr(p, "oldest_start", None)
    if callable(fn):
        try:
            return int(fn(native_tf))
        except Exception:
            return None
    step = timeframe_seconds(native_tf)
    now = int(clock() if callable(clock) else time.time())
    return now - now % step - (720 - 1) * step


def _split(start: int, end: int, max_days: int) -> list[tuple[int, int]]:
    span = max(1, int(max_days)) * 86400
    out: list[tuple[int, int]] = []
    a = start
    while a < end:
        b = min(a + span, end)
        out.append((a, b))
        a = b
    return out


# -------------------------------------------------------------------- rank
def rank(
    instrument: str,
    timeframe: str,
    start: int | None = None,
    end: int | None = None,
    needs: list[str] | tuple[str, ...] = (),
    providers: Any = None,
    live_tested: Mapping[str, bool] | None = None,
    *,
    clock: Any = None,
    window: Any = None,
) -> Plan:
    """Rank sources for one request. See the module docstring for the policy."""
    inst = instruments.get(instrument)
    tf = str(timeframe or "").upper()
    if not tf:
        raise RankerError("invalid_request", "timeframe is required")
    try:
        timeframe_seconds(tf)
    except ValueError as exc:
        raise RankerError("invalid_request", f"unknown timeframe {tf!r}") from exc
    wanted = [str(n) for n in needs]
    unknown = [n for n in wanted if n not in NEEDS]
    if unknown:
        raise RankerError("invalid_request", f"unknown needs {unknown}; use {list(NEEDS)}")
    current = int(clock() if callable(clock) else time.time())
    if window is not None or start is None or end is None:
        start_i, end_i = parse_window(
            window if window is not None else DEFAULT_WINDOW,
            asset_class=inst.asset_class,
            now=current,
            clock=clock,
        )
    else:
        start_i, end_i = int(start), int(end)
        if end_i > current:
            end_i = current
        end_i = settled_end(inst.asset_class, end_i)
        if end_i <= start_i:
            raise RankerError("invalid_request", "end must be after start")
    if end_i <= start_i:
        raise RankerError("invalid_request", "end must be after start")
    if providers is None:
        from research.quant.providers import default_providers

        providers = default_providers()
    tested = dict(live_tested or {})
    window_days = (end_i - start_i) / 86400
    is_fx = inst.asset_class in _FX
    group = "fx" if is_fx else ("crypto" if inst.asset_class == "crypto" else "other")
    order = _PREFERENCE[group]

    facts: dict[str, _Facts] = {}
    mappings: dict[str, instruments.ProviderSymbol] = {}
    for m in inst.providers:
        mappings[m.provider_id] = m
        facts[m.provider_id] = _facts(m.provider_id, providers, tested)

    tick_pid = "dukascopy_ticks"
    tick_mapping = mappings.get(tick_pid)
    tick_f = facts.get(tick_pid)
    tick_native = _native(tick_mapping, tf) if tick_mapping else None
    tick_max = tick_f.max_days if tick_f else TICK_MAX_DAYS
    tick_usable = bool(
        tick_mapping and tick_f and tick_f.installed and tick_f.configured and tick_native
    )
    # If Dukascopy candles are chosen for a window longer than the tick limit,
    # spread/ticks cannot be met by the primary source; the plan says so and
    # offers the last tick-sized window separately.
    long_window_fx = is_fx and window_days > tick_max

    asks_for_ticks = bool(set(wanted) & {"spread", "ticks"}) or "follow" in wanted

    def eligibility(pid: str) -> tuple[bool, list[str], str | None]:
        mapping = mappings.get(pid)
        if mapping is None:
            return False, [f"is not mapped for {inst.symbol}"], None
        f = facts[pid]
        reasons: list[str] = []
        if not f.installed:
            reasons.append("is not installed here")
        elif not f.configured:
            reasons.append(f"is not configured: {f.note}" if f.note else "is not configured")
        native = _native(mapping, tf)
        if native is None:
            reasons.append(f"does not serve {tf}")
        caps = _caps(mapping, f)
        for n in _missing_needs(caps, wanted):
            reasons.append(f"does not publish {_NEED_TEXT[n]}")
        if pid == "dukascopy_ticks" and not reasons:
            if window_days > f.max_days:
                reasons.append(
                    f"serves at most {f.max_days} days per acquisition window; the requested "
                    f"window is {window_days:.0f} days"
                )
            elif not asks_for_ticks:
                reasons.append("the request does not ask for quoted spreads, tick data or follow")
        if pid == "kraken" and reasons == [] and native is not None:
            oldest = _kraken_oldest(f, pid, native, clock)
            if oldest is not None and start_i < oldest:
                reasons.append(
                    f"serves only the most recent 720 {native} bars "
                    f"(first bar {_iso(oldest)}); the requested start is older"
                )
        return not reasons, reasons, native

    chosen: str | None = None
    chosen_reason = ""
    labels: list[str] = []
    first_bar: str | None = None
    window_limited = False
    tick_sample = False

    for pid in order:
        if pid not in mappings:
            continue
        ok, reasons, native = eligibility(pid)
        if pid == "dukascopy" and not ok and long_window_fx and native is not None:
            # Explicit policy exception: candles plus a labelled tick sample.
            f = facts[pid]
            hard: list[str] = []
            if not f.installed:
                hard.append("is not installed here")
            elif not f.configured:
                hard.append(f"is not configured: {f.note}" if f.note else "is not configured")
            caps = _caps(mappings[pid], f)
            missing = _missing_needs(caps, [n for n in wanted if n not in ("spread", "ticks")])
            if missing:
                hard.append(f"does not publish {_NEED_TEXT[missing[0]]}")
            if not hard:
                ok, reasons = True, []
        if not ok:
            continue
        chosen = pid
        if pid == "dukascopy_ticks":
            rt = f"dukascopy_ticks serves {inst.symbol} {tf} from native {native}"
            if native != tf:
                rt += f" (resampled to {tf})"
            rt += " with real bid and ask quotes and a measured spread"
            if wanted:
                rt += "; it publishes " + ", ".join(_NEED_TEXT[n] for n in wanted)
            chosen_reason = rt
        elif pid == "dukascopy":
            if native != tf:
                chosen_reason = (
                    f"dukascopy serves {inst.symbol} {tf} from native {native} "
                    f"(resampled to {tf}); the archive carries no ask or spread"
                )
            else:
                chosen_reason = (
                    f"dukascopy serves {inst.symbol} {tf} natively; "
                    "the archive carries no ask or spread"
                )
            if long_window_fx:
                chosen_reason += (
                    f"; {window_days:.0f} days exceeds the {tick_max}-day tick limit, so "
                    "candles are used and a tick sample is offered separately"
                )
            labels.append("spread_unavailable")
            if long_window_fx and tick_usable:
                tick_sample = True
                labels.append("tick_sample")
        elif pid == "binance":
            chosen_reason = f"binance serves {inst.symbol} {tf} natively from spot klines"
            caps = _caps(mappings[pid], facts[pid])
            if not caps["spread"]:
                labels.append("spread_unavailable")
            if "follow" in wanted or facts[pid].followable:
                chosen_reason += "; it publishes closed bars for live following"
        elif pid == "kraken":
            oldest = _kraken_oldest(facts[pid], pid, native or tf, clock)
            window_limited = True
            first_bar = _iso(oldest) if oldest is not None else None
            labels.append("window_limited")
            labels.append("spread_unavailable")
            chosen_reason = (
                f"kraken serves {inst.symbol} {tf} from its public OHLC endpoint "
                f"(most recent 720 bars only; first bar {first_bar})"
            )
        elif pid == "mt5_export":
            chosen_reason = (
                f"mt5_export serves {inst.symbol} {tf} from the configured operator export"
            )
            if not _caps(mappings[pid], facts[pid])["spread"]:
                labels.append("spread_unavailable")
        break

    # Alternatives: every mapped source that was not chosen, plus the ECB.
    alternatives: list[dict[str, Any]] = []
    for m in inst.providers:
        pid = m.provider_id
        if pid == chosen:
            continue
        ok, reasons, native = eligibility(pid)
        if pid == "dukascopy" and not ok and long_window_fx:
            f = facts[pid]
            caps = _caps(m, f)
            missing = _missing_needs(caps, [n for n in wanted if n not in ("spread", "ticks")])
            if f.installed and f.configured and native is not None and not missing:
                ok, reasons = True, []
        if pid == "dukascopy_ticks" and not ok and long_window_fx and tick_sample:
            why = (
                f"not chosen as primary: the {tick_max}-day tick limit does not cover this "
                f"{window_days:.0f}-day window; offered as a separate tick sample"
            )
        elif ok and chosen:
            why = f"not needed: {chosen} ranks first for this request"
        elif ok:
            why = "not chosen"
        else:
            why = "; ".join(reasons) or "not chosen"
        alternatives.append({
            "provider_id": pid,
            "why_not": why,
            "live_tested": bool(tested.get(pid, False)),
        })
    if reference.supported(inst.symbol):
        alternatives.append({
            "provider_id": "ecb",
            "role": "crosscheck_only",
            "why_not": "ECB reference rates are a crosscheck only, never a price source",
        })

    if chosen is None:
        bits = []
        for a in alternatives:
            if a["provider_id"] == "ecb":
                continue
            bits.append(f"{a['provider_id']} {a['why_not']}")
        reason = "no source serves this: " + ("; ".join(bits) if bits else "no mapped source")
    else:
        reason = chosen_reason

    # Acquisitions: the chosen source split by max_days, plus an optional tick sample.
    acquisitions: list[dict[str, Any]] = []
    native_tf: str | None = None
    resample_to: str | None = None
    if chosen is not None:
        native_tf = _native(mappings[chosen], tf)
        resample_to = tf if native_tf and native_tf != tf else None
        max_days = facts[chosen].max_days
        for a, b in _split(start_i, end_i, max_days):
            acquisitions.append({
                "role": "primary",
                "provider_id": chosen,
                "instrument": inst.symbol,
                "timeframe": native_tf,
                "resample_to": resample_to,
                "start": a,
                "end": b,
            })
        if chosen == "dukascopy" and tick_sample and tick_mapping is not None:
            sample_start = max(start_i, end_i - tick_max * 86400)
            sample_native = tick_native or tick_mapping.timeframes[0]
            sample_resample = tf if sample_native != tf else None
            for a, b in _split(sample_start, end_i, tick_max):
                acquisitions.append({
                    "role": "tick_sample",
                    "provider_id": tick_pid,
                    "instrument": inst.symbol,
                    "timeframe": sample_native,
                    "resample_to": sample_resample,
                    "start": a,
                    "end": b,
                })

    # Crosscheck sources: independent installed price sources covering the window, plus ECB.
    crosscheck_with: list[str] = []
    chosen_family = _FAMILY.get(chosen or "")
    for m in inst.providers:
        pid = m.provider_id
        if pid == chosen or _FAMILY.get(pid) == chosen_family and chosen_family is not None:
            continue
        f = facts[pid]
        if not (f.installed and f.configured):
            continue
        native = _native(m, tf)
        if native is None:
            continue
        if pid == "kraken":
            oldest = _kraken_oldest(f, pid, native, clock)
            if oldest is None or start_i < oldest:
                continue
        crosscheck_with.append(pid)
    if reference.supported(inst.symbol):
        crosscheck_with.append("ecb")

    # Single source: exactly one installed, configured price source serves this pair and TF.
    serving = []
    for m in inst.providers:
        f = facts[m.provider_id]
        if f.installed and f.configured and _native(m, tf) is not None:
            serving.append(m.provider_id)
    single_source = len(serving) == 1
    if single_source:
        single_source_reason = (
            f"only {serving[0]} is installed and configured for {inst.symbol} {tf}; "
            "no second price source is mapped and configured"
        )
    elif serving:
        single_source_reason = (
            f"{len(serving)} price sources are installed and configured for "
            f"{inst.symbol} {tf}: {', '.join(sorted(serving))}"
        )
    else:
        single_source = False
        single_source_reason = (
            f"no installed and configured price source serves {inst.symbol} {tf}"
        )

    # Deduplicate labels in a stable order.
    ordered_labels: list[str] = []
    for label in ("spread_unavailable", "window_limited", "tick_sample", *labels):
        if label in labels and label not in ordered_labels:
            ordered_labels.append(label)

    plan = Plan(
        instrument=inst.symbol,
        timeframe=tf,
        start=start_i,
        end=end_i,
        needs=wanted,
        chosen=chosen,
        native_timeframe=native_tf,
        resample_to=resample_to,
        acquisitions=acquisitions,
        reason=reason,
        alternatives=alternatives,
        single_source=single_source,
        single_source_reason=single_source_reason,
        crosscheck_with=crosscheck_with,
        labels=ordered_labels,
        first_bar=first_bar,
        window_limited=window_limited,
        tick_sample=tick_sample,
    )
    return plan
