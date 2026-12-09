"""Order-block candidates, breakers, fair value gaps and volume imbalances,
with mitigation tracking and reaction statistics.

A named zone is not assumed to work. ``zone_stats`` measures how often price
reacted from the zone and compares that with control zones of the same
width anchored at random bars (a randomized control); the
difference is tested and corrected across zone types.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

import numpy as np

from research.discovery import chart, stats
from research.discovery.bars import Bars
from research.discovery.features import atr
from research.intelligence import sessions

VERSION = "9.1"
ALGORITHMS: dict[str, dict[str, str]] = {
    "order_block": {
        "definition": "last opposite-colour candle before a BOS/CHoCH whose break bar range "
        ">= disp*ATR14; zone = that candle's low..high; known at the break bar"
    },
    "breaker_block": {
        "definition": "an order block whose far side is closed through; the zone flips "
        "direction and is known at that close"
    },
    "fair_value_gap": {
        "definition": "three-candle gap low[i] > high[i-2] (bull) or high[i] < low[i-2] (bear) "
        "of at least min_gap*ATR14; known at bar i"
    },
    "volume_imbalance": {
        "definition": "bodies of consecutive candles do not overlap while their wicks do; "
        "zone = the body gap; known at the second candle"
    },
}
MITIGATION = {
    "untouched": "price has not entered the zone",
    "partial": "price entered less than half of the zone",
    "deep": "price entered half or more of the zone without closing through it",
    "full": "price traded through the whole zone without a close beyond it",
    "invalidated": "a close beyond the far side",
}


@dataclass
class Zone:
    kind: str
    direction: int  # +1 demand (expects up), -1 supply
    low: float
    high: float
    origin: int
    known: int
    detail: dict[str, Any] = field(default_factory=dict)
    # Filled by track(); measured strictly after ``known``.
    first_touch: int | None = None
    touch_depth: float | None = None
    mitigation: str = "untouched"
    invalidated_at: int | None = None
    reaction: bool | None = None
    bars_to_reaction: int | None = None
    mfe_atr: float | None = None
    mae_atr: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def order_blocks(bars: Bars, k: int = 3, disp: float = 1.5) -> list[Zone]:
    events, _ = chart.structure(bars, k)
    a = atr(bars)
    out = []
    for e in events:
        if not e.name.startswith(("bos", "choch")):
            continue
        j = e.index
        if not np.isfinite(a[j]) or (bars.high[j] - bars.low[j]) < disp * a[j]:
            continue
        bull = e.direction == 1
        start = int((e.extra or {}).get("swing", max(0, j - 20)))
        for i in range(j - 1, max(start, j - 30) - 1, -1):
            if (bars.close[i] < bars.open[i]) if bull else (bars.close[i] > bars.open[i]):
                out.append(
                    Zone(
                        "order_block",
                        e.direction,
                        float(bars.low[i]),
                        float(bars.high[i]),
                        i,
                        j,
                        {"break": j, "structure": e.name},
                    )
                )
                break
    return out


def fair_value_gaps(bars: Bars, min_gap: float = 0.2) -> list[Zone]:
    out = []
    for e in chart.fvgs(bars, min_gap):
        x = e.extra or {}
        out.append(
            Zone(
                "fair_value_gap",
                e.direction,
                float(x["bottom"]),
                float(x["top"]),
                e.index,
                e.confirm,
            )
        )
    return out


def volume_imbalances(bars: Bars, min_gap_atr: float = 0.05) -> list[Zone]:
    a = atr(bars)
    o, c, h, lo = bars.open, bars.close, bars.high, bars.low
    out = []
    for i in range(1, len(bars)):
        if not np.isfinite(a[i]):
            continue
        top0, bot0 = max(o[i - 1], c[i - 1]), min(o[i - 1], c[i - 1])
        top1, bot1 = max(o[i], c[i]), min(o[i], c[i])
        if bot1 - top0 >= min_gap_atr * a[i] and lo[i] <= h[i - 1]:
            out.append(Zone("volume_imbalance", 1, float(top0), float(bot1), i - 1, i))
        elif bot0 - top1 >= min_gap_atr * a[i] and h[i] >= lo[i - 1]:
            out.append(Zone("volume_imbalance", -1, float(top1), float(bot0), i - 1, i))
    return out


def track(
    bars: Bars,
    zones: list[Zone],
    horizon: int = 20,
    react_atr: float = 1.0,
    max_age: int = 500,
) -> None:
    """Mitigation and reaction after each zone became known.

    Reaction: after the first touch, price closes ``react_atr`` ATR away from
    the zone in its direction before any close through the far side, within
    ``horizon`` bars of the touch. MFE/MAE run from the touch bar's close.
    A zone untouched for ``max_age`` bars is left as untouched.
    """
    a = atr(bars)
    n = len(bars)
    for z in zones:
        width = max(z.high - z.low, 1e-12)
        for m in range(z.known + 1, min(n, z.known + 1 + max_age)):
            through = bars.close[m] < z.low if z.direction == 1 else bars.close[m] > z.high
            entered = bars.low[m] <= z.high if z.direction == 1 else bars.high[m] >= z.low
            if z.first_touch is None and entered:
                z.first_touch = m
                depth = (z.high - bars.low[m]) if z.direction == 1 else (bars.high[m] - z.low)
                z.touch_depth = float(min(depth / width, 2.0))
                z.mitigation = (
                    "full"
                    if z.touch_depth >= 1
                    else ("deep" if z.touch_depth >= 0.5 else "partial")
                )
            if through:
                z.invalidated_at = m
                z.mitigation = "invalidated"
                break
            if z.first_touch is not None and m - z.first_touch >= horizon:
                break
        if z.first_touch is None or z.first_touch + horizon >= n:
            continue
        t0 = z.first_touch
        unit = a[t0] if np.isfinite(a[t0]) and a[t0] > 0 else None
        if unit is None:
            continue
        entry = bars.close[t0]
        seg = slice(t0 + 1, t0 + 1 + horizon)
        closes = bars.close[seg]
        away = z.direction * (closes - (z.high if z.direction == 1 else z.low)) / unit
        broke = (closes < z.low) if z.direction == 1 else (closes > z.high)
        first_away = np.flatnonzero(away >= react_atr)
        first_break = np.flatnonzero(broke)
        z.reaction = bool(
            len(first_away) and (not len(first_break) or first_away[0] < first_break[0])
        )
        z.bars_to_reaction = int(first_away[0] + 1) if z.reaction else None
        hi, lo = bars.high[seg].max(), bars.low[seg].min()
        z.mfe_atr = float(((hi - entry) if z.direction == 1 else (entry - lo)) / unit)
        z.mae_atr = float(((entry - lo) if z.direction == 1 else (hi - entry)) / unit)


def breakers(bars: Bars, obs: list[Zone]) -> list[Zone]:
    """Order blocks closed through become zones of the opposite direction."""
    out = []
    for z in obs:
        if z.invalidated_at is not None:
            out.append(
                Zone("breaker_block", -z.direction, z.low, z.high, z.origin, z.invalidated_at)
            )
    return out


def control_zones(bars: Bars, zones: list[Zone], seed: int = 0) -> list[Zone]:
    """Same count, direction and ATR-relative width, anchored at random bars."""
    rng = np.random.default_rng(seed)
    a = atr(bars)
    ok = np.flatnonzero(np.isfinite(a))
    out = []
    for z in zones:
        if len(ok) < 10:
            break
        b = int(rng.choice(ok[ok < len(bars) - 30])) if (ok < len(bars) - 30).any() else None
        if b is None:
            break
        unit = a[z.known] if np.isfinite(a[z.known]) and a[z.known] > 0 else a[b]
        width_atr = (z.high - z.low) / unit if unit else 0.5
        w = width_atr * a[b]
        base = bars.low[b] if z.direction == 1 else bars.high[b]
        lo_, hi_ = (base - w, base) if z.direction == 1 else (base, base + w)
        out.append(Zone(f"control_{z.kind}", z.direction, float(lo_), float(hi_), b, b))
    return out


def detect(bars: Bars, *, k: int = 3, disp: float = 1.5, min_gap: float = 0.2) -> list[Zone]:
    obs = order_blocks(bars, k, disp)
    track(bars, obs)
    zones = obs + fair_value_gaps(bars, min_gap) + volume_imbalances(bars)
    br = breakers(bars, obs)
    rest = [z for z in zones if z.kind != "order_block"] + br
    track(bars, rest)
    return obs + rest


def _summ(zs: list[Zone]) -> dict[str, Any]:
    touched = [z for z in zs if z.reaction is not None]
    reacted = [z for z in touched if z.reaction]
    times = [z.bars_to_reaction for z in reacted if z.bars_to_reaction]
    lo, hi = _wilson(len(reacted), len(touched))
    return {
        "zones": len(zs),
        "touched": len(touched),
        "reaction_probability": len(reacted) / len(touched) if touched else None,
        "reaction_ci95": [lo, hi] if touched else None,
        "mean_mfe_atr": _m([z.mfe_atr for z in touched]),
        "mean_mae_atr": _m([z.mae_atr for z in touched]),
        "median_bars_to_reaction": float(np.median(times)) if times else None,
        "invalidation_probability": _m([z.invalidated_at is not None for z in zs]),
        "mitigation": {k: sum(z.mitigation == k for z in zs) for k in MITIGATION},
    }


def _m(v: list[Any]) -> float | None:
    v = [x for x in v if x is not None]
    return float(np.mean(v)) if v else None


def _wilson(k: int, n: int, z: float = 1.96) -> tuple[float | None, float | None]:
    if n == 0:
        return None, None
    p = k / n
    den = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return float(centre - half), float(centre + half)


def _two_prop_p(k1: int, n1: int, k2: int, n2: int) -> float:
    if min(n1, n2) == 0:
        return 1.0
    p = (k1 + k2) / (n1 + n2)
    se = np.sqrt(p * (1 - p) * (1 / n1 + 1 / n2))
    if se == 0:
        return 1.0
    return stats.normal_sf_two_sided((k1 / n1 - k2 / n2) / se)


def zone_stats(
    bars: Bars,
    zones: list[Zone],
    *,
    seed: int = 0,
    regimes: np.ndarray | None = None,
    alpha: float = 0.05,
) -> dict[str, Any]:
    """Per zone kind: reaction statistics, the randomized control, the
    difference test (BH-corrected), and breakdowns by session and regime."""
    labels = sessions.session_labels(bars.t) if bars.step <= 3600 else None
    kinds = sorted({z.kind for z in zones})
    rows = []
    for kind in kinds:
        zs = [z for z in zones if z.kind == kind]
        ctrl = control_zones(bars, zs, seed=seed)
        track(bars, ctrl)
        real, base = _summ(zs), _summ(ctrl)
        k1 = int(round((real["reaction_probability"] or 0) * real["touched"]))
        k2 = int(round((base["reaction_probability"] or 0) * base["touched"]))
        row = {
            "kind": kind,
            **real,
            "control": base,
            "difference": (
                real["reaction_probability"] - base["reaction_probability"]
                if real["reaction_probability"] is not None
                and base["reaction_probability"] is not None
                else None
            ),
            "p_value": _two_prop_p(k1, real["touched"], k2, base["touched"]),
        }
        if labels is not None:
            row["by_session"] = {
                s: _summ(
                    [z for z in zs if z.first_touch is not None and labels[z.first_touch] == s]
                )
                for s in sessions.LABELS
            }
        if regimes is not None:
            row["by_regime"] = {
                str(r): _summ(
                    [z for z in zs if z.first_touch is not None and regimes[z.first_touch] == r]
                )
                for r in np.unique(regimes)
            }
        rows.append(row)
    qs = stats.benjamini_hochberg([r["p_value"] for r in rows]) if rows else []
    for r, q in zip(rows, qs, strict=True):
        r["q_value"] = float(q)
        r["verdict"] = (
            "reacts_more_than_control"
            if q < alpha and (r["difference"] or 0) > 0
            else ("reacts_less_than_control" if q < alpha else "no_difference_from_control")
        )
    return {
        "rows": rows,
        "control": "random zones of equal ATR-relative width anchored at random bars, "
        "same direction (seeded)",
        "multiple_testing": f"Benjamini-Hochberg over {len(rows)} zone kinds",
    }


def sensitivity(bars: Bars, grid: dict[str, list[float]] | None = None) -> list[dict[str, Any]]:
    """Reaction probability as detection parameters change."""
    grid = grid or {"disp": [1.0, 1.5, 2.0], "min_gap": [0.1, 0.2, 0.4]}
    out = []
    for disp in grid.get("disp", [1.5]):
        for gap in grid.get("min_gap", [0.2]):
            zones = detect(bars, disp=disp, min_gap=gap)
            for kind in sorted({z.kind for z in zones}):
                s = _summ([z for z in zones if z.kind == kind])
                out.append(
                    {
                        "disp": disp,
                        "min_gap": gap,
                        "kind": kind,
                        "zones": s["zones"],
                        "reaction_probability": s["reaction_probability"],
                    }
                )
    return out
