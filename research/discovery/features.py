"""Causal features: the value at index i uses bars 0..i only.

``data_quality.check_lookahead`` verifies that property by recomputing each
feature on truncated history.
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np

from research.discovery.bars import Bars


def ema(x: np.ndarray, span: int) -> np.ndarray:
    alpha = 2.0 / (span + 1.0)
    out = np.empty(len(x))
    acc = np.nan
    for i, v in enumerate(x):
        acc = v if np.isnan(acc) else alpha * v + (1 - alpha) * acc
        out[i] = acc
    return out


def sma(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full(len(x), np.nan)
    if len(x) >= n:
        c = np.cumsum(np.insert(x, 0, 0.0))
        out[n - 1 :] = (c[n:] - c[:-n]) / n
    return out


def rolling_std(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full(len(x), np.nan)
    if len(x) >= n:
        windows = np.lib.stride_tricks.sliding_window_view(x, n)
        out[n - 1 :] = windows.std(axis=1, ddof=1)
    return out


def true_range(bars: Bars) -> np.ndarray:
    prev = np.concatenate(([bars.close[0]], bars.close[:-1]))
    return np.maximum.reduce(
        [bars.high - bars.low, np.abs(bars.high - prev), np.abs(bars.low - prev)]
    )


def atr(bars: Bars, n: int = 14) -> np.ndarray:
    """Wilder ATR. NaN until n bars exist."""
    tr = true_range(bars)
    out = np.full(len(tr), np.nan)
    if len(tr) < n:
        return out
    out[n - 1] = tr[:n].mean()
    for i in range(n, len(tr)):
        out[i] = (out[i - 1] * (n - 1) + tr[i]) / n
    return out


def rsi(close: np.ndarray, n: int = 14) -> np.ndarray:
    out = np.full(len(close), np.nan)
    if len(close) <= n:
        return out
    delta = np.diff(close)
    gain = np.maximum(delta, 0)
    loss = np.maximum(-delta, 0)
    ag, al = gain[:n].mean(), loss[:n].mean()
    for i in range(n, len(close)):
        if i > n:
            ag = (ag * (n - 1) + gain[i - 1]) / n
            al = (al * (n - 1) + loss[i - 1]) / n
        out[i] = 100.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al)
    return out


def log_returns(close: np.ndarray) -> np.ndarray:
    out = np.full(len(close), np.nan)
    out[1:] = np.diff(np.log(close))
    return out


def macd(
    close: np.ndarray, fast: int = 12, slow: int = 26, signal: int = 9
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """MACD line, signal line and histogram. Causal: value i uses 0..i."""
    line = ema(close, fast) - ema(close, slow)
    sig = ema(line, signal)
    return line, sig, line - sig


def bollinger(
    close: np.ndarray, n: int = 20, k: float = 2.0
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Middle, upper and lower Bollinger bands (rolling mean +/- k std)."""
    mid = sma(close, n)
    sd = rolling_std(close, n)
    return mid, mid + k * sd, mid - k * sd


def roc(close: np.ndarray, n: int = 10) -> np.ndarray:
    """Rate of change in percent over n bars: close[i]/close[i-n] - 1."""
    out = np.full(len(close), np.nan)
    if len(close) > n:
        with np.errstate(divide="ignore", invalid="ignore"):
            out[n:] = (close[n:] / close[:-n] - 1.0) * 100.0
    return out


def obv(bars: Bars) -> np.ndarray:
    """On-balance volume: cumulative signed volume from bar 0."""
    out = np.zeros(len(bars))
    for i in range(1, len(bars)):
        step = 0.0
        if bars.close[i] > bars.close[i - 1]:
            step = bars.volume[i]
        elif bars.close[i] < bars.close[i - 1]:
            step = -bars.volume[i]
        out[i] = out[i - 1] + step if np.isfinite(step) else out[i - 1]
    return out


def vwap(bars: Bars) -> np.ndarray:
    """Session-anchored VWAP (UTC day reset); NaN until the day has volume."""
    typical = (bars.high + bars.low + bars.close) / 3.0
    days = bars.t // 86400
    out = np.full(len(bars), np.nan)
    num = 0.0
    den = 0.0
    day = None
    for i in range(len(bars)):
        if days[i] != day:
            day = days[i]
            num = 0.0
            den = 0.0
        v = float(bars.volume[i])
        if np.isfinite(v) and v > 0 and np.isfinite(typical[i]):
            num += float(typical[i]) * v
            den += v
        if den > 0:
            out[i] = num / den
    return out


def _bb_width(bars: Bars) -> np.ndarray:
    mid, upper, lower = bollinger(bars.close)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(mid > 0, (upper - lower) / mid, np.nan)


def _bb_pctb(bars: Bars) -> np.ndarray:
    _, upper, lower = bollinger(bars.close)
    width = upper - lower
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(width > 0, (bars.close - lower) / width, np.nan)


def _vwap_dev(bars: Bars) -> np.ndarray:
    v = vwap(bars)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(v > 0, bars.close / v - 1.0, np.nan)


def efficiency_ratio(close: np.ndarray, n: int = 20) -> np.ndarray:
    """Kaufman: |net move| / path length over n bars, in [0, 1]."""
    out = np.full(len(close), np.nan)
    if len(close) <= n:
        return out
    path = np.abs(np.diff(close))
    c = np.cumsum(np.insert(path, 0, 0.0))
    for i in range(n, len(close)):
        length = c[i] - c[i - n]
        out[i] = 0.0 if length == 0 else abs(close[i] - close[i - n]) / length
    return out


def zscore(x: np.ndarray, n: int) -> np.ndarray:
    mean = sma(x, n)
    sd = rolling_std(x, n)
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(sd > 0, (x - mean) / sd, np.nan)


def forward_return(close: np.ndarray, horizon: int) -> np.ndarray:
    """Label only: close[i+h]/close[i]-1. Never used as a feature."""
    out = np.full(len(close), np.nan)
    if len(close) > horizon:
        out[:-horizon] = close[horizon:] / close[:-horizon] - 1.0
    return out


FEATURES: dict[str, Callable[[Bars], np.ndarray]] = {
    "close": lambda b: b.close,
    "ret1": lambda b: log_returns(b.close),
    "ret5": lambda b: (
        np.concatenate((np.full(5, np.nan), np.log(b.close[5:] / b.close[:-5])))
        if len(b) > 5
        else np.full(len(b), np.nan)
    ),
    "rsi14": lambda b: rsi(b.close, 14),
    "atr14": lambda b: atr(b, 14),
    "natr14": lambda b: atr(b, 14) / b.close,
    "ema20": lambda b: ema(b.close, 20),
    "ema50": lambda b: ema(b.close, 50),
    "ema200": lambda b: ema(b.close, 200),
    "vol20": lambda b: rolling_std(log_returns(b.close), 20),
    "er20": lambda b: efficiency_ratio(b.close, 20),
    "z20": lambda b: zscore(b.close, 20),
    "volume_z20": lambda b: zscore(b.volume, 20),
    "macd_hist": lambda b: macd(b.close)[2],
    "bb_width": _bb_width,
    "bb_pctb": _bb_pctb,
    "vwap_dev": _vwap_dev,
    "obv_z20": lambda b: zscore(obv(b), 20),
    "roc10": lambda b: roc(b.close, 10),
    "range_atr": lambda b: (b.high - b.low) / atr(b, 14),
    "body_ratio": lambda b: np.where(
        b.high > b.low, np.abs(b.close - b.open) / np.where(b.high > b.low, b.high - b.low, 1), 0.0
    ),
    "hour": lambda b: ((b.t // 3600) % 24).astype(float),
}


def compute(bars: Bars, names: list[str] | None = None) -> dict[str, np.ndarray]:
    names = names or list(FEATURES)
    unknown = [n for n in names if n not in FEATURES]
    if unknown:
        raise KeyError(f"unknown features: {unknown}")
    return {n: FEATURES[n](bars) for n in names}
