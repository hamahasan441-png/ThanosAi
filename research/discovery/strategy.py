"""Standard strategy interface: a JSON rule spec evaluated at bar close.

Every generator (rules, GA, Bayesian optimisation, ML, RL, symbolic) emits
the same spec shape, so every strategy runs through one backtester, one
adversarial suite and one DNA store. Signals at bar i use data up to and
including bar i; the backtester fills them no earlier than bar i+1's open.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

import numpy as np

from research.discovery import chart
from research.discovery.bars import Bars, align_closed, resample
from research.discovery.discovery import eval_expr, expr_size, symbolize
from research.discovery.features import FEATURES

MAX_CONDITIONS = 6
MAX_COMPLEXITY = 24

EVENT_SOURCES = {
    "bos_bull": "structure",
    "bos_bear": "structure",
    "choch_bull": "structure",
    "choch_bear": "structure",
    "sweep_high": "structure",
    "sweep_low": "structure",
    "fvg_bull": "fvg",
    "fvg_bear": "fvg",
    "order_block_bull": "order_blocks",
    "order_block_bear": "order_blocks",
    "rsi_div_bull": "divergence",
    "rsi_div_bear": "divergence",
    "wyckoff_spring": "wyckoff",
    "wyckoff_upthrust": "wyckoff",
    "engulfing_bull": "price_action",
    "engulfing_bear": "price_action",
    "pin_bar_bull": "price_action",
    "pin_bar_bear": "price_action",
    "equal_highs": "equal_levels",
    "equal_lows": "equal_levels",
}

OPS = {">", "<", "cross_above", "cross_below"}


class StrategyError(ValueError):
    pass


def canonical(spec: dict[str, Any]) -> str:
    body = {k: v for k, v in spec.items() if k not in ("name", "notes")}
    return json.dumps(body, sort_keys=True, separators=(",", ":"), default=float)


def fingerprint(spec: dict[str, Any]) -> str:
    return hashlib.sha256(canonical(spec).encode()).hexdigest()[:24]


def complexity(spec: dict[str, Any]) -> int:
    total = 0
    for side in ("long_when", "short_when"):
        for cond in spec.get(side, []):
            total += 1
            if "expression" in cond:
                total += expr_size(cond["expression"])
            if "weights" in cond:
                total += len(cond["weights"])
            if "value" in cond:
                total += 1
            if "policy" in cond:
                total += sum(1 for a in cond["policy"]["actions"].values() if a)
            if "finding" in cond:
                total += len(cond["finding"].get("structure_spec", {}).get("coefficients", []))
    total += len(spec.get("exit", {}))
    total += len(spec.get("filters", {}))
    return total


def validate(spec: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(spec, dict):
        raise StrategyError("spec must be an object")
    long_when = spec.get("long_when", [])
    short_when = spec.get("short_when", [])
    if not long_when and not short_when:
        raise StrategyError("a strategy needs long_when or short_when conditions")
    for side in (long_when, short_when):
        if len(side) > MAX_CONDITIONS:
            raise StrategyError(f"at most {MAX_CONDITIONS} conditions per side")
        for cond in side:
            _validate_condition(cond)
    ex = spec.get("exit")
    if not isinstance(ex, dict):
        raise StrategyError("exit is required")
    stop = float(ex.get("stop_atr", 0))
    target = float(ex.get("target_atr", 0))
    hold = int(ex.get("max_bars", 0))
    if not (0.1 <= stop <= 20) or not (0.1 <= target <= 40) or not (1 <= hold <= 2000):
        raise StrategyError(
            "exit needs stop_atr in [0.1, 20], target_atr in [0.1, 40], max_bars in [1, 2000]"
        )
    filt = spec.get("filters", {})
    if "htf_trend" in filt and str(filt["htf_trend"]).upper() not in ("H1", "H4", "D1"):
        raise StrategyError("htf_trend filter must be H1, H4 or D1")
    c = complexity(spec)
    if c > MAX_COMPLEXITY:
        raise StrategyError(f"complexity {c} exceeds the limit {MAX_COMPLEXITY}")
    return spec


def _validate_condition(cond: dict[str, Any]) -> None:
    if not isinstance(cond, dict):
        raise StrategyError("condition must be an object")
    if "feature" in cond:
        if cond["feature"] not in FEATURES:
            raise StrategyError(f"unknown feature {cond['feature']}")
        if cond.get("op") not in OPS:
            raise StrategyError(f"op must be one of {sorted(OPS)}")
        if "ref" in cond:
            if cond["ref"] not in FEATURES:
                raise StrategyError(f"unknown feature {cond['ref']}")
        elif cond["op"] in ("cross_above", "cross_below"):
            raise StrategyError("cross conditions need ref")
        elif not isinstance(cond.get("value"), (int, float)):
            raise StrategyError("comparison needs a numeric value or a ref feature")
    elif "event" in cond:
        if cond["event"] not in EVENT_SOURCES:
            raise StrategyError(f"unknown event {cond['event']}")
    elif "sequence" in cond:
        if (
            not isinstance(cond["sequence"], str)
            or not set(cond["sequence"]) <= set("UDF")
            or not 1 <= len(cond["sequence"]) <= 6
        ):
            raise StrategyError("sequence must be 1-6 letters from U, D, F")
    elif "regime" in cond:
        if cond["regime"] not in ("trend", "volatility") or cond.get("eq") not in (-1, 0, 1, 2):
            raise StrategyError("regime condition needs regime trend|volatility and eq")
    elif "policy" in cond:
        pol = cond["policy"]
        if not isinstance(pol, dict) or "rsi_bins" not in pol or "actions" not in pol:
            raise StrategyError("policy condition needs rsi_bins and actions")
        if cond.get("action") not in (-1, 1):
            raise StrategyError("policy condition needs action 1 or -1")
    elif "finding" in cond:
        # M15: a verified Infinity equation with frozen coefficients
        # (``research.infinity.signal``), imported lazily so this package does
        # not depend on Infinity at import time.
        from research.infinity.signal import SignalError, check

        try:
            check(cond["finding"])
        except SignalError as exc:
            raise StrategyError(str(exc)) from exc
        if cond.get("op") not in (">", "<"):
            raise StrategyError("a finding condition needs op > or <")
        v = cond.get("value")
        if not isinstance(v, (int, float)) or isinstance(v, bool) or v != v:
            raise StrategyError("a finding condition needs a numeric value")
    elif "series" in cond:
        # M24: causal market-state series (flow, entropy, DFA), see series.py.
        from research.discovery.series import SERIES

        if cond["series"] not in SERIES:
            raise StrategyError(f"unknown series {cond['series']}; known: {list(SERIES)}")
        if cond.get("op") not in (">", "<"):
            raise StrategyError("a series condition needs op > or <")
        v = cond.get("value")
        if not isinstance(v, (int, float)) or isinstance(v, bool) or v != v:
            raise StrategyError("a series condition needs a numeric value")
    elif "expression" in cond or "weights" in cond:
        for key in ("features", "mu", "sd", "threshold"):
            if key not in cond:
                raise StrategyError(f"model condition needs {key}")
        for f in cond["features"]:
            if f not in FEATURES:
                raise StrategyError(f"unknown feature {f}")
    else:
        raise StrategyError(f"unrecognised condition {cond}")


class Context:
    """Lazily computed, causally aligned inputs for condition evaluation."""

    def __init__(self, bars: Bars) -> None:
        self.bars = bars
        self._feat: dict[str, np.ndarray] = {}
        self._events: dict[str, np.ndarray] = {}
        self._sym: np.ndarray | None = None
        self._reg: dict[str, np.ndarray] | None = None
        self._htf: dict[str, np.ndarray] = {}
        self._finding: dict[str, np.ndarray] = {}
        self._series: dict[str, np.ndarray] = {}

    def series(self, name: str) -> np.ndarray:
        if name not in self._series:
            from research.discovery.series import SeriesError, values

            try:
                self._series[name] = values(name, self.bars)
            except SeriesError as exc:
                raise StrategyError(str(exc)) from exc
        return self._series[name]

    def finding(self, sig: dict[str, Any]) -> np.ndarray:
        key = json.dumps(sig, sort_keys=True, default=float)
        if key not in self._finding:
            from research.infinity.signal import values

            self._finding[key] = values(sig, self.bars)
        return self._finding[key]

    def feature(self, name: str) -> np.ndarray:
        if name not in self._feat:
            self._feat[name] = FEATURES[name](self.bars)
        return self._feat[name]

    def event(self, name: str) -> np.ndarray:
        if name not in self._events:
            source = EVENT_SOURCES[name]
            for e in chart.DETECTORS[source](self.bars, {}):
                arr = self._events.setdefault(e.name, np.zeros(len(self.bars), dtype=bool))
                arr[e.confirm] = True
            for ev_name, src in EVENT_SOURCES.items():
                if src == source:
                    self._events.setdefault(ev_name, np.zeros(len(self.bars), dtype=bool))
        return self._events[name]

    def sequence(self, word: str) -> np.ndarray:
        if self._sym is None:
            self._sym = symbolize(self.bars)
        n = len(word)
        out = np.zeros(len(self.bars), dtype=bool)
        joined = self._sym
        for i in range(n - 1, len(joined)):
            out[i] = "".join(joined[i - n + 1 : i + 1]) == word
        return out

    def regime(self, kind: str) -> np.ndarray:
        if self._reg is None:
            self._reg = chart.regimes(self.bars)
        return self._reg[kind]

    def htf_trend(self, timeframe: str) -> np.ndarray:
        tf = timeframe.upper()
        if tf not in self._htf:
            if tf == self.bars.timeframe:
                _, trend = chart.structure(self.bars)
                self._htf[tf] = trend
            else:
                htf = resample(self.bars, tf)
                _, trend = chart.structure(htf)
                mapping = align_closed(htf, self.bars)
                self._htf[tf] = np.where(mapping >= 0, trend[np.clip(mapping, 0, None)], 0)
        return self._htf[tf]


def _condition(ctx: Context, cond: dict[str, Any]) -> np.ndarray:
    n = len(ctx.bars)
    if "feature" in cond:
        x = ctx.feature(cond["feature"])
        y = ctx.feature(cond["ref"]) if "ref" in cond else np.full(n, float(cond["value"]))
        with np.errstate(invalid="ignore"):
            if cond["op"] == ">":
                return np.nan_to_num(x > y, nan=False).astype(bool)
            if cond["op"] == "<":
                return np.nan_to_num(x < y, nan=False).astype(bool)
            prev = np.concatenate(([np.nan], x[:-1] - y[:-1]))
            cur = x - y
            if cond["op"] == "cross_above":
                return (prev <= 0) & (cur > 0)
            return (prev >= 0) & (cur < 0)
    if "finding" in cond:
        x = ctx.finding(cond["finding"])
        with np.errstate(invalid="ignore"):
            hit = x > cond["value"] if cond["op"] == ">" else x < cond["value"]
        return np.nan_to_num(hit, nan=False).astype(bool)
    if "series" in cond:
        x = ctx.series(cond["series"])
        with np.errstate(invalid="ignore"):
            hit = x > cond["value"] if cond["op"] == ">" else x < cond["value"]
        return np.nan_to_num(hit, nan=False).astype(bool)
    if "event" in cond:
        return ctx.event(cond["event"])
    if "sequence" in cond:
        return ctx.sequence(cond["sequence"])
    if "regime" in cond:
        return ctx.regime(cond["regime"]) == cond["eq"]
    if "policy" in cond:
        return policy_actions(ctx, cond["policy"]) == cond["action"]
    cols = {}
    for i, f in enumerate(cond["features"]):
        cols[f] = (ctx.feature(f) - cond["mu"][i]) / (cond["sd"][i] or 1.0)
    with np.errstate(all="ignore"):
        if "expression" in cond:
            val = eval_expr(cond["expression"], cols)
        else:
            w = np.asarray(cond["weights"], dtype=float)
            x = np.column_stack([cols[f] for f in cond["features"]])
            val = 1 / (1 + np.exp(-(x @ w[1:] + w[0])))
    return np.nan_to_num(val, nan=-np.inf) > cond["threshold"]


def policy_state(ctx: Context, rsi_bins: list[float]) -> np.ndarray:
    """State key "rsi_bucket,trend" for the tabular RL research policy."""
    r = ctx.feature("rsi14")
    bucket = np.digitize(np.nan_to_num(r, nan=50.0), rsi_bins)
    trend = ctx.regime("trend")
    return np.array([f"{b},{t}" for b, t in zip(bucket, trend, strict=True)])


def policy_actions(ctx: Context, policy: dict[str, Any]) -> np.ndarray:
    states = policy_state(ctx, policy["rsi_bins"])
    table = policy["actions"]
    out = np.array([int(table.get(s, 0)) for s in states])
    out[~np.isfinite(ctx.feature("rsi14"))] = 0
    return out


def signals(
    spec: dict[str, Any], bars: Bars, ctx: Context | None = None
) -> tuple[np.ndarray, np.ndarray]:
    """(long, short) boolean arrays evaluated at each bar's close."""
    validate(spec)
    ctx = ctx or Context(bars)
    n = len(bars)
    out = []
    for side in ("long_when", "short_when"):
        conds = spec.get(side, [])
        mask = np.ones(n, dtype=bool) if conds else np.zeros(n, dtype=bool)
        for cond in conds:
            mask &= _condition(ctx, cond)
        out.append(mask)
    long_sig, short_sig = out
    htf = spec.get("filters", {}).get("htf_trend")
    if htf:
        trend = ctx.htf_trend(str(htf))
        long_sig &= trend == 1
        short_sig &= trend == -1
    return long_sig, short_sig
