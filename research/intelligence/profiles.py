"""Market Behaviour Profile: one instrument's measured character.

Every number comes from the dataset named in the profile, with its sample
size. Hour, weekday and session differences are tested and corrected; a
session that looks different is a research dimension, not a profit claim.
The profile version is a hash of the dataset version, the code version and
this module's algorithm version, so a profile changes only when one of them
does.
"""

from __future__ import annotations

import hashlib
import time
from typing import Any

import numpy as np

from research.discovery import chart, stats
from research.discovery.bars import Bars, dataset_label
from research.discovery.features import atr, log_returns
from research.intelligence import regimes, sessions, structure

VERSION = "9.1"


def _anova(groups: dict[str, np.ndarray]) -> tuple[float, float]:
    """One-way F test across groups (each needs >= 10 values)."""
    gs = [g[np.isfinite(g)] for g in groups.values()]
    gs = [g for g in gs if len(g) >= 10]
    if len(gs) < 2:
        return float("nan"), 1.0
    allv = np.concatenate(gs)
    grand = allv.mean()
    ssb = sum(len(g) * (g.mean() - grand) ** 2 for g in gs)
    ssw = sum(((g - g.mean()) ** 2).sum() for g in gs)
    d1, d2 = len(gs) - 1, len(allv) - len(gs)
    if ssw <= 0 or d2 <= 0:
        return float("nan"), 1.0
    f = (ssb / d1) / (ssw / d2)
    return float(f), stats.f_sf(f, d1, d2)


def _group(values: np.ndarray, keys: np.ndarray) -> dict[str, dict[str, Any]]:
    out = {}
    for k in sorted({str(x) for x in keys}):
        v = values[(keys.astype(str) == k) & np.isfinite(values)]
        if len(v):
            out[k] = {
                "n": int(len(v)),
                "mean": float(v.mean()),
                "mean_abs": float(np.abs(v).mean()),
            }
    return out


def hurst_aggvar(r: np.ndarray) -> float | None:
    """Hurst exponent from the aggregated-variance method (0.5 = random walk)."""
    r = r[np.isfinite(r)]
    if len(r) < 500:
        return None
    ms, vs = [], []
    for m in (1, 2, 4, 8, 16, 32):
        k = len(r) // m
        if k < 20:
            break
        agg = r[: k * m].reshape(k, m).sum(axis=1)
        ms.append(np.log(m))
        vs.append(np.log(agg.var()))
    if len(ms) < 3:
        return None
    slope = np.polyfit(ms, vs, 1)[0]
    return float(slope / 2)


def build(
    bars: Bars,
    *,
    related: dict[str, Bars] | None = None,
    code_version: str = "unknown",
    horizon: int = 10,
) -> dict[str, Any]:
    n = len(bars)
    r = log_returns(bars.close)
    a = atr(bars)
    label = dataset_label(bars)
    natr = a / bars.close
    tests: list[tuple[str, float]] = []
    prof: dict[str, Any] = {
        "instrument": bars.instrument,
        "timeframe": bars.timeframe,
        "dataset": label,
        "series": bars.series,
        "sample": {
            "rows": n,
            "start": int(bars.t[0]) if n else None,
            "end": int(bars.t[-1]) if n else None,
        },
        "algorithm_version": VERSION,
        "code_version": code_version,
        "created_at": time.time(),
    }
    prof["volatility"] = {
        "atr14_median": float(np.nanmedian(a)),
        "natr14_percentiles": {str(q): float(np.nanpercentile(natr, q)) for q in (10, 50, 90)},
        "return_std": float(np.nanstd(r)),
    }
    # Day-level range from the FX trading day (17:00 New York roll).
    if bars.step < 86400:
        day = sessions.fx_day(bars.t)
        uniq, inv = np.unique(day, return_inverse=True)
        hi = np.full(len(uniq), -np.inf)
        lo = np.full(len(uniq), np.inf)
        np.maximum.at(hi, inv, bars.high)
        np.minimum.at(lo, inv, bars.low)
        dr = (hi - lo) / np.maximum(lo, 1e-12)
        prof["volatility"]["daily_range_pct_median"] = float(np.median(dr) * 100)
        hours = (bars.t // 3600) % 24
        absr = np.abs(r)
        prof["intraday"] = {"by_hour_utc": _group(r, hours)}
        f, p = _anova({str(h): absr[hours == h] for h in range(24)})
        prof["intraday"]["hour_abs_return_F"] = {"F": f, "p": p}
        tests.append(("hour_abs_return", p))
        f, p = _anova({str(h): r[hours == h] for h in range(24)})
        prof["intraday"]["hour_mean_return_F"] = {"F": f, "p": p}
        tests.append(("hour_mean_return", p))
        labels = sessions.session_labels(bars.t)
        prof["sessions"] = {"definition": sessions.DEFINITION, "by_session": _group(r, labels)}
        f, p = _anova({s: absr[labels == s] for s in sessions.LABELS})
        prof["sessions"]["abs_return_F"] = {"F": f, "p": p}
        tests.append(("session_abs_return", p))
        f, p = _anova({s: r[labels == s] for s in sessions.LABELS})
        prof["sessions"]["mean_return_F"] = {"F": f, "p": p}
        tests.append(("session_mean_return", p))
        # Share of each FX day's range made inside each session.
        share: dict[str, list[float]] = {s: [] for s in sessions.LABELS}
        for k in range(len(uniq)):
            rows = np.flatnonzero(inv == k)
            rng_day = hi[k] - lo[k]
            if len(rows) < 4 or rng_day <= 0:
                continue
            for s in sessions.LABELS:
                sr_ = rows[labels[rows] == s]
                if len(sr_):
                    share[s].append(float((bars.high[sr_].max() - bars.low[sr_].min()) / rng_day))
        prof["sessions"]["share_of_daily_range"] = {
            s: float(np.mean(v)) if v else None for s, v in share.items()
        }
        # First bar after the 17:00 New York roll.
        first = np.concatenate(([True], np.diff(day) != 0))
        prof["daily_open"] = {
            "n": int(first.sum()),
            "mean_abs_first_bar_return": float(np.nanmean(absr[first])),
        }
    dow = np.array([time.gmtime(int(t)).tm_wday for t in bars.t])
    prof["weekday"] = {"by_weekday_utc": _group(r, dow)}
    f, p = _anova({str(d): np.abs(r)[dow == d] for d in range(7)})
    prof["weekday"]["abs_return_F"] = {"F": f, "p": p}
    tests.append(("weekday_abs_return", p))
    vr, vz = regimes.variance_ratio(r, 5, min(1000, max(200, n // 2)))
    last_z = next((float(z) for z in vz[::-1] if np.isfinite(z)), None)
    ac = {}
    for lag in (1, 5, 20):
        x = r[np.isfinite(r)]
        if len(x) > lag + 30:
            rr = float(np.corrcoef(x[:-lag], x[lag:])[0, 1])
            ac[str(lag)] = {
                "autocorrelation": rr,
                "p": stats.normal_sf_two_sided(rr * np.sqrt(len(x))),
            }
            tests.append((f"autocorr_{lag}", ac[str(lag)]["p"]))
    prof["persistence"] = {
        "hurst_aggregated_variance": hurst_aggvar(r),
        "autocorrelation": ac,
        "variance_ratio_z_latest_window": last_z,
        "reading": "momentum"
        if last_z and last_z > 1.96
        else ("mean_reverting" if last_z and last_z < -1.96 else "no significant persistence"),
    }
    prof["breakouts"] = _breakouts(bars, a)
    highs, lows = chart.swings(bars, 5)
    ev, _ = chart.structure(bars, 5)
    prof["reversals"] = {
        "swings_per_100_bars": float((len(highs) + len(lows)) / max(n, 1) * 100),
        "choch_share_of_breaks": float(
            sum(e.name.startswith("choch") for e in ev)
            / max(1, sum(e.name.startswith(("choch", "bos")) for e in ev))
        ),
    }
    prof["gaps"] = _gaps(bars, a)
    if bars.spread is not None:
        sp = bars.spread
        prof["spread"] = {
            "median": float(np.median(sp)),
            "p95": float(np.percentile(sp, 95)),
            "median_atr_fraction": float(np.nanmedian(sp / a)),
        }
    else:
        prof["spread"] = {"available": False}
    prof["movement"] = {}
    for h in (1, 5, 20):
        if n > h:
            mv = np.abs(bars.close[h:] - bars.close[:-h])
            prof["movement"][str(h)] = {
                "median_price": float(np.median(mv)),
                "median_atr": float(np.nanmedian(mv / a[:-h])),
            }
    lg = structure.legs(bars, 5, structure.StructureParams())
    rets = [x["retracement_of_previous"] for x in lg if x["retracement_of_previous"]]
    prof["retracement"] = {
        "legs": len(lg),
        "median_leg_ratio": float(np.median(rets)) if rets else None,
        "impulse_share": float(np.mean([x["kind"] == "impulse" for x in lg])) if lg else None,
    }
    prof["excursions"] = _excursions(bars, a, horizon)
    res = regimes.classify(bars)
    prof["regimes"] = regimes.summary(res)
    tr = regimes.transitions(bars, res)
    prof["regimes"]["transitions_per_1000_bars"] = float(len(tr) / max(n, 1) * 1000)
    rng_atr = (bars.high - bars.low) / np.concatenate(([np.nan], a[:-1]))
    top = np.argsort(np.nan_to_num(rng_atr, nan=-1))[::-1][:10]
    prof["volatility_events"] = [
        {"index": int(i), "time": int(bars.t[i]), "range_atr": float(rng_atr[i])}
        for i in top
        if np.isfinite(rng_atr[i])
    ]
    if related:
        from research.intelligence import crossmarket

        prof["correlations"] = {}
        for sym, other in related.items():
            al = crossmarket.align(bars, other)
            if al["available"]:
                prof["correlations"][sym] = {
                    "rows": al["rows"],
                    "correlation": crossmarket.corr(al["ra"], al["rb"]),
                }
            else:
                prof["correlations"][sym] = {"available": False, "reason": al["reason"]}
    qs = stats.benjamini_hochberg([p for _, p in tests]) if tests else []
    prof["tests"] = [
        {"test": t, "p": p, "q": float(q), "significant": q < 0.05}
        for (t, p), q in zip(tests, qs, strict=True)
    ]
    prof["profile_version"] = hashlib.sha256(
        f"{label}|{code_version}|{VERSION}".encode()
    ).hexdigest()[:20]
    return prof


def _breakouts(bars: Bars, a: np.ndarray, n_break: int = 20, horizon: int = 10) -> dict[str, Any]:
    c, h, lo = bars.close, bars.high, bars.low
    held = rev = total = 0
    for i in range(n_break, len(c) - horizon):
        if not np.isfinite(a[i]) or a[i] <= 0:
            continue
        up = c[i] > h[i - n_break : i].max()
        dn = c[i] < lo[i - n_break : i].min()
        if not (up or dn):
            continue
        d = 1 if up else -1
        move = d * (c[i + horizon] - c[i]) / a[i]
        total += 1
        held += move >= 1
        rev += move <= -1
    return {
        "breakouts": total,
        "follow_through_rate": held / total if total else None,
        "reversal_rate": rev / total if total else None,
        "definition": (
            f"close beyond the {n_break}-bar extreme; >= 1 ATR further (or back) "
            f"after {horizon} bars"
        ),
    }


def _gaps(bars: Bars, a: np.ndarray, min_atr: float = 0.5, fill_within: int = 10) -> dict[str, Any]:
    prev = np.concatenate(([np.nan], bars.close[:-1]))
    pa = np.concatenate(([np.nan], a[:-1]))
    g = (bars.open - prev) / pa
    idx = np.flatnonzero(np.abs(np.nan_to_num(g)) >= min_atr)
    filled = 0
    for i in idx:
        seg = slice(i, min(len(bars), i + fill_within))
        filled += bool(
            (bars.low[seg] <= prev[i]).any() if g[i] > 0 else (bars.high[seg] >= prev[i]).any()
        )
    return {
        "gaps": int(len(idx)),
        "fill_rate": filled / len(idx) if len(idx) else None,
        "definition": (
            f"|open - previous close| >= {min_atr} ATR; filled if price trades back "
            f"within {fill_within} bars"
        ),
    }


def _excursions(bars: Bars, a: np.ndarray, horizon: int) -> dict[str, Any]:
    n = len(bars)
    if n <= horizon + 15:
        return {}
    w_hi = np.lib.stride_tricks.sliding_window_view(bars.high[1:], horizon)[: n - horizon - 1]
    w_lo = np.lib.stride_tricks.sliding_window_view(bars.low[1:], horizon)[: n - horizon - 1]
    entry = bars.close[: n - horizon - 1]
    unit = a[: n - horizon - 1]
    ok = np.isfinite(unit) & (unit > 0)
    mfe = (w_hi.max(axis=1) - entry)[ok] / unit[ok]
    mae = (entry - w_lo.min(axis=1))[ok] / unit[ok]
    return {
        "horizon": horizon,
        "long_mfe_atr_percentiles": {
            str(q): float(np.percentile(mfe, q)) for q in (25, 50, 75, 90)
        },
        "long_mae_atr_percentiles": {
            str(q): float(np.percentile(mae, q)) for q in (25, 50, 75, 90)
        },
        "note": "every bar as a hypothetical long entry; a short swaps the two",
    }
