"""Cross-market intelligence on time-aligned bars.

Two instruments are compared only on timestamps both have (an inner join);
the report says how many bars each side lost. A lead-lag relation uses
only past values of the leader to explain the follower, is selected on the
first 70% and must hold on the last 30%. Nothing here is labelled causal;
the strongest label is ``predictive_lead_lag``.
"""

from __future__ import annotations

import time
from typing import Any

import numpy as np

from research.discovery import causal, stats
from research.discovery.bars import Bars, dataset_label
from research.discovery.features import rolling_std

VERSION = "9.1"
MIN_OVERLAP = 300
MIN_MATERIAL_R = 0.1


def align(a: Bars, b: Bars, min_overlap: int = MIN_OVERLAP) -> dict[str, Any]:
    if a.timeframe != b.timeframe:
        return {"available": False, "reason": f"timeframes differ ({a.timeframe} vs {b.timeframe})"}
    t, ia, ib = np.intersect1d(a.t, b.t, return_indices=True)
    if len(t) < min_overlap:
        return {
            "available": False,
            "reason": f"only {len(t)} shared timestamps; need {min_overlap}",
        }
    ca, cb = a.close[ia], b.close[ib]
    ra = np.concatenate(([np.nan], np.diff(np.log(ca))))
    rb = np.concatenate(([np.nan], np.diff(np.log(cb))))
    # A return across a gap in the shared index spans unequal intervals.
    gap = np.concatenate(([True], np.diff(t) != a.step))
    ra[gap], rb[gap] = np.nan, np.nan
    return {
        "available": True,
        "t": t,
        "ia": ia,
        "ib": ib,
        "ra": ra,
        "rb": rb,
        "rows": int(len(t)),
        "dropped_a": int(len(a) - len(t)),
        "dropped_b": int(len(b) - len(t)),
        "close_a": ca,
        "close_b": cb,
    }


def corr(x: np.ndarray, y: np.ndarray) -> dict[str, Any]:
    ok = np.isfinite(x) & np.isfinite(y)
    n = int(ok.sum())
    if n < 30:
        return {"n": n, "r": None}
    r = float(np.corrcoef(x[ok], y[ok])[0, 1])
    z = np.arctanh(np.clip(r, -0.999999, 0.999999))
    se = 1 / np.sqrt(n - 3)
    return {
        "n": n,
        "r": r,
        "ci95": [float(np.tanh(z - 1.96 * se)), float(np.tanh(z + 1.96 * se))],
        "p": stats.normal_sf_two_sided(z / se),
    }


def rolling_corr(x: np.ndarray, y: np.ndarray, window: int = 100) -> np.ndarray:
    out = np.full(len(x), np.nan)
    for i in range(window, len(x) + 1):
        xs, ys = x[i - window : i], y[i - window : i]
        ok = np.isfinite(xs) & np.isfinite(ys)
        if ok.sum() >= window * 0.8 and xs[ok].std() > 0 and ys[ok].std() > 0:
            out[i - 1] = np.corrcoef(xs[ok], ys[ok])[0, 1]
    return out


def lead_lag(
    ra: np.ndarray, rb: np.ndarray, max_lag: int = 5, alpha: float = 0.05, train_frac: float = 0.7
) -> dict[str, Any]:
    """corr(a[t-k], b[t]) for k = 1..max_lag (a leads) and corr(b[t-k], a[t])
    (b leads). Selected on the first ``train_frac``, confirmed after it."""
    n = len(ra)
    cut = int(n * train_frac)
    rows = []
    for leader, x, y in (("a", ra, rb), ("b", rb, ra)):
        for k in range(1, max_lag + 1):
            c_tr = corr(x[: cut - k], y[k:cut])
            c_te = corr(x[cut - k : n - k], y[cut:])
            rows.append({"leader": leader, "lag": k, "train": c_tr, "test": c_te})
    ps = [r["train"].get("p", 1.0) if r["train"]["r"] is not None else 1.0 for r in rows]
    qs = stats.benjamini_hochberg(ps)
    for r, q in zip(rows, qs, strict=True):
        r["train_q"] = float(q)
        tr, te = r["train"], r["test"]
        r["confirmed"] = bool(
            q < alpha
            and te["r"] is not None
            and tr["r"] is not None
            and np.sign(te["r"]) == np.sign(tr["r"])
            and te.get("p", 1) < alpha
        )
    granger = {}
    ok = np.isfinite(ra) & np.isfinite(rb)
    if ok.sum() > 100:
        f1, p1 = causal.granger(ra[ok], rb[ok], max_lag)
        f2, p2 = causal.granger(rb[ok], ra[ok], max_lag)
        q1, q2 = stats.benjamini_hochberg([p1, p2])
        granger = {"a_to_b": {"F": f1, "p": p1, "q": q1}, "b_to_a": {"F": f2, "p": p2, "q": q2}}
    best = [r for r in rows if r["confirmed"]]
    return {
        "lags": rows,
        "granger": granger,
        "confirmed": best,
        "claim": "predictive_lead_lag" if best else "none",
        "note": "uses only past values of the leader; selected on the first "
        f"{int(train_frac * 100)}% and confirmed on the rest; not a causal claim",
    }


def divergences(al: dict[str, Any], lookback: int = 20, horizon: int = 10) -> dict[str, Any]:
    """One instrument closes at a new ``lookback`` high while the other does
    not (or the mirror for lows). Outcome: the laggard's relative return
    over ``horizon`` bars from the event close."""
    ca, cb = al["close_a"], al["close_b"]
    events = []
    for i in range(lookback, len(ca) - horizon):
        a_hi = ca[i] > ca[i - lookback : i].max()
        b_hi = cb[i] > cb[i - lookback : i].max()
        a_lo = ca[i] < ca[i - lookback : i].min()
        b_lo = cb[i] < cb[i - lookback : i].min()
        if a_hi != b_hi or a_lo != b_lo:
            leader_up = (a_hi and not b_hi) or (b_lo and not a_lo)
            rel = np.log(ca[i + horizon] / ca[i]) - np.log(cb[i + horizon] / cb[i])
            events.append(
                {
                    "index": i,
                    "time": int(al["t"][i]),
                    "a_leads_up": bool(leader_up),
                    "relative_return": float(rel),
                }
            )
    vals = np.array([e["relative_return"] * (1 if e["a_leads_up"] else -1) for e in events])
    t, p = stats.one_sample_t(vals) if len(vals) >= 10 else (float("nan"), 1.0)
    return {
        "count": len(events),
        "mean_leader_outperformance": float(vals.mean()) if len(vals) else None,
        "t": t,
        "p": p,
        "events": events[-50:],
    }


def breakdowns(
    rc: np.ndarray, t: np.ndarray, drop: float = 0.4, trail: int = 500
) -> list[dict[str, Any]]:
    """Rolling correlation falls ``drop`` below its trailing median; known
    at the end of the window that produced it."""
    out = []
    armed = True
    for i in range(trail, len(rc)):
        hist = rc[i - trail : i]
        hist = hist[np.isfinite(hist)]
        if len(hist) < 50 or not np.isfinite(rc[i]):
            continue
        med = float(np.median(hist))
        if armed and rc[i] < med - drop:
            out.append(
                {"index": i, "time": int(t[i]), "correlation": float(rc[i]), "trailing_median": med}
            )
            armed = False
        elif rc[i] >= med - drop / 2:
            armed = True
    return out


def anomalies(
    ra: np.ndarray, rb: np.ndarray, t: np.ndarray, z: float = 5.0
) -> list[dict[str, Any]]:
    """Bars where b's return departs from what a's return implies (OLS beta
    fitted on the first half) by more than ``z`` robust sigma."""
    ok = np.isfinite(ra) & np.isfinite(rb)
    half = np.flatnonzero(ok)[: ok.sum() // 2]
    if len(half) < 100 or ra[half].var() == 0:
        return []
    beta = float(np.cov(ra[half], rb[half])[0, 1] / ra[half].var())
    resid = rb - beta * ra
    mad = float(np.nanmedian(np.abs(resid[half] - np.nanmedian(resid[half])))) * 1.4826 or 1e-12
    idx = np.flatnonzero(np.abs(np.nan_to_num(resid)) > z * mad)
    return [
        {"index": int(i), "time": int(t[i]), "residual_sigma": float(resid[i] / mad)}
        for i in idx[:100]
    ]


def study(
    a: Bars, b: Bars, *, window: int = 100, max_lag: int = 5, revalidate_days: int = 90
) -> dict[str, Any]:
    al = align(a, b)
    head = {
        "a": a.instrument,
        "b": b.instrument,
        "timeframe": a.timeframe,
        "datasets": [dataset_label(a), dataset_label(b)],
        "algorithm_version": VERSION,
    }
    if not al["available"]:
        return {**head, "available": False, "reason": al["reason"]}
    ra, rb, t = al["ra"], al["rb"], al["t"]
    rc = rolling_corr(ra, rb, window)
    full = corr(ra, rb)
    signs = np.sign(rc[np.isfinite(rc)])
    stability = (
        float(np.mean(signs == np.sign(full["r"] or 0))) if len(signs) and full["r"] else None
    )
    vol = rolling_std(ra, 20)
    vt = np.nanpercentile(vol, [33.3, 66.7]) if np.isfinite(vol).any() else [np.nan, np.nan]
    cond = {
        "low_volatility_a": corr(ra[vol < vt[0]], rb[vol < vt[0]]),
        "high_volatility_a": corr(ra[vol > vt[1]], rb[vol > vt[1]]),
    }
    ll = lead_lag(ra, rb, max_lag)
    rel = np.log(al["close_a"] / al["close_b"])
    rs_slope = float(np.polyfit(np.arange(len(rel)), rel, 1)[0] * len(rel))
    bd = breakdowns(rc, t)
    out = {
        **head,
        "available": True,
        "rows": al["rows"],
        "dropped": {"a": al["dropped_a"], "b": al["dropped_b"]},
        "period": {"start": int(t[0]), "end": int(t[-1])},
        "correlation": full,
        "rolling": {
            "window": window,
            "mean": float(np.nanmean(rc)),
            "std": float(np.nanstd(rc)),
            "sign_stability": stability,
        },
        "conditional": cond,
        "regime_dependent": bool(
            cond["low_volatility_a"]["r"] is not None
            and cond["high_volatility_a"]["r"] is not None
            and abs(cond["low_volatility_a"]["r"] - cond["high_volatility_a"]["r"]) > 0.2
        ),
        "lead_lag": ll,
        "relative_strength": {
            "log_ratio_change": rs_slope,
            "stronger": a.instrument if rs_slope > 0 else b.instrument,
        },
        "divergences": divergences(al),
        "correlation_breakdowns": bd,
        "anomalies": anomalies(ra, rb, t),
        "revalidate_after": int(t[-1]) + revalidate_days * 86400,
        "series": "synthetic" if "synthetic" in (a.series, b.series) else "historical",
        "computed_at": time.time(),
    }
    # A tiny r is "significant" on thousands of bars; require a material size too.
    material = (
        full["r"] is not None and abs(full["r"]) >= MIN_MATERIAL_R and full.get("p", 1) < 0.01
    )
    rel_type = (
        "predictive_lead_lag"
        if ll["claim"] != "none"
        else ("contemporaneous_correlation" if material else "no_relationship_detected")
    )
    out["relationship"] = rel_type
    out["causality"] = "not established: correlation and lead-lag are associations"
    return out


def edge_status(
    edge: dict[str, Any], latest_data_end: dict[str, int], now: float | None = None
) -> str:
    """current, or needs_revalidation when newer data exists or it expired."""
    now = time.time() if now is None else now
    end = edge["period"]["end"]
    if any(latest_data_end.get(sym, 0) > end for sym in (edge["a"], edge["b"])):
        return "needs_revalidation"
    if now > edge.get("revalidate_after", now + 1) and edge.get("series") != "synthetic":
        return "needs_revalidation"
    return "current"
