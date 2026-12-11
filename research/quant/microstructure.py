"""Market microstructure measures from stored bars (M23).

Every measure here is computed from what the bars actually carry, and says
which input it used:

- signed order flow from the taker-buy volume a provider published
  (Binance kline field 9, M20). When a dataset has no taker flow, VPIN may
  fall back to bulk volume classification (Easley, Lopez de Prado and
  O'Hara 2012), and the result is labelled ``bvc_estimate``: an estimate
  from price changes, never an observation of who traded;
- Kyle's lambda (Kyle 1985): the slope of the bar's log return on its
  signed flow, with Newey-West (1987) standard errors, because both sides
  are autocorrelated. It is contemporaneous price impact, not a forecast;
- Amihud (2002) illiquidity: mean |return| per unit of traded quote
  volume. Only for bars whose volume is traded volume; a Dukascopy volume is
  a count of quotes, and Amihud is refused there;
- Roll (1984) and Corwin and Schultz (2012) spread estimators, read
  against the spread that Dukascopy tick data measured (ask minus bid,
  M19). Both estimators were designed for daily trade prices; the
  comparison says how far they are from the measured spread on these bars,
  and nothing here assumes they agree;
- VPIN (Easley, Lopez de Prado and O'Hara 2012) over equal-volume buckets.

Nothing here reads the knowledge store, calls a provider or trades.
numpy only (the phone has no scipy).
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from research.discovery.bars import Bars

VERSION = "microstructure-1"
MIN_ROWS = 200
TRADE_VOLUME_SOURCES = ("binance",)
QUOTE_COUNT_SOURCES = ("dukascopy_ticks",)


class MicrostructureError(ValueError):
    pass


def log_returns(close: np.ndarray) -> np.ndarray:
    c = np.asarray(close, dtype=float)
    r = np.full(c.shape, np.nan)
    with np.errstate(divide="ignore", invalid="ignore"):
        r[1:] = np.log(c[1:] / c[:-1])
    return r


def volume_kind(bars: Bars) -> str:
    """What a bar's ``volume`` counts for this source."""
    if bars.buy_volume is not None or bars.source in TRADE_VOLUME_SOURCES:
        return "traded_base_volume"
    if bars.source in QUOTE_COUNT_SOURCES:
        return "quote_count"
    return "unknown"


# ------------------------------------------------------------------ flow
def signed_flow(bars: Bars) -> dict[str, Any] | None:
    """Buyer- minus seller-initiated volume per bar, from the provider's
    taker-buy volume. None when the bars carry no taker flow."""
    if bars.buy_volume is None:
        return None
    v = np.asarray(bars.volume, dtype=float)
    b = np.asarray(bars.buy_volume, dtype=float)
    ok = np.isfinite(b) & np.isfinite(v) & (v > 0) & (b >= 0) & (b <= v * (1 + 1e-9))
    q = np.where(ok, 2.0 * b - v, np.nan)
    with np.errstate(divide="ignore", invalid="ignore"):
        imb = np.where(ok, q / v, np.nan)
    return {"signed": q, "imbalance": imb, "valid": ok, "source": "taker_buy_volume",
            "coverage": float(ok.mean()) if ok.size else 0.0}


def bvc_buy_fraction(r: np.ndarray, window: int = 50) -> np.ndarray:
    """Bulk volume classification: the buy fraction of a bar is
    Phi(r_t / sigma), sigma the standard deviation of the previous
    ``window`` returns (causal). An estimate from prices, not an observation."""
    r = np.asarray(r, dtype=float)
    out = np.full(r.shape, np.nan)
    for i in range(window, r.size):
        past = r[i - window:i]
        past = past[np.isfinite(past)]
        if past.size < window // 2 or not np.isfinite(r[i]):
            continue
        s = float(np.std(past, ddof=1))
        if s > 0:
            out[i] = 0.5 * (1.0 + math.erf(r[i] / (s * math.sqrt(2.0))))
    return out


# ------------------------------------------------------------------ Kyle
def newey_west_lags(n: int) -> int:
    return int(math.floor(4.0 * (n / 100.0) ** (2.0 / 9.0)))


def ols_hac(x: np.ndarray, y: np.ndarray, lags: int | None = None) -> dict[str, Any]:
    """y = a + b x by OLS with Newey-West (Bartlett) standard errors."""
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    ok = np.isfinite(x) & np.isfinite(y)
    x, y = x[ok], y[ok]
    n = x.size
    if n < 30 or not np.std(x) > 0:
        raise MicrostructureError("too few usable rows for a regression")
    X = np.column_stack([np.ones(n), x])
    xtx_inv = np.linalg.inv(X.T @ X)
    beta = xtx_inv @ X.T @ y
    e = y - X @ beta
    L = newey_west_lags(n) if lags is None else int(lags)
    u = X * e[:, None]
    S = u.T @ u
    for k in range(1, min(L, n - 1) + 1):
        w = 1.0 - k / (L + 1.0)
        g = u[k:].T @ u[:-k]
        S += w * (g + g.T)
    cov = xtx_inv @ S @ xtx_inv
    se = np.sqrt(np.maximum(np.diag(cov), 0.0))
    ss_tot = float(np.sum((y - y.mean()) ** 2))
    t = beta / np.where(se > 0, se, np.nan)
    return {"intercept": float(beta[0]), "slope": float(beta[1]),
            "se_intercept": float(se[0]), "se_slope": float(se[1]),
            "t_slope": float(t[1]), "p_slope": float(math.erfc(abs(t[1]) / math.sqrt(2.0)))
            if np.isfinite(t[1]) else 1.0,
            "r2": 1.0 - float(np.sum(e ** 2)) / ss_tot if ss_tot > 0 else float("nan"),
            "rows": int(n), "hac_lags": L}


def kyle_lambda(bars: Bars) -> dict[str, Any]:
    """Log return on signed flow in units of the median bar volume, so lambda
    reads as the log return per median-bar's worth of net buying."""
    f = signed_flow(bars)
    if f is None:
        return {"available": False, "reason": "these bars carry no taker-buy volume"}
    v = np.asarray(bars.volume, dtype=float)
    scale = float(np.nanmedian(v[f["valid"]])) if f["valid"].any() else float("nan")
    if not scale > 0:
        return {"available": False, "reason": "no bar has positive volume"}
    r = log_returns(bars.close)
    try:
        fit = ols_hac(f["signed"] / scale, r)
    except MicrostructureError as exc:
        return {"available": False, "reason": str(exc)}
    return {"available": True, "flow_source": f["source"], "flow_unit": "median bar volume",
            "median_bar_volume": scale, "lambda": fit["slope"],
            "lambda_per_base_unit": fit["slope"] / scale, **fit,
            "reading": "contemporaneous price impact of net taker buying; it explains the "
                       "same bar's return and forecasts nothing"}


# ------------------------------------------------------------------ Amihud
def amihud(bars: Bars) -> dict[str, Any]:
    kind = volume_kind(bars)
    if kind != "traded_base_volume":
        return {"available": False, "volume_kind": kind,
                "reason": "Amihud needs traded volume; this source's volume is "
                          + ("a count of quotes" if kind == "quote_count" else "not known")}
    r = log_returns(bars.close)
    dv = np.asarray(bars.close, dtype=float) * np.asarray(bars.volume, dtype=float)
    ok = np.isfinite(r) & (dv > 0)
    if ok.sum() < MIN_ROWS // 2:
        return {"available": False, "volume_kind": kind, "reason": "too few bars with volume"}
    ratio = np.abs(r[ok]) / dv[ok]
    return {"available": True, "volume_kind": kind, "illiq": float(ratio.mean()),
            "illiq_per_million": float(ratio.mean() * 1e6), "rows": int(ok.sum()),
            "unit": "|log return| per unit of quote-currency volume"}


# ------------------------------------------------------------------ spreads
def roll_spread(close: np.ndarray) -> float:
    """Roll (1984) relative spread 2 sqrt(-cov(r_t, r_{t-1})); NaN when the
    autocovariance is not negative (the estimator is then undefined)."""
    r = log_returns(close)
    a, b = r[1:-1], r[2:]
    ok = np.isfinite(a) & np.isfinite(b)
    if ok.sum() < 30:
        return float("nan")
    c = float(np.cov(a[ok], b[ok])[0, 1])
    return 2.0 * math.sqrt(-c) if c < 0 else float("nan")


def corwin_schultz(high: np.ndarray, low: np.ndarray) -> np.ndarray:
    """Corwin and Schultz (2012) two-bar relative spread estimates; negative
    estimates are set to zero, as the paper recommends."""
    h = np.asarray(high, dtype=float)
    lo = np.asarray(low, dtype=float)
    out = np.full(h.shape, np.nan)
    if h.size < 2:
        return out
    with np.errstate(divide="ignore", invalid="ignore"):
        hl = np.log(h / lo) ** 2
        beta = hl[:-1] + hl[1:]
        gamma = np.log(np.maximum(h[:-1], h[1:]) / np.minimum(lo[:-1], lo[1:])) ** 2
        k = 3.0 - 2.0 * math.sqrt(2.0)
        alpha = (np.sqrt(2.0 * beta) - np.sqrt(beta)) / k - np.sqrt(gamma / k)
        s = 2.0 * (np.exp(alpha) - 1.0) / (1.0 + np.exp(alpha))
    s = np.where(np.isfinite(s), np.maximum(s, 0.0), np.nan)
    out[1:] = s
    return out


def measured_relative_spread(bars: Bars) -> np.ndarray | None:
    if bars.spread is None:
        return None
    c = np.asarray(bars.close, dtype=float)
    sp = np.asarray(bars.spread, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where((c > 0) & np.isfinite(sp) & (sp >= 0), sp / c, np.nan)


def _corr(a: np.ndarray, b: np.ndarray) -> float | None:
    ok = np.isfinite(a) & np.isfinite(b)
    if ok.sum() < 3 or not (np.std(a[ok]) > 0 and np.std(b[ok]) > 0):
        return None
    return float(np.corrcoef(a[ok], b[ok])[0, 1])


def spread_validation(bars: Bars, window: int = 1440) -> dict[str, Any]:
    """Roll and Corwin-Schultz against the measured spread, per window of
    ``window`` bars (a day of minute bars by default) and overall."""
    measured = measured_relative_spread(bars)
    cs = corwin_schultz(bars.high, bars.low)
    out: dict[str, Any] = {"window_bars": window, "measured_available": measured is not None,
                           "corwin_schultz_mean": float(np.nanmean(cs))
                           if np.isfinite(cs).any() else None,
                           "roll": roll_spread(bars.close)}
    if not math.isfinite(out["roll"]):
        out["roll"] = None
        out["roll_note"] = "undefined: the return autocovariance is not negative"
    if measured is None:
        out["note"] = ("these bars carry no measured spread, so the estimators cannot be "
                       "checked here")
        return out
    out["measured_mean"] = float(np.nanmean(measured))
    out["measured_median"] = float(np.nanmedian(measured))
    rows = []
    for s in range(0, len(bars) - window + 1, window):
        e = s + window
        m = measured[s:e]
        rows.append({"start": int(bars.t[s]), "measured": float(np.nanmean(m))
                     if np.isfinite(m).any() else None,
                     "roll": (lambda v: v if math.isfinite(v) else None)(
                         roll_spread(bars.close[s:e])),
                     "corwin_schultz": float(np.nanmean(cs[s + 1:e]))
                     if np.isfinite(cs[s + 1:e]).any() else None})
    out["windows"] = len(rows)
    meas = np.array([r["measured"] if r["measured"] is not None else np.nan for r in rows])
    for name in ("roll", "corwin_schultz"):
        est = np.array([r[name] if r[name] is not None else np.nan for r in rows])
        defined = np.isfinite(est) & np.isfinite(meas)
        ratio = est[defined] / meas[defined] if defined.any() else np.array([])
        out[name + "_vs_measured"] = {
            "defined_windows": int(defined.sum()),
            "undefined_windows": int(len(rows) - defined.sum()),
            "median_ratio": float(np.median(ratio)) if ratio.size else None,
            "correlation": _corr(est, meas),
        }
    out["per_window"] = rows[:400]
    return out


# ------------------------------------------------------------------ VPIN
def vpin(buy: np.ndarray, volume: np.ndarray, t: np.ndarray, *, buckets_per_day: int = 50,
         window: int = 50, bucket_volume: float | None = None) -> dict[str, Any]:
    """VPIN over equal-volume buckets. A bar's volume is split across bucket
    boundaries pro rata, keeping its buy fraction. VPIN at a bucket is the
    mean of |V_buy - V_sell| / V over the last ``window`` buckets."""
    v = np.asarray(volume, dtype=float)
    b = np.asarray(buy, dtype=float)
    ts = np.asarray(t, dtype=np.int64)
    ok = np.isfinite(v) & np.isfinite(b) & (v > 0)
    v, b, ts = v[ok], np.clip(b[ok], 0.0, v[ok]), ts[ok]
    if v.size < MIN_ROWS:
        raise MicrostructureError("too few bars with volume for VPIN")
    if bucket_volume is None:
        days = max((int(ts[-1]) - int(ts[0])) / 86400.0, 1.0 / 24)
        bucket_volume = float(v.sum()) / (days * buckets_per_day)
    V = float(bucket_volume)
    if not V > 0:
        raise MicrostructureError("bucket volume must be positive")
    imbal, ends = [], []
    fill, bsum = 0.0, 0.0
    for vi, bi, ti in zip(v, b, ts, strict=True):
        frac = bi / vi
        left = vi
        while left > 0:
            take = min(left, V - fill)
            fill += take
            bsum += take * frac
            left -= take
            if fill >= V * (1 - 1e-12):
                imbal.append(abs(2.0 * bsum - fill) / fill)
                ends.append(int(ti))
                fill, bsum = 0.0, 0.0
    oi = np.asarray(imbal)
    if oi.size < window:
        raise MicrostructureError(f"only {oi.size} buckets; VPIN needs {window}")
    c = np.cumsum(np.insert(oi, 0, 0.0))
    series = (c[window:] - c[:-window]) / window
    return {"bucket_volume": V, "buckets": int(oi.size), "window": window,
            "vpin": series.tolist(), "t": ends[window - 1:],
            "mean": float(series.mean()), "last": float(series[-1]),
            "p95": float(np.quantile(series, 0.95))}


# ------------------------------------------------------------------ report
def analyze(bars: Bars, *, spread_window: int | None = None) -> dict[str, Any]:
    """Everything above that these bars can support, each item with the input
    it used or the reason it was not computed."""
    if len(bars) < MIN_ROWS:
        raise MicrostructureError(f"needs at least {MIN_ROWS} bars")
    r = log_returns(bars.close)
    flow = signed_flow(bars)
    out: dict[str, Any] = {
        "version": VERSION, "instrument": bars.instrument, "timeframe": bars.timeframe,
        "source": bars.source, "rows": len(bars), "start": int(bars.t[0]),
        "end": int(bars.t[-1]), "volume_kind": volume_kind(bars), "data_hash": bars.content_hash(),
    }
    if flow is not None:
        imb = flow["imbalance"]
        out["flow"] = {"source": flow["source"], "coverage": flow["coverage"],
                       "mean_imbalance": float(np.nanmean(imb)),
                       "imbalance_autocorr_1": _corr(imb[:-1], imb[1:]),
                       "return_imbalance_corr": _corr(r, imb)}
    else:
        out["flow"] = {"source": None,
                       "reason": "no taker-buy volume in these bars; signed flow is not observed"}
    out["kyle"] = kyle_lambda(bars)
    out["amihud"] = amihud(bars)
    sw = spread_window or (1440 if bars.timeframe.upper() == "M1" else 30)
    out["spreads"] = spread_validation(bars, window=sw) if len(bars) >= 2 * sw else {
        "window_bars": sw, "note": f"fewer than {2 * sw} bars; no windowed comparison",
        "corwin_schultz_mean": float(np.nanmean(corwin_schultz(bars.high, bars.low))),
        "roll": None if not math.isfinite(rv := roll_spread(bars.close)) else rv,
        "measured_available": bars.spread is not None}
    try:
        if flow is not None and volume_kind(bars) == "traded_base_volume":
            vp = vpin(np.where(flow["valid"], bars.buy_volume, np.nan), bars.volume, bars.t)
            vp["classification"] = "taker_buy_volume"
        elif volume_kind(bars) == "traded_base_volume":
            frac = bvc_buy_fraction(r)
            vp = vpin(frac * np.asarray(bars.volume, dtype=float), bars.volume, bars.t)
            vp["classification"] = "bvc_estimate"
        else:
            vp = None
            out["vpin"] = {"available": False,
                           "reason": "VPIN needs traded volume; this source's volume is "
                                     + ("a count of quotes" if volume_kind(bars) == "quote_count"
                                        else "not known")}
        if vp is not None:
            out["vpin"] = {"available": True, **{k: vp[k] for k in (
                "classification", "bucket_volume", "buckets", "window", "mean", "last", "p95")},
                "series": _thin(vp["t"], vp["vpin"], 500)}
    except MicrostructureError as exc:
        out["vpin"] = {"available": False, "reason": str(exc)}
    out["limitations"] = [
        "taker-buy volume is the exchange's own classification of each trade's aggressor",
        "Kyle's lambda here is contemporaneous impact within a bar, not a forecast",
        "Roll and Corwin-Schultz were built for daily trade prices; on bid-side minute bars "
        "they measure bid-price noise as well as the spread",
        "Dukascopy volume counts quotes, not trades: Amihud and VPIN are refused there",
    ]
    return out


def _thin(t: list[int], v: list[float], k: int) -> dict[str, list[Any]]:
    if len(v) <= k:
        return {"t": list(t), "value": [float(x) for x in v]}
    idx = np.linspace(0, len(v) - 1, k).astype(int)
    return {"t": [int(t[i]) for i in idx], "value": [float(v[i]) for i in idx]}
