"""Structured observations for the Phase 08 causal layer.

Chart events become signed indicator series at their confirmation bar and
are passed with a few baseline features to ``research.discovery.causal``.
``incremental`` asks the narrower question the research needs: does an
event add information about the forward move beyond known variables
(nested OLS F-test), and does the answer hold across horizons?
"""

from __future__ import annotations

from typing import Any

import numpy as np

from research.discovery import causal, stats
from research.discovery.bars import Bars
from research.discovery.evidence import forward_atr_returns
from research.discovery.features import compute, log_returns
from research.intelligence.events import EventRecord, by_name

BASELINE = ["ret5", "rsi14", "natr14", "er20"]


def indicators(
    bars: Bars, events: list[EventRecord], min_count: int = 30, limit: int = 8
) -> dict[str, np.ndarray]:
    groups = sorted(by_name(events).items(), key=lambda kv: -len(kv[1]))
    out = {}
    for name, group in groups:
        if len(group) < min_count:
            continue
        x = np.zeros(len(bars))
        for e in group:
            x[e.confirm] = e.direction or 1
        out[f"evt_{name}"] = x
        if len(out) >= limit:
            break
    return out


def causal_frame(
    bars: Bars, events: list[EventRecord], regimes: np.ndarray | None = None, max_lag: int = 3
) -> dict[str, Any]:
    data = {
        "ret": log_returns(bars.close),
        **{k: v for k, v in compute(bars, ["natr14", "er20"]).items()},
    }
    data.update(indicators(bars, events))
    res = causal.analyze(data, target="ret", max_lag=max_lag, regimes=regimes)
    res["note"] = (
        "event indicators are +/-1 at the confirmation bar; claims stop at causal_candidate"
    )
    return res


def _ols_rss(y: np.ndarray, x: np.ndarray) -> float:
    beta, *_ = np.linalg.lstsq(x, y, rcond=None)
    resid = y - x @ beta
    return float(resid @ resid)


def incremental(
    bars: Bars,
    events: list[EventRecord],
    horizons: tuple[int, ...] = (5, 10, 20),
    alpha: float = 0.05,
) -> list[dict[str, Any]]:
    """Nested F-test of y_h ~ baseline vs y_h ~ baseline + event indicator,
    for every event type and horizon; BH over all of them."""
    feats = compute(bars, BASELINE)
    base = np.column_stack([feats[k] for k in BASELINE])
    ind = indicators(bars, events)
    rows = []
    for h in horizons:
        y = forward_atr_returns(bars, h)
        for name, x in ind.items():
            ok = np.isfinite(y) & np.isfinite(base).all(axis=1)
            if ok.sum() < 200 or x[ok].std() == 0:
                continue
            x0 = np.column_stack([np.ones(ok.sum()), base[ok]])
            x1 = np.column_stack([x0, x[ok]])
            rss0, rss1 = _ols_rss(y[ok], x0), _ols_rss(y[ok], x1)
            df2 = ok.sum() - x1.shape[1]
            f = ((rss0 - rss1) / 1) / (rss1 / df2) if rss1 > 0 else 0.0
            rows.append(
                {
                    "event": name,
                    "horizon": h,
                    "F": float(f),
                    "p": stats.f_sf(f, 1, df2),
                    "n": int(ok.sum()),
                }
            )
    qs = stats.benjamini_hochberg([r["p"] for r in rows]) if rows else []
    for r, q in zip(rows, qs, strict=True):
        r["q"] = float(q)
        r["adds_information"] = q < alpha
    by_event: dict[str, list[bool]] = {}
    for r in rows:
        by_event.setdefault(r["event"], []).append(r["adds_information"])
    for r in rows:
        flags = by_event[r["event"]]
        r["stable_across_horizons"] = all(flags) if flags else False
    return rows
