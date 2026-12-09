"""Independent, deterministic risk engine (Phase 13 section 8).

It may reject any trade or strategy whatever its research results. Every
limit must be configured: a profile with a missing limit is invalid, and
an invalid profile rejects everything (fail closed). A model or research
agent cannot change a profile; changes are new immutable versions written
by an operator through the store.

Money values are in the account currency. A position's value per lot is
``price * tick_value / tick_size`` (the account-currency value of a one-unit
price move times the price), so no exchange rate is invented.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from research.trading.contracts import SymbolSpec, normalize_volume

PROFILE_LIMITS: dict[str, tuple[float, float]] = {
    "max_risk_per_trade": (1e-5, 0.05),  # fraction of equity at the stop
    "max_open_risk": (1e-5, 0.2),  # sum of stop risk of open positions
    "max_daily_loss": (1e-4, 0.5),  # fraction of the day's starting equity
    "max_weekly_loss": (1e-4, 0.5),
    "max_drawdown": (1e-3, 0.9),  # from the equity peak
    "max_exposure_per_instrument": (1e-3, 100.0),  # notional / equity
    "max_correlated_exposure": (1e-3, 100.0),  # correlation-aware notional / equity
    "max_positions": (1, 100),
    "min_margin_level": (0, 1e5),  # percent, equity / used margin * 100
    "min_free_margin": (0, 1.0),  # fraction of equity that must stay free
    "max_leverage": (0.01, 500.0),  # gross notional / equity
    "max_consecutive_losses": (1, 1000),
    "max_execution_failures": (1, 1000),
    "max_price_age_s": (0.5, 86_400 * 7),
    "max_account_age_s": (0.5, 86_400 * 7),
    "max_spread_multiple": (1.0, 100.0),  # current spread / typical spread
}


class RiskConfigError(ValueError):
    pass


def validate_profile(body: dict[str, Any]) -> dict[str, Any]:
    """All limits are required. Raises with every problem listed."""
    if not isinstance(body, dict):
        raise RiskConfigError("a risk profile must be an object")
    problems = []
    unknown = set(body) - set(PROFILE_LIMITS)
    if unknown:
        problems.append(f"unknown limits {sorted(unknown)}")
    for k, (lo, hi) in PROFILE_LIMITS.items():
        v = body.get(k)
        if v is None:
            problems.append(f"{k} is required (no default: missing limits fail closed)")
        elif (
            isinstance(v, bool)
            or not isinstance(v, (int, float))
            or not math.isfinite(v)
            or not lo <= v <= hi
        ):
            problems.append(f"{k} must be in [{lo}, {hi}]")
    if problems:
        raise RiskConfigError("; ".join(problems))
    return body


def value_per_lot(price: float, spec: SymbolSpec) -> float | None:
    if spec.tick_size is None or spec.tick_value is None:
        return None
    return price * spec.tick_value / spec.tick_size


def loss_per_lot(entry: float, stop: float, spec: SymbolSpec) -> float | None:
    if spec.tick_size is None or spec.tick_value is None:
        return None
    return abs(entry - stop) / spec.tick_size * spec.tick_value


def size(
    sizing: dict[str, Any],
    *,
    equity: float,
    entry: float,
    stop: float,
    atr: float | None,
    spec: SymbolSpec,
) -> dict[str, Any]:
    """Lots for one order, normalised to the symbol's volume step."""
    mode = sizing["mode"]
    lpl = loss_per_lot(entry, stop, spec)
    if lpl is None or lpl <= 0:
        return {"volume": 0.0, "reason": "stop distance or tick value unavailable"}
    if mode == "fixed_volume":
        raw = float(sizing["volume"])
    elif mode in ("fixed_fractional", "volatility"):
        raw = equity * float(sizing["risk_fraction"]) / lpl
    elif mode == "percent_equity":
        vpl = value_per_lot(entry, spec)
        if not vpl:
            return {"volume": 0.0, "reason": "value per lot unavailable"}
        raw = equity * float(sizing["percent"]) / vpl
    else:
        return {"volume": 0.0, "reason": f"unknown sizing mode {mode}"}
    vol, why = normalize_volume(raw, spec)
    return {
        "volume": vol,
        "raw_volume": raw,
        "risk_cash": vol * lpl,
        "reason": why,
    }


@dataclass
class AccountState:
    equity: float | None
    balance: float | None
    margin_used: float | None
    free_margin: float | None
    as_of: float | None
    day_start_equity: float | None
    week_start_equity: float | None
    peak_equity: float | None
    consecutive_losses: int = 0
    execution_failures: int = 0


@dataclass
class OrderIntent:
    symbol: str
    direction: int  # +1 buy, -1 sell
    entry: float
    stop: float
    target: float | None
    volume: float
    strategy_version: str
    account_id: str


@dataclass
class MarketState:
    bid: float | None
    ask: float | None
    as_of: float | None
    market_open: bool | None  # None = unknown, rejected
    typical_spread: float | None = None


@dataclass
class RiskContext:
    now: float
    account: AccountState
    positions: list[dict[str, Any]]
    market: MarketState
    spec: SymbolSpec
    kill: dict[str, bool] = field(default_factory=dict)  # scope -> engaged
    correlations: dict[tuple[str, str], float] = field(default_factory=dict)
    strategy_limits: dict[str, Any] = field(default_factory=dict)


def evaluate(profile: dict[str, Any] | None, intent: OrderIntent, ctx: RiskContext) -> dict:
    """Pre-trade check. Every check is reported; any failure rejects."""
    from research.trading import portfolio

    checks: list[dict[str, Any]] = []

    def add(name: str, ok: bool, **detail: Any) -> None:
        checks.append({"check": name, "passed": bool(ok), **detail})

    def done() -> dict[str, Any]:
        failed = [c["check"] for c in checks if not c["passed"]]
        return {
            "approved": not failed,
            "decision": "approved" if not failed else "rejected",
            "failed": failed,
            "checks": checks,
        }

    try:
        validate_profile(profile or {})
    except RiskConfigError as exc:
        add("risk_profile", False, reason=str(exc))
        return done()
    p = profile or {}
    a, m, spec = ctx.account, ctx.market, ctx.spec
    engaged = sorted(k for k, v in ctx.kill.items() if v)
    add("kill_switch", not engaged, engaged=engaged)
    add("market_open", m.market_open is True, state=m.market_open)
    missing_acct = [
        k
        for k in ("equity", "balance", "as_of", "day_start_equity", "week_start_equity")
        if getattr(a, k) is None
    ]
    add("account_state_available", not missing_acct, unavailable=missing_acct)
    if missing_acct:
        return done()
    assert a.equity is not None and a.as_of is not None
    acct_age = ctx.now - a.as_of
    add("account_state_fresh", acct_age <= p["max_account_age_s"], age_s=round(acct_age, 3))
    if m.bid is None or m.ask is None or m.as_of is None:
        add("price_available", False, reason="no executable bid/ask")
        return done()
    age = ctx.now - m.as_of
    add("price_fresh", age <= p["max_price_age_s"], age_s=round(age, 3))
    spread = m.ask - m.bid
    add("spread_non_negative", spread >= 0, spread=spread)
    if m.typical_spread:
        mult = spread / m.typical_spread
        add("spread_normal", mult <= p["max_spread_multiple"], multiple=round(mult, 3))
    else:
        add("spread_normal", False, reason="no typical spread to compare against")
    lim_sp = ctx.strategy_limits.get("max_spread_points")
    if lim_sp is not None and spec.point:
        add(
            "strategy_spread_limit",
            spread / spec.point <= lim_sp,
            spread_points=spread / spec.point,
        )
    missing_spec = spec.missing()
    add("symbol_spec_available", not missing_spec, unavailable=missing_spec)
    if missing_spec:
        return done()
    # Stop distance against the broker minimum (stops_level, in points).
    dist = abs(intent.entry - intent.stop)
    if spec.stops_level is None or spec.point is None:
        add("stop_distance", False, reason="stops_level or point unavailable")
    else:
        need = spec.stops_level * spec.point
        side_ok = (
            (intent.stop < intent.entry) if intent.direction == 1 else (intent.stop > intent.entry)
        )
        add("stop_distance", dist > 0 and dist >= need and side_ok, distance=dist, minimum=need)
    vol, why = normalize_volume(intent.volume, spec)
    add(
        "volume_valid",
        why is None and abs(vol - intent.volume) < 1e-9,
        volume=intent.volume,
        reason=why,
    )
    lpl = loss_per_lot(intent.entry, intent.stop, spec) or 0.0
    risk_cash = intent.volume * lpl
    per_trade = min(p["max_risk_per_trade"], ctx.strategy_limits.get("max_risk_per_trade", 1.0))
    add(
        "risk_per_trade",
        risk_cash <= per_trade * a.equity + 1e-9,
        risk=round(risk_cash / a.equity, 6),
        limit=per_trade,
    )
    open_risk = sum(float(x.get("risk_cash", 0.0)) for x in ctx.positions)
    add(
        "open_risk",
        open_risk + risk_cash <= p["max_open_risk"] * a.equity + 1e-9,
        after=round((open_risk + risk_cash) / a.equity, 6),
        limit=p["max_open_risk"],
    )
    max_pos = min(p["max_positions"], ctx.strategy_limits.get("max_open_positions", 10**6))
    add(
        "max_positions",
        len(ctx.positions) + 1 <= max_pos,
        after=len(ctx.positions) + 1,
        limit=max_pos,
    )
    assert a.day_start_equity and a.week_start_equity
    day_loss = max(0.0, (a.day_start_equity - a.equity) / a.day_start_equity)
    day_lim = min(p["max_daily_loss"], ctx.strategy_limits.get("max_daily_loss", 1.0))
    add("daily_loss", day_loss < day_lim, loss=round(day_loss, 6), limit=day_lim)
    week_loss = max(0.0, (a.week_start_equity - a.equity) / a.week_start_equity)
    add(
        "weekly_loss",
        week_loss < p["max_weekly_loss"],
        loss=round(week_loss, 6),
        limit=p["max_weekly_loss"],
    )
    peak = a.peak_equity or a.equity
    dd = max(0.0, (peak - a.equity) / peak)
    dd_lim = min(p["max_drawdown"], ctx.strategy_limits.get("max_drawdown", 1.0))
    add("drawdown", dd < dd_lim, drawdown=round(dd, 6), limit=dd_lim)
    add(
        "consecutive_losses",
        a.consecutive_losses < p["max_consecutive_losses"],
        losses=a.consecutive_losses,
        limit=p["max_consecutive_losses"],
    )
    add(
        "execution_failures",
        a.execution_failures < p["max_execution_failures"],
        failures=a.execution_failures,
        limit=p["max_execution_failures"],
    )
    price = intent.entry
    vpl = value_per_lot(price, spec) or 0.0
    new_pos = {
        "symbol": intent.symbol,
        "direction": intent.direction,
        "volume": intent.volume,
        "notional": intent.volume * vpl,
        "risk_cash": risk_cash,
        "currency_base": spec.currency_base,
        "currency_profit": spec.currency_profit,
        "asset_class": spec.asset_class,
    }
    expo = portfolio.exposure(ctx.positions + [new_pos], a.equity, ctx.correlations)
    inst = abs(expo["by_instrument"].get(intent.symbol, 0.0))
    add(
        "instrument_exposure",
        inst <= p["max_exposure_per_instrument"],
        exposure=round(inst, 6),
        limit=p["max_exposure_per_instrument"],
    )
    add(
        "correlated_exposure",
        expo["correlated"] <= p["max_correlated_exposure"],
        exposure=round(expo["correlated"], 6),
        limit=p["max_correlated_exposure"],
        assumption=expo["correlation_assumption"],
    )
    add(
        "leverage",
        expo["gross"] <= p["max_leverage"],
        leverage=round(expo["gross"], 6),
        limit=p["max_leverage"],
    )
    if spec.margin_per_lot is None or a.margin_used is None or a.free_margin is None:
        add("margin", False, reason="margin per lot or account margin unavailable")
    else:
        need = intent.volume * spec.margin_per_lot
        used = a.margin_used + need
        free_after = a.free_margin - need
        level = a.equity / used * 100 if used > 0 else math.inf
        add(
            "margin",
            free_after >= p["min_free_margin"] * a.equity and level >= p["min_margin_level"],
            free_after=round(free_after, 2),
            margin_level=None if math.isinf(level) else round(level, 2),
        )
    return done()


def strategy_gate(profile: dict[str, Any] | None, package: dict[str, Any]) -> list[str]:
    """Reasons a strategy cannot run under a profile (empty = compatible)."""
    try:
        validate_profile(profile or {})
    except RiskConfigError as exc:
        return [str(exc)]
    p = profile or {}
    r = []
    s = package["sizing"]
    if (
        s["mode"] in ("fixed_fractional", "volatility")
        and s["risk_fraction"] > p["max_risk_per_trade"]
    ):
        r.append(
            f"strategy risks {s['risk_fraction']} per trade; "
            f"the profile allows {p['max_risk_per_trade']}"
        )
    if package["risk_limits"]["max_risk_per_trade"] > p["max_risk_per_trade"]:
        r.append("the strategy's own per-trade limit exceeds the profile")
    return r
