"""Portfolio exposure and correlation risk (Phase 13 section 9).

Exposure is notional in account currency divided by equity, signed by
direction. Correlated exposure is sqrt(e' C e) over the signed exposures.
A pair whose correlation was not measured is treated as perfectly
correlated in the direction that adds risk (|e_i||e_j|), so a missing
estimate can only make the number larger. Duplicate positions in one
instrument are one exposure, not two independent ones.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from research.discovery.bars import Bars


def exposure(
    positions: list[dict[str, Any]],
    equity: float,
    correlations: dict[tuple[str, str], float] | None = None,
) -> dict[str, Any]:
    corr = correlations or {}
    by_inst: dict[str, float] = {}
    by_ccy: dict[str, float] = {}
    by_class: dict[str, float] = {}
    risk_cash = 0.0
    for p in positions:
        e = float(p.get("notional", 0.0)) * int(p.get("direction", 0)) / equity if equity else 0.0
        sym = str(p.get("symbol"))
        by_inst[sym] = by_inst.get(sym, 0.0) + e
        base, quote = p.get("currency_base"), p.get("currency_profit")
        if base:
            by_ccy[base] = by_ccy.get(base, 0.0) + e
        if quote and quote != base:
            by_ccy[quote] = by_ccy.get(quote, 0.0) - e
        cls = p.get("asset_class") or "unknown"
        by_class[cls] = by_class.get(cls, 0.0) + e
        risk_cash += float(p.get("risk_cash", 0.0))
    syms = sorted(by_inst)
    e = np.array([by_inst[s] for s in syms])
    n = len(syms)
    c = np.eye(n)
    unknown_pairs = 0
    for i in range(n):
        for j in range(i + 1, n):
            v = corr.get((syms[i], syms[j]), corr.get((syms[j], syms[i])))
            if v is None or not np.isfinite(v):
                unknown_pairs += 1
                # Worst case for this pair: the sign that adds the two exposures.
                v = 1.0 if e[i] * e[j] >= 0 else -1.0
            c[i, j] = c[j, i] = float(np.clip(v, -1, 1))
    var = float(e @ c @ e) if n else 0.0
    correlated = float(np.sqrt(max(var, 0.0)))
    contrib = (e * (c @ e) / var).tolist() if var > 0 else [0.0] * n
    gross = float(np.abs(e).sum())
    net = float(e.sum())
    alerts = []
    if gross and max(abs(x) for x in e) / gross > 0.6 and n > 1:
        alerts.append("one instrument holds more than 60% of gross exposure")
    if gross and abs(net) / gross > 0.8 and n > 1:
        alerts.append("positions are more than 80% in one direction")
    for k, v in by_ccy.items():
        if gross and abs(v) / gross > 0.8 and n > 1:
            alerts.append(f"currency {k} carries more than 80% of gross exposure")
    return {
        "by_instrument": by_inst,
        "by_currency": by_ccy,
        "by_asset_class": by_class,
        "gross": gross,
        "net": net,
        "directional_concentration": abs(net) / gross if gross else 0.0,
        "correlated": correlated,
        "risk_contribution": dict(zip(syms, contrib, strict=True)),
        "aggregate_stop_risk": risk_cash / equity if equity else 0.0,
        "alerts": alerts,
        "correlation_assumption": (
            f"{unknown_pairs} pair(s) without an estimate treated as fully correlated"
            if unknown_pairs
            else "all pairs estimated"
        ),
    }


def correlations(series: list[Bars], window: int = 500) -> dict[str, Any]:
    """Correlation of log returns over the last ``window`` common timestamps.

    Historical correlation is not constant; the estimate, its sample size
    and the window are returned so a reader can judge it."""
    if len(series) < 2:
        return {"pairs": {}, "n": 0, "note": "need at least two series"}
    common = set(series[0].t.tolist())
    for b in series[1:]:
        common &= set(b.t.tolist())
    ts = np.array(sorted(common))[-(window + 1) :]
    if len(ts) < 30:
        return {"pairs": {}, "n": int(len(ts)), "note": "fewer than 30 common bars"}
    rets = []
    for b in series:
        idx = np.searchsorted(b.t, ts)
        rets.append(np.diff(np.log(b.close[idx])))
    m = np.corrcoef(np.vstack(rets))
    pairs = {}
    for i in range(len(series)):
        for j in range(i + 1, len(series)):
            pairs[(series[i].instrument, series[j].instrument)] = float(m[i, j])
    # A second half that differs a lot is reported, not hidden.
    half = len(ts) // 2
    m2 = np.corrcoef(np.vstack([r[half:] for r in rets]))
    drift = float(np.nanmax(np.abs(m2 - m))) if len(ts) > 60 else None
    return {
        "pairs": pairs,
        "n": int(len(ts) - 1),
        "window_start": int(ts[0]),
        "window_end": int(ts[-1]),
        "max_change_second_half": drift,
        "note": "historical estimate; correlation changes, especially in stress",
    }
