"""Historical Time Machine: what was knowable at a moment, and what followed.

``reconstruct`` rebuilds the state at bar ``i`` of a dataset from data that
had closed by then: the visible bars, features, regime, market genome,
confirmed events and the knowledge records whose data ended by then (and,
if ``as_of`` is given, that existed by that wall-clock time). The outcome
after ``i`` is computed separately and labelled as hidden at the time.

``leak_check`` recomputes the same state on data truncated at ``i`` and on
the full dataset and requires the two to agree; any difference means a
computation used bars after ``i``.

``counterfactual`` compares decisions that were available at ``i`` (no
position, follow a stored finding, the opposite) on the realised path with
costs. It is a replay of history, not a forecast.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from research.amqi_x import genome as gn
from research.amqi_x import grammar
from research.amqi_x.knowledge import KnowledgeStore
from research.discovery.bars import Bars, dataset_label
from research.discovery.features import atr, compute
from research.intelligence import regimes

VERSION = "12.0"
STATE_FEATURES = ("ret1", "ret5", "rsi14", "natr14", "er20", "z20")
MIN_HISTORY = 300


def _state(bars: Bars, i: int) -> dict[str, Any]:
    """Everything computed from ``bars[: i + 1]`` alone."""
    vis = bars.slice(0, i + 1)
    feats = compute(vis, list(STATE_FEATURES))
    rs = regimes.rule_states(vis)
    window = vis.slice(max(0, i + 1 - 250), i + 1)
    tokens = [(k, t) for k, t in grammar.tokenize(vis) if k > i - 50]
    return {
        "features": {k: _f(v[i]) for k, v in feats.items()},
        "regime": {k: str(rs[k][i]) for k in ("trend", "volatility", "behavior", "environment")},
        "genome": gn.vector(window),
        "recent_events": [{"bar": int(k), "token": t} for k, t in tokens],
    }


def _f(x: Any) -> float | None:
    x = float(x)
    return x if np.isfinite(x) else None


def reconstruct(
    bars: Bars,
    i: int,
    *,
    store: KnowledgeStore | None = None,
    as_of: float | None = None,
    horizon: int = 10,
) -> dict[str, Any]:
    if i < MIN_HISTORY or i >= len(bars):
        raise ValueError(f"bar {i} is outside [{MIN_HISTORY}, {len(bars) - 1}]")
    t_close = int(bars.t[i] + bars.step)
    state = _state(bars, i)
    known: list[dict[str, Any]] = []
    if store is not None:
        for r in store.records(instrument=bars.instrument, known_by=int(bars.t[i]), limit=500):
            if as_of is not None and r["created_at"] > as_of:
                continue
            if r["timeframe"] not in (bars.timeframe, None, ""):
                continue
            known.append(
                {
                    "record_id": r["record_id"],
                    "kind": r["kind"],
                    "title": r["title"],
                    "evidence_grade": r["evidence_grade"],
                    "data_end": r["data_end"],
                }
            )
    a = atr(bars)
    end = min(len(bars) - 1, i + horizon)
    outcome = None
    if end > i and np.isfinite(a[i]) and a[i] > 0:
        path = bars.close[i + 1 : end + 1]
        outcome = {
            "bars": int(end - i),
            "move_atr": float((bars.close[end] - bars.close[i]) / a[i]),
            "max_up_atr": float((bars.high[i + 1 : end + 1].max() - bars.close[i]) / a[i]),
            "max_down_atr": float((bars.low[i + 1 : end + 1].min() - bars.close[i]) / a[i]),
            "path_len": int(len(path)),
        }
    return {
        "version": VERSION,
        "dataset": dataset_label(bars),
        "instrument": bars.instrument,
        "timeframe": bars.timeframe,
        "series": bars.series,
        "bar": int(i),
        "bar_open_time": int(bars.t[i]),
        "known_at": t_close,
        "visible_bars": int(i + 1),
        "state": state,
        "knowledge": known,
        "knowledge_rule": "records whose data ended by this bar"
        + (" and that existed by as_of" if as_of is not None else ""),
        "hidden_outcome": outcome,
        "hidden_outcome_note": "measured after known_at; it was not available at the time",
    }


def leak_check(bars: Bars, i: int) -> dict[str, Any]:
    """The state at ``i`` must not change when later bars are added."""
    trunc = _state(bars, i)
    # The same computation, but run on the whole series and read at bar i.
    feats = compute(bars, list(STATE_FEATURES))
    rs = regimes.rule_states(bars)
    full_feats = {k: _f(v[i]) for k, v in feats.items()}
    full_regime = {k: str(rs[k][i]) for k in ("trend", "volatility", "behavior", "environment")}
    full_tokens = [
        {"bar": int(k), "token": t} for k, t in grammar.tokenize(bars) if i - 50 < k <= i
    ]
    diffs = []
    for k, v in trunc["features"].items():
        w = full_feats[k]
        if (v is None) != (w is None) or (v is not None and abs(v - w) > 1e-9 * max(1, abs(v))):
            diffs.append({"item": f"feature {k}", "truncated": v, "full": w})
    for k, v in trunc["regime"].items():
        if v != full_regime[k]:
            diffs.append({"item": f"regime {k}", "truncated": v, "full": full_regime[k]})
    if trunc["recent_events"] != full_tokens:
        a = {(e["bar"], e["token"]) for e in trunc["recent_events"]}
        b = {(e["bar"], e["token"]) for e in full_tokens}
        diffs.append(
            {
                "item": "confirmed events",
                "only_truncated": sorted(a - b),
                "only_full": sorted(b - a),
            }
        )
    return {
        "bar": int(i),
        "checked": ["features", "regime states", "confirmed events (last 50 bars)"],
        "differences": diffs,
        "leak_free": not diffs,
    }


def counterfactual(
    bars: Bars,
    i: int,
    *,
    direction: int,
    horizon: int = 10,
    cost_atr: float | None = None,
) -> dict[str, Any]:
    """Compare no position, ``direction`` and its opposite from bar ``i + 1``."""
    if direction not in (-1, 1):
        raise ValueError("direction must be +1 or -1")
    a = atr(bars)
    if cost_atr is None and bars.spread is not None and np.isfinite(a[i]) and a[i] > 0:
        cost_atr = float(bars.spread[i] / a[i])
    cost_atr = cost_atr or 0.0
    entry = i + 1
    end = min(len(bars) - 1, entry + horizon)
    if entry >= len(bars) or not (np.isfinite(a[i]) and a[i] > 0):
        return {"available": False, "reason": "no bars after the decision point"}
    move = float((bars.close[end] - bars.open[entry]) / a[i])
    choices = {
        "no_position": 0.0,
        "follow": direction * move - cost_atr,
        "opposite": -direction * move - cost_atr,
    }
    best = max(choices, key=lambda k: choices[k])
    return {
        "bar": int(i),
        "entry_bar": int(entry),
        "exit_bar": int(end),
        "outcomes_atr": choices,
        "cost_atr": cost_atr,
        "best_in_hindsight": best,
        "note": "one realised path; a single replay is an anecdote, not evidence",
    }


def replay(
    bars: Bars,
    idx: np.ndarray,
    dirs: np.ndarray,
    *,
    horizon: int = 10,
    limit: int = 50,
) -> dict[str, Any]:
    """Decision replay over many points: a finding's events, each judged only
    with what was known at its confirmation bar."""
    idx = np.asarray(idx, dtype=int)
    dirs = np.asarray(dirs, dtype=int)
    rows = []
    for k, d in list(zip(idx, dirs, strict=True))[-limit:]:
        if k < MIN_HISTORY or k >= len(bars) - 1:
            continue
        cf = counterfactual(bars, int(k), direction=int(d) or 1, horizon=horizon)
        if cf.get("available") is False:
            continue
        rows.append({"bar": int(k), "time": int(bars.t[k]), **cf["outcomes_atr"]})
    follow = np.array([r["follow"] for r in rows]) if rows else np.zeros(0)
    return {
        "events": len(rows),
        "rows": rows,
        "follow_mean_atr": float(follow.mean()) if len(follow) else None,
        "follow_hit_rate": float(np.mean(follow > 0)) if len(follow) else None,
        "note": "replays use the realised path after each event; it is history, not a forecast",
    }
