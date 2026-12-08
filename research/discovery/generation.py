"""Strategy generators. All of them emit the standard spec from ``strategy``.

Generators fit on the train split only. Their objective penalises drawdown,
low trade counts and complexity, so a high-return, fragile rule does not
win on profit alone. Each proposal carries its method, seed and parents.
A ``skip`` callback (the negative-knowledge check) is consulted before any
backtest so a known failure is not tested again.
"""

from __future__ import annotations

import copy
import math
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from research.discovery.backtest import BacktestResult, Costs, run_backtest
from research.discovery.bars import Bars
from research.discovery.discovery import Split, chrono_split
from research.discovery.features import FEATURES, forward_return
from research.discovery.strategy import (
    Context,
    StrategyError,
    complexity,
    fingerprint,
    policy_state,
    validate,
)

Skip = Callable[[str], bool]


@dataclass
class Proposal:
    spec: dict[str, Any]
    method: str
    seed: int
    parents: list[str] = field(default_factory=list)
    train_score: float | None = None
    train_metrics: dict[str, float] | None = None

    @property
    def fingerprint(self) -> str:
        return fingerprint(self.spec)


CONDITION_POOL: list[dict[str, Any]] = (
    [{"feature": "rsi14", "op": "<", "value": v} for v in (20, 25, 30, 35, 40)]
    + [{"feature": "rsi14", "op": ">", "value": v} for v in (60, 65, 70, 75, 80)]
    + [{"feature": "z20", "op": "<", "value": -v} for v in (1.0, 1.5, 2.0)]
    + [{"feature": "z20", "op": ">", "value": v} for v in (1.0, 1.5, 2.0)]
    + [{"feature": "er20", "op": ">", "value": v} for v in (0.2, 0.3, 0.4)]
    + [{"feature": "er20", "op": "<", "value": v} for v in (0.15, 0.25)]
    + [{"feature": "range_atr", "op": ">", "value": v} for v in (1.5, 2.0)]
    + [
        {"feature": "ema20", "op": ">", "ref": "ema50"},
        {"feature": "ema20", "op": "<", "ref": "ema50"},
        {"feature": "close", "op": "cross_above", "ref": "ema20"},
        {"feature": "close", "op": "cross_below", "ref": "ema20"},
    ]
    + [
        {"event": e}
        for e in (
            "bos_bull",
            "bos_bear",
            "sweep_low",
            "sweep_high",
            "fvg_bull",
            "fvg_bear",
            "engulfing_bull",
            "engulfing_bear",
            "wyckoff_spring",
            "wyckoff_upthrust",
        )
    ]
    + [{"sequence": s} for s in ("DDD", "UUU", "DD", "UU")]
    + [{"regime": "trend", "eq": v} for v in (-1, 0, 1)]
    + [{"regime": "volatility", "eq": v} for v in (0, 1, 2)]
)
EXIT_GRID = {
    "stop_atr": [1.0, 1.5, 2.0, 3.0],
    "target_atr": [1.0, 2.0, 3.0, 4.0],
    "max_bars": [5, 10, 20, 40],
}


def objective(res: BacktestResult, spec: dict[str, Any], min_trades: int = 20) -> float:
    m = res.metrics
    if m["trades"] < min_trades:
        return -10.0 + m["trades"] / min_trades
    return float(
        m["sharpe"] * min(1.0, m["trades"] / 50) - 3.0 * m["max_drawdown"] - 0.02 * complexity(spec)
    )


def score(
    bars: Bars, spec: dict[str, Any], split: Split, costs: Costs | None, ctx: Context | None = None
) -> tuple[float, BacktestResult]:
    res = run_backtest(
        bars, spec, costs=costs, start=split.train.start, stop=split.train.stop, ctx=ctx
    )
    return objective(res, spec), res


def _random_spec(rng: np.random.Generator) -> dict[str, Any]:
    side = "long_when" if rng.random() < 0.5 else "short_when"
    k = int(rng.integers(1, 4))
    picks = rng.choice(len(CONDITION_POOL), size=k, replace=False)
    return {
        side: [copy.deepcopy(CONDITION_POOL[i]) for i in picks],
        "exit": {
            k_: float(rng.choice(v)) if k_ != "max_bars" else int(rng.choice(v))
            for k_, v in EXIT_GRID.items()
        },
    }


def _evaluate_all(
    bars: Bars,
    proposals: list[Proposal],
    split: Split,
    costs: Costs | None,
    skip: Skip | None,
    ctx: Context,
) -> list[Proposal]:
    out = []
    seen = set()
    for p in proposals:
        try:
            validate(p.spec)
        except StrategyError:
            continue
        fp = p.fingerprint
        if fp in seen or (skip and skip(fp)):
            continue
        seen.add(fp)
        s, res = score(bars, p.spec, split, costs, ctx)
        p.train_score, p.train_metrics = s, res.metrics
        out.append(p)
    return sorted(out, key=lambda p: -(p.train_score or -math.inf))


def rule_based(
    bars: Bars,
    *,
    n: int = 30,
    seed: int = 0,
    split: Split | None = None,
    costs: Costs | None = None,
    skip: Skip | None = None,
) -> list[Proposal]:
    rng = np.random.default_rng(seed)
    split = split or chrono_split(len(bars))
    ctx = Context(bars)
    return _evaluate_all(
        bars,
        [Proposal(_random_spec(rng), "rule_based", seed) for _ in range(n)],
        split,
        costs,
        skip,
        ctx,
    )


def _mutate(spec: dict[str, Any], rng: np.random.Generator) -> dict[str, Any]:
    s = copy.deepcopy(spec)
    side = "long_when" if "long_when" in s else "short_when"
    roll = rng.random()
    if roll < 0.3 and s[side]:
        s[side][int(rng.integers(len(s[side])))] = copy.deepcopy(
            CONDITION_POOL[int(rng.integers(len(CONDITION_POOL)))]
        )
    elif roll < 0.5 and len(s[side]) < 4:
        s[side].append(copy.deepcopy(CONDITION_POOL[int(rng.integers(len(CONDITION_POOL)))]))
    elif roll < 0.6 and len(s[side]) > 1:
        s[side].pop(int(rng.integers(len(s[side]))))
    elif roll < 0.8:
        cond = s[side][int(rng.integers(len(s[side])))]
        if "value" in cond:
            cond["value"] = round(float(cond["value"]) * float(rng.uniform(0.8, 1.2)), 4)
    else:
        key = list(EXIT_GRID)[int(rng.integers(3))]
        val = rng.choice(EXIT_GRID[key])
        s["exit"][key] = int(val) if key == "max_bars" else float(val)
    return s


def _crossover(a: dict[str, Any], b: dict[str, Any], rng: np.random.Generator) -> dict[str, Any]:
    side = "long_when" if "long_when" in a else "short_when"
    pool = list(a.get(side, [])) + list(b.get("long_when", []) + b.get("short_when", []))
    k = max(1, min(4, int(rng.integers(1, len(pool) + 1))))
    picks = rng.choice(len(pool), size=k, replace=False)
    unique = {fingerprint({"long_when": [pool[i]], "exit": {}}): pool[i] for i in picks}
    return {
        side: [copy.deepcopy(c) for c in unique.values()],
        "exit": copy.deepcopy(a["exit"] if rng.random() < 0.5 else b["exit"]),
    }


def genetic(
    bars: Bars,
    *,
    population: int = 24,
    generations: int = 5,
    seed: int = 0,
    split: Split | None = None,
    costs: Costs | None = None,
    skip: Skip | None = None,
) -> list[Proposal]:
    rng = np.random.default_rng(seed)
    split = split or chrono_split(len(bars))
    ctx = Context(bars)
    pop = _evaluate_all(
        bars,
        [Proposal(_random_spec(rng), "genetic", seed) for _ in range(population)],
        split,
        costs,
        skip,
        ctx,
    )
    for gen in range(generations):
        elite = pop[: max(2, population // 4)]
        children = []
        while len(children) < population:
            i, j = rng.choice(len(elite), size=2, replace=len(elite) < 2)
            child = (
                _crossover(elite[i].spec, elite[j].spec, rng)
                if rng.random() < 0.5
                else _mutate(elite[i].spec, rng)
            )
            children.append(
                Proposal(
                    child, "genetic", seed, parents=[elite[i].fingerprint, elite[j].fingerprint]
                )
            )
        evaluated = _evaluate_all(bars, children, split, costs, skip, ctx)
        merged = {p.fingerprint: p for p in elite + evaluated}
        pop = sorted(merged.values(), key=lambda p: -(p.train_score or -math.inf))[:population]
        for p in pop:
            p.method = "genetic"
        _ = gen
    return pop


ParamSpace = list[tuple[tuple[Any, ...], float, float, bool]]


def _set(spec: dict[str, Any], path: tuple[Any, ...], value: float) -> None:
    node: Any = spec
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value


def _apply(template: dict[str, Any], space: ParamSpace, x: np.ndarray) -> dict[str, Any]:
    spec = copy.deepcopy(template)
    for (path, lo, hi, integer), v in zip(space, x, strict=True):
        val = lo + float(v) * (hi - lo)
        _set(spec, path, int(round(val)) if integer else round(val, 4))
    return spec


def _gp_posterior(
    x: np.ndarray, y: np.ndarray, q: np.ndarray, length: float = 0.25, noise: float = 1e-3
) -> tuple[np.ndarray, np.ndarray]:
    def k(a: np.ndarray, b: np.ndarray) -> np.ndarray:
        d = ((a[:, None, :] - b[None, :, :]) ** 2).sum(axis=2)
        return np.exp(-0.5 * d / length**2)

    mu_y, sd_y = y.mean(), y.std() or 1.0
    yn = (y - mu_y) / sd_y
    kxx = k(x, x) + noise * np.eye(len(x))
    kinv = np.linalg.inv(kxx)
    kq = k(q, x)
    mean = kq @ kinv @ yn
    var = np.clip(1.0 - np.einsum("ij,jk,ik->i", kq, kinv, kq), 1e-12, None)
    return mean * sd_y + mu_y, np.sqrt(var) * sd_y


def _expected_improvement(mean: np.ndarray, sd: np.ndarray, best: float) -> np.ndarray:
    z = (mean - best) / sd
    cdf = 0.5 * (1 + np.vectorize(math.erf)(z / math.sqrt(2)))
    pdf = np.exp(-0.5 * z * z) / math.sqrt(2 * math.pi)
    return (mean - best) * cdf + sd * pdf


def bayesian_optimize(
    bars: Bars,
    template: dict[str, Any],
    space: ParamSpace,
    *,
    iterations: int = 20,
    init: int = 6,
    seed: int = 0,
    split: Split | None = None,
    costs: Costs | None = None,
    skip: Skip | None = None,
) -> list[Proposal]:
    """Gaussian-process Bayesian optimisation with expected improvement."""
    rng = np.random.default_rng(seed)
    split = split or chrono_split(len(bars))
    ctx = Context(bars)
    xs, ys, props = [], [], []
    for it in range(iterations):
        if it < init:
            x = rng.random(len(space))
        else:
            cand = rng.random((512, len(space)))
            mean, sd = _gp_posterior(np.array(xs), np.array(ys), cand)
            x = cand[int(np.argmax(_expected_improvement(mean, sd, max(ys))))]
        spec = _apply(template, space, x)
        try:
            validate(spec)
        except StrategyError:
            continue
        if skip and skip(fingerprint(spec)):
            continue
        s, res = score(bars, spec, split, costs, ctx)
        xs.append(x)
        ys.append(s)
        props.append(
            Proposal(spec, "bayesian_optimization", seed, [fingerprint(template)], s, res.metrics)
        )
    return sorted(props, key=lambda p: -(p.train_score or -math.inf))


def evolution_strategy(
    bars: Bars,
    template: dict[str, Any],
    space: ParamSpace,
    *,
    mu: int = 4,
    lam: int = 8,
    generations: int = 4,
    sigma: float = 0.15,
    seed: int = 0,
    split: Split | None = None,
    costs: Costs | None = None,
    skip: Skip | None = None,
) -> list[Proposal]:
    """(mu + lambda) evolution strategy over the same parameter space."""
    rng = np.random.default_rng(seed)
    split = split or chrono_split(len(bars))
    ctx = Context(bars)
    pop: list[tuple[float, np.ndarray, Proposal]] = []
    for _ in range(mu):
        x = rng.random(len(space))
        spec = _apply(template, space, x)
        s, res = score(bars, spec, split, costs, ctx)
        pop.append(
            (
                s,
                x,
                Proposal(spec, "evolution_strategy", seed, [fingerprint(template)], s, res.metrics),
            )
        )
    for _ in range(generations):
        kids = []
        for _ in range(lam):
            _, parent, pp = pop[int(rng.integers(len(pop)))]
            x = np.clip(parent + rng.normal(0, sigma, len(space)), 0, 1)
            spec = _apply(template, space, x)
            if skip and skip(fingerprint(spec)):
                continue
            s, res = score(bars, spec, split, costs, ctx)
            kids.append(
                (s, x, Proposal(spec, "evolution_strategy", seed, [pp.fingerprint], s, res.metrics))
            )
        pop = sorted(pop + kids, key=lambda t: -t[0])[:mu]
    return [p for _, _, p in pop]


ML_FEATURES = ["ret1", "ret5", "rsi14", "natr14", "er20", "z20", "range_atr", "body_ratio"]


def _logistic(
    x: np.ndarray, y: np.ndarray, l2: float = 1.0, iters: int = 500, lr: float = 0.1
) -> np.ndarray:
    xb = np.column_stack([np.ones(len(x)), x])
    w = np.zeros(xb.shape[1])
    for _ in range(iters):
        p = 1 / (1 + np.exp(-(xb @ w)))
        grad = xb.T @ (p - y) / len(y) + l2 * np.r_[0, w[1:]] / len(y)
        w -= lr * grad
    return w


def ml_logistic(
    bars: Bars,
    *,
    horizon: int = 10,
    threshold: float = 0.55,
    seed: int = 0,
    split: Split | None = None,
    costs: Costs | None = None,
    skip: Skip | None = None,
) -> list[Proposal]:
    """L2 logistic regression of P(forward return > 0), fit on train only."""
    split = split or chrono_split(len(bars))
    ctx = Context(bars)
    feats = [
        f
        for f in ML_FEATURES
        if np.isfinite(ctx.feature(f)).mean() > 0.5 and np.nanstd(ctx.feature(f)) > 0
    ]
    x = np.column_stack([ctx.feature(f) for f in feats])
    y = forward_return(bars.close, horizon)
    tr = np.arange(split.train.start, split.train.stop - horizon)
    ok = tr[np.isfinite(x[tr]).all(axis=1) & np.isfinite(y[tr])]
    mu = x[ok].mean(axis=0)
    sd = x[ok].std(axis=0)
    sd[sd == 0] = 1
    w = _logistic((x[ok] - mu) / sd, (y[ok] > 0).astype(float))
    base = {
        "features": feats,
        "mu": mu.round(8).tolist(),
        "sd": sd.round(8).tolist(),
        "threshold": threshold,
    }
    exit_ = {"stop_atr": 1.5, "target_atr": 2.0, "max_bars": horizon}
    specs = [
        {"long_when": [{**base, "weights": w.round(6).tolist()}], "exit": exit_},
        {"short_when": [{**base, "weights": (-w).round(6).tolist()}], "exit": exit_},
    ]
    props = [Proposal(s, "ml_logistic", seed) for s in specs]
    out = _evaluate_all(bars, props, split, costs, skip, ctx)
    for p in out:
        p.parents = [f"model:logistic:l2=1:train_end={split.train.stop}"]
    return out


def rl_tabular(
    bars: Bars,
    *,
    episodes: int = 30,
    alpha: float = 0.1,
    gamma: float = 0.9,
    epsilon: float = 0.1,
    cost: float = 0.0002,
    seed: int = 0,
    split: Split | None = None,
    costs: Costs | None = None,
    skip: Skip | None = None,
) -> list[Proposal]:
    """Research-only tabular Q-learning over (RSI bucket, trend regime).

    The learned greedy action per state becomes a ``policy`` condition. It
    is trained on train data only and then judged like every other strategy.
    """
    rng = np.random.default_rng(seed)
    split = split or chrono_split(len(bars))
    ctx = Context(bars)
    bins = [30.0, 45.0, 55.0, 70.0]
    states = policy_state(ctx, bins)
    ret = np.diff(np.log(bars.close), append=np.nan)
    q: dict[str, np.ndarray] = {}
    actions = np.array([0, 1, -1])
    lo, hi = max(split.train.start, 30), split.train.stop - 1
    for _ in range(episodes):
        pos = 0
        for i in range(lo, hi):
            s, s2 = states[i], states[i + 1]
            qs = q.setdefault(s, np.zeros(3))
            a = int(rng.integers(3)) if rng.random() < epsilon else int(np.argmax(qs))
            r = actions[a] * ret[i] * 100 - (cost * 100 if actions[a] != pos else 0.0)
            pos = actions[a]
            qs[a] += alpha * (r + gamma * q.setdefault(s2, np.zeros(3)).max() - qs[a])
    table = {s: int(actions[int(np.argmax(v))]) for s, v in q.items() if np.max(v) > 0}
    exit_ = {"stop_atr": 2.0, "target_atr": 2.0, "max_bars": 10}
    props = []
    for side, act in (("long_when", 1), ("short_when", -1)):
        if any(v == act for v in table.values()):
            sub = {k: v for k, v in table.items() if v == act}
            props.append(
                Proposal(
                    {
                        side: [{"policy": {"rsi_bins": bins, "actions": sub}, "action": act}],
                        "exit": exit_,
                    },
                    "rl_tabular_research",
                    seed,
                )
            )
    return _evaluate_all(bars, props, split, costs, skip, ctx)


def from_patterns(patterns: list[dict[str, Any]], *, seed: int = 0) -> list[Proposal]:
    """Specs from chart patterns that passed correction with moderate or high confidence."""
    out = []
    for p in patterns:
        if p.get("confidence") not in ("moderate", "high") or not p.get("evidence"):
            continue
        name = p["name"]
        from research.discovery.strategy import EVENT_SOURCES

        if name not in EVENT_SOURCES:
            continue
        direction = p["evidence"]["direction"]
        side = "long_when" if direction > 0 else "short_when"
        h = int(p["evidence"]["horizon"])
        out.append(
            Proposal(
                {
                    side: [{"event": name}],
                    "exit": {"stop_atr": 1.5, "target_atr": 2.0, "max_bars": h},
                },
                "pattern_based",
                seed,
                [p["pattern_id"]],
            )
        )
    return out


def from_discovery(
    accepted: list[dict[str, Any]], bars: Bars, split: Split, *, seed: int = 0
) -> list[Proposal]:
    """Specs from accepted discovery candidates (sequences and symbolic expressions)."""
    out = []
    ctx = Context(bars)
    for cand in accepted:
        rule = cand["rule"]
        side = "long_when" if cand.get("direction_sign", 1) >= 0 else "short_when"
        exit_ = {"stop_atr": 1.5, "target_atr": 2.0, "max_bars": 10}
        if "sequence" in rule:
            out.append(
                Proposal(
                    {side: [{"sequence": rule["sequence"]}], "exit": exit_},
                    "pattern_based",
                    seed,
                    [cand["candidate_id"]],
                )
            )
        elif "expression" in rule:
            names = sorted(set(_leaves(rule["expression"])))
            mu = [float(np.nanmean(ctx.feature(n)[split.train])) for n in names]
            sd = [float(np.nanstd(ctx.feature(n)[split.train]) or 1.0) for n in names]
            out.append(
                Proposal(
                    {
                        side: [
                            {
                                "expression": rule["expression"],
                                "features": names,
                                "mu": mu,
                                "sd": sd,
                                "threshold": rule["threshold"],
                            }
                        ],
                        "exit": exit_,
                    },
                    "symbolic_regression",
                    seed,
                    [cand["candidate_id"]],
                )
            )
    return out


def _leaves(expr: Any) -> list[str]:
    if isinstance(expr, str):
        return [expr]
    return [leaf for e in expr[1:] for leaf in _leaves(e)]


def multi_timeframe(
    bars: Bars,
    *,
    seed: int = 0,
    split: Split | None = None,
    costs: Costs | None = None,
    skip: Skip | None = None,
    higher: str = "H4",
) -> list[Proposal]:
    """Lower-timeframe trigger filtered by the closed higher-timeframe trend."""
    split = split or chrono_split(len(bars))
    ctx = Context(bars)
    exit_ = {"stop_atr": 1.5, "target_atr": 3.0, "max_bars": 20}
    props = []
    for trig_l, trig_s in (
        (["bos_bull"], ["bos_bear"]),
        (["sweep_low"], ["sweep_high"]),
        (["fvg_bull"], ["fvg_bear"]),
    ):
        props.append(
            Proposal(
                {
                    "long_when": [{"event": trig_l[0]}],
                    "short_when": [{"event": trig_s[0]}],
                    "filters": {"htf_trend": higher},
                    "exit": exit_,
                },
                "multi_timeframe",
                seed,
            )
        )
    props.append(
        Proposal(
            {
                "long_when": [{"feature": "rsi14", "op": "<", "value": 40}],
                "short_when": [{"feature": "rsi14", "op": ">", "value": 60}],
                "filters": {"htf_trend": higher},
                "exit": exit_,
            },
            "multi_timeframe",
            seed,
        )
    )
    return _evaluate_all(bars, props, split, costs, skip, ctx)


def hybrid(
    bars: Bars,
    *,
    seed: int = 0,
    split: Split | None = None,
    costs: Costs | None = None,
    skip: Skip | None = None,
) -> list[Proposal]:
    """Chart event plus a learned probability filter."""
    split = split or chrono_split(len(bars))
    ml = ml_logistic(bars, seed=seed, split=split, costs=costs, threshold=0.5)
    if not ml:
        return []
    ctx = Context(bars)
    props = []
    for p in ml:
        side = "long_when" if "long_when" in p.spec else "short_when"
        model = p.spec[side][0]
        event = {
            "long_when": ["sweep_low", "fvg_bull", "bos_bull"],
            "short_when": ["sweep_high", "fvg_bear", "bos_bear"],
        }[side]
        for e in event:
            props.append(
                Proposal(
                    {side: [{"event": e}, model], "exit": p.spec["exit"]},
                    "hybrid",
                    seed,
                    [p.fingerprint],
                )
            )
    return _evaluate_all(bars, props, split, costs, skip, ctx)


GENERATORS = {
    "rule_based": rule_based,
    "genetic": genetic,
    "ml_logistic": ml_logistic,
    "rl_tabular_research": rl_tabular,
    "multi_timeframe": multi_timeframe,
    "hybrid": hybrid,
}

DEFAULT_TEMPLATE = {
    "long_when": [{"feature": "rsi14", "op": "<", "value": 30.0}],
    "exit": {"stop_atr": 1.5, "target_atr": 2.0, "max_bars": 10},
}
DEFAULT_SPACE: ParamSpace = [
    (("long_when", 0, "value"), 15.0, 45.0, False),
    (("exit", "stop_atr"), 0.5, 3.0, False),
    (("exit", "target_atr"), 0.5, 4.0, False),
    (("exit", "max_bars"), 3.0, 40.0, True),
]


def feature_names() -> list[str]:
    return sorted(FEATURES)
