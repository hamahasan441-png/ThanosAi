"""Causal market-state series for rule conditions (M24).

A rule condition ``{"series": name, "op": ">" | "<", "value": x}`` reads one
of these. Each value at bar ``i`` uses bars up to and including ``i`` only,
so a signal at the bar's close can use it (the fill is at a later quote or
bar). A truncation test checks this for every series.

* ``flow_imbalance``: net taker buying of the bar, ``(2·buy − volume) /
  volume``, from the exchange's taker-buy volume (Binance, M20). It is the
  quantity behind the M23 Kyle-λ finding; that finding is contemporaneous,
  so using it as a filter for the *next* bar is a new hypothesis that the
  Phase 08 ladder has to test, not something the finding showed.
* ``perm_entropy_240``: Bandt–Pompe permutation entropy (order 3) of the last
  240 log returns, normalised to [0, 1]. Low values mean ordinal structure
  (M21's entropy-deficit template measures the same thing on a whole split).
* ``dfa_alpha_512``: the DFA exponent of the last 512 log returns,
  recomputed every 24 bars and held until the next computation. Above 0.5 is
  persistent, below anti-persistent (M21).
"""

from __future__ import annotations

import math

import numpy as np

from research.discovery.bars import Bars

SERIES = ("flow_imbalance", "perm_entropy_240", "dfa_alpha_512")
PE_WINDOW, PE_ORDER = 240, 3
DFA_WINDOW, DFA_EVERY = 512, 24


class SeriesError(ValueError):
    pass


def log_returns(bars: Bars) -> np.ndarray:
    c = np.asarray(bars.close, dtype=float)
    r = np.full(c.shape, np.nan)
    with np.errstate(divide="ignore", invalid="ignore"):
        r[1:] = np.log(c[1:] / c[:-1])
    return r


def flow_imbalance(bars: Bars) -> np.ndarray:
    if bars.buy_volume is None:
        raise SeriesError("flow_imbalance needs taker-buy volume, which these bars do not "
                          "carry; only datasets whose provider publishes it (Binance) do")
    buy = np.asarray(bars.buy_volume, dtype=float)
    vol = np.asarray(bars.volume, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        out = (2.0 * buy - vol) / vol
    out[~(np.isfinite(buy) & (vol > 0))] = np.nan
    return out


def rolling_perm_entropy(r: np.ndarray, window: int = PE_WINDOW, order: int = PE_ORDER
                         ) -> np.ndarray:
    """Permutation entropy of each trailing window of ``window`` values.
    Ties keep their time order, as in :func:`research.infinity.physics.
    permutation_entropy`; patterns that touch a missing value are left out."""
    n = r.size
    out = np.full(n, np.nan)
    k = math.factorial(order)
    m = n - order + 1
    if m <= 0:
        return out
    idx = np.arange(order) + np.arange(m)[:, None]
    emb = r[idx]
    valid = np.isfinite(emb).all(axis=1)
    ranks = np.argsort(np.where(np.isfinite(emb), emb, 0.0), axis=1, kind="stable")
    code = (ranks * (order ** np.arange(order))).sum(axis=1)
    codes = np.unique(code[valid]) if valid.any() else np.array([], dtype=int)
    counts = np.zeros((m + 1, codes.size))
    for j, c in enumerate(codes):
        counts[1:, j] = np.cumsum((code == c) & valid)
    per = window - order + 1  # patterns that end inside the window
    for e in range(per, m + 1):  # patterns [e - per, e) end at bar e + order - 2
        cnt = counts[e] - counts[e - per]
        tot = cnt.sum()
        if tot < 10 * k:
            continue
        p = cnt[cnt > 0] / tot
        out[e + order - 2] = float(-(p * np.log(p)).sum() / math.log(k))
    return out


def rolling_dfa_alpha(r: np.ndarray, window: int = DFA_WINDOW, every: int = DFA_EVERY
                      ) -> np.ndarray:
    from research.infinity.physics import dfa  # lazily: discovery does not need Infinity

    n = r.size
    out = np.full(n, np.nan)
    # Computation points are fixed absolute indices, so truncating the data
    # never moves them: the value at bar j comes from the last point <= j.
    for i in range(window, n, every):
        alpha = dfa(r[i - window + 1: i + 1])["alpha"]
        out[i: i + every] = alpha
    return out


def values(name: str, bars: Bars) -> np.ndarray:
    if name == "flow_imbalance":
        return flow_imbalance(bars)
    if name == "perm_entropy_240":
        return rolling_perm_entropy(log_returns(bars))
    if name == "dfa_alpha_512":
        return rolling_dfa_alpha(log_returns(bars))
    raise SeriesError(f"unknown series {name}; known: {list(SERIES)}")
