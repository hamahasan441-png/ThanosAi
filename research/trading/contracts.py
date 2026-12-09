"""Typed contracts: symbol specifications and the strategy package.

A strategy package is data. Its rule is a Phase 08 strategy spec (fixed
features, events and operators; no code), and everything an execution
needs is declared next to it: instruments, timeframes, sessions, sizing,
cost and latency assumptions, required data capabilities, risk limits,
failure conditions and provenance. The version is the SHA-256 of the
canonical body, so any material change is a new version.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import asdict, dataclass
from typing import Any

from research.discovery.strategy import StrategyError, fingerprint, validate
from research.trading import capabilities

SCHEMA = "thanos.strategy_package/1"
SIZING_MODES = ("fixed_fractional", "percent_equity", "fixed_volume", "volatility")
TIMEFRAMES = ("M1", "M5", "M15", "M30", "H1", "H4", "D1")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_SYMBOL = re.compile(r"^[A-Z0-9][A-Z0-9._-]{1,23}$")
_NAME = re.compile(r"^[\w .:/()+-]{1,80}$")

PACKAGE_KEYS = {
    "schema",
    "name",
    "parent_version",
    "rule",
    "management",
    "instruments",
    "timeframes",
    "sessions",
    "sizing",
    "costs",
    "required_capabilities",
    "risk_limits",
    "failure_conditions",
    "tuning",
    "provenance",
    "limitations",
}
REQUIRED_KEYS = PACKAGE_KEYS - {"parent_version", "management", "sessions", "tuning"}
PROVENANCE_KEYS = {
    "source_records",
    "datasets",
    "code_version",
    "algorithm_versions",
    "seed",
    "discovery_series",
    "experiments",
}
STRATEGY_LIMIT_KEYS = {
    "max_risk_per_trade",
    "max_open_positions",
    "max_daily_loss",
    "max_drawdown",
    "max_spread_points",
}
FAILURE_KEYS = {"max_drawdown", "max_consecutive_losses", "min_expectancy_r", "min_trades"}
MAX_TUNING_COMBINATIONS = 16


class PackageError(ValueError):
    """A package that cannot be loaded. ``reasons`` lists every problem."""

    def __init__(self, reasons: list[str]) -> None:
        super().__init__("; ".join(reasons))
        self.reasons = reasons


def canonical(body: dict[str, Any]) -> str:
    return json.dumps(body, sort_keys=True, separators=(",", ":"), default=float)


def package_version(body: dict[str, Any]) -> str:
    return hashlib.sha256(canonical(body).encode()).hexdigest()


def _num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _in(v: Any, lo: float, hi: float) -> bool:
    return _num(v) and lo <= float(v) <= hi


def validate_package(body: Any) -> dict[str, Any]:
    """Return the package if it can be loaded; raise ``PackageError`` with
    every reason otherwise. Unknown keys are refused, so a package cannot
    smuggle code, URLs or extra instructions."""
    if not isinstance(body, dict):
        raise PackageError(["package must be an object"])
    r: list[str] = []
    unknown = set(body) - PACKAGE_KEYS
    if unknown:
        r.append(f"unknown keys {sorted(unknown)}")
    missing = REQUIRED_KEYS - set(body)
    if missing:
        r.append(f"missing keys {sorted(missing)}")
    if body.get("schema") != SCHEMA:
        r.append(f"schema must be {SCHEMA}")
    if not isinstance(body.get("name"), str) or not _NAME.match(body.get("name", "")):
        r.append("name must be 1-80 plain characters")
    pv = body.get("parent_version")
    if pv is not None and (not isinstance(pv, str) or not _HEX64.match(pv)):
        r.append("parent_version must be a package version (64 hex)")
    try:
        validate(body.get("rule"))
    except StrategyError as exc:
        r.append(f"rule: {exc}")
    mg = body.get("management") or {}
    if not isinstance(mg, dict) or set(mg) - {"trailing_atr", "break_even_r"}:
        r.append("management allows only trailing_atr and break_even_r")
    else:
        if mg.get("trailing_atr") is not None and not _in(mg["trailing_atr"], 0.1, 20):
            r.append("management.trailing_atr must be in [0.1, 20]")
        if mg.get("break_even_r") is not None and not _in(mg["break_even_r"], 0.1, 20):
            r.append("management.break_even_r must be in [0.1, 20]")
    ins = body.get("instruments")
    if (
        not isinstance(ins, list)
        or not ins
        or not all(isinstance(s, str) and _SYMBOL.match(s) for s in ins)
    ):
        r.append("instruments must be a non-empty list of symbols")
    tfs = body.get("timeframes")
    if not isinstance(tfs, list) or not tfs or not all(t in TIMEFRAMES for t in tfs):
        r.append(f"timeframes must be a non-empty subset of {TIMEFRAMES}")
    ses = body.get("sessions")
    if ses is not None:
        hours = ses.get("utc_hours") if isinstance(ses, dict) else None
        if (
            not isinstance(hours, list)
            or not hours
            or set(ses) - {"utc_hours", "weekdays"}
            or not all(isinstance(h, int) and 0 <= h <= 23 for h in hours)
        ):
            r.append("sessions.utc_hours must list hours 0-23")
        wd = ses.get("weekdays") if isinstance(ses, dict) else None
        if wd is not None and (
            not isinstance(wd, list) or not all(isinstance(d, int) and 0 <= d <= 6 for d in wd)
        ):
            r.append("sessions.weekdays must list days 0 (Monday) to 6")
    r += _sizing(body.get("sizing"))
    r += _costs(body.get("costs"))
    req = body.get("required_capabilities")
    if not isinstance(req, list) or "OHLC" not in (req or []):
        r.append("required_capabilities must be a list that includes OHLC")
    else:
        r += [x for x in capabilities.check(req, list(capabilities.LEVELS)) if "unknown" in x]
    rl = body.get("risk_limits")
    if not isinstance(rl, dict) or set(rl) - STRATEGY_LIMIT_KEYS:
        r.append(f"risk_limits allows only {sorted(STRATEGY_LIMIT_KEYS)}")
    elif "max_risk_per_trade" not in rl or not _in(rl["max_risk_per_trade"], 1e-5, 0.05):
        r.append("risk_limits.max_risk_per_trade is required, in (0, 0.05]")
    else:
        for k, (lo, hi) in {
            "max_open_positions": (1, 50),
            "max_daily_loss": (1e-4, 0.5),
            "max_drawdown": (1e-3, 0.9),
            "max_spread_points": (0, 1e6),
        }.items():
            if k in rl and not _in(rl[k], lo, hi):
                r.append(f"risk_limits.{k} must be in [{lo}, {hi}]")
    fc = body.get("failure_conditions")
    if not isinstance(fc, dict) or not fc or set(fc) - FAILURE_KEYS:
        r.append(f"failure_conditions needs at least one of {sorted(FAILURE_KEYS)}, nothing else")
    elif not all(_num(v) for v in fc.values()):
        r.append("failure_conditions values must be numbers")
    r += _tuning(body.get("tuning"), body.get("rule"))
    r += _provenance(body.get("provenance"))
    lim = body.get("limitations")
    if not isinstance(lim, list) or not lim or not all(isinstance(x, str) for x in lim):
        r.append("limitations must state at least one known limitation")
    if r:
        raise PackageError(r)
    return body


def _sizing(s: Any) -> list[str]:
    if not isinstance(s, dict) or s.get("mode") not in SIZING_MODES:
        return [f"sizing.mode must be one of {SIZING_MODES}"]
    mode = s["mode"]
    allowed = {"mode", "risk_fraction", "volume", "percent", "target_vol_atr"}
    if set(s) - allowed:
        return [f"sizing allows only {sorted(allowed)}"]
    if mode == "fixed_fractional" and not _in(s.get("risk_fraction"), 1e-5, 0.05):
        return ["fixed_fractional sizing needs risk_fraction in (0, 0.05]"]
    if mode == "percent_equity" and not _in(s.get("percent"), 1e-4, 1.0):
        return ["percent_equity sizing needs percent (notional / equity) in (0, 1]"]
    if mode == "fixed_volume" and not _in(s.get("volume"), 1e-4, 100):
        return ["fixed_volume sizing needs volume in lots"]
    if mode == "volatility" and (
        not _in(s.get("risk_fraction"), 1e-5, 0.05) or not _in(s.get("target_vol_atr"), 0.1, 20)
    ):
        return ["volatility sizing needs risk_fraction and target_vol_atr"]
    return []


def _costs(c: Any) -> list[str]:
    keys = {"spread", "commission_per_lot", "slippage_points", "latency_ms", "swap_per_lot_day"}
    if not isinstance(c, dict) or set(c) - keys:
        return [f"costs allows only {sorted(keys)}"]
    r = []
    sp = c.get("spread")
    if sp != "observed" and not _in(sp, 0, 1e6):
        r.append("costs.spread must be 'observed' or a price distance >= 0")
    for k in ("commission_per_lot", "slippage_points", "latency_ms"):
        if not _in(c.get(k), 0, 1e7):
            r.append(f"costs.{k} is required and >= 0")
    if "swap_per_lot_day" in c and not _num(c["swap_per_lot_day"]):
        r.append("costs.swap_per_lot_day must be a number")
    return r


def _tuning(t: Any, rule: Any) -> list[str]:
    if t is None:
        return []
    if not isinstance(t, dict) or not t:
        return ["tuning must map exit parameters to candidate values"]
    total = 1
    for k, vals in t.items():
        if k not in ("exit.stop_atr", "exit.target_atr", "exit.max_bars"):
            return [
                f"tuning may only vary exit.stop_atr, exit.target_atr or exit.max_bars, not {k}"
            ]
        if not isinstance(vals, list) or not 1 <= len(vals) <= 8 or not all(_num(v) for v in vals):
            return [f"tuning {k} needs 1-8 numeric values"]
        total *= len(vals)
    if total > MAX_TUNING_COMBINATIONS:
        return [f"tuning has {total} combinations; at most {MAX_TUNING_COMBINATIONS}"]
    return []


def _provenance(p: Any) -> list[str]:
    if not isinstance(p, dict):
        return ["provenance is required"]
    r = []
    missing = PROVENANCE_KEYS - set(p)
    if missing:
        r.append(f"provenance is missing {sorted(missing)}")
    if set(p) - PROVENANCE_KEYS:
        r.append(f"provenance has unknown keys {sorted(set(p) - PROVENANCE_KEYS)}")
    if not p.get("source_records") or not all(isinstance(x, str) for x in p["source_records"]):
        r.append("provenance.source_records must name the research records")
    ds = p.get("datasets")
    if not isinstance(ds, list) or not ds:
        r.append("provenance.datasets must list the datasets and their hashes")
    else:
        for d in ds:
            if (
                not isinstance(d, dict)
                or not isinstance(d.get("label"), str)
                or not _HEX64.match(str(d.get("hash", "")))
            ):
                r.append("each provenance dataset needs a label and a 64-hex content hash")
                break
    if not isinstance(p.get("code_version"), str) or not p.get("code_version"):
        r.append("provenance.code_version is required")
    if not isinstance(p.get("algorithm_versions"), dict) or not p.get("algorithm_versions"):
        r.append("provenance.algorithm_versions is required")
    if not isinstance(p.get("seed"), int) or isinstance(p.get("seed"), bool):
        r.append("provenance.seed must be an integer")
    if p.get("discovery_series") not in ("historical", "synthetic"):
        r.append("provenance.discovery_series must be historical or synthetic")
    if not isinstance(p.get("experiments"), list):
        r.append("provenance.experiments must be a list (it may be empty)")
    return r


def rule_fingerprint(body: dict[str, Any]) -> str:
    return fingerprint(body["rule"])


# ------------------------------------------------------------- symbol spec
@dataclass(frozen=True)
class SymbolSpec:
    """Broker symbol properties. ``None`` means unavailable, never zero.

    ``tick_value`` is the profit in account currency of one ``tick_size``
    move for one lot. ``stops_level`` and ``freeze_level`` are in points.
    """

    symbol: str
    source: str  # "mt5", "operator_declared"
    as_of: float
    digits: int | None = None
    point: float | None = None
    tick_size: float | None = None
    tick_value: float | None = None
    contract_size: float | None = None
    volume_min: float | None = None
    volume_max: float | None = None
    volume_step: float | None = None
    stops_level: int | None = None
    freeze_level: int | None = None
    margin_per_lot: float | None = None
    currency_base: str | None = None
    currency_profit: str | None = None
    currency_margin: str | None = None
    asset_class: str | None = None

    REQUIRED_FOR_SIZING = ("tick_size", "tick_value", "volume_min", "volume_max", "volume_step")

    def missing(self, fields: tuple[str, ...] | None = None) -> list[str]:
        return [f for f in (fields or self.REQUIRED_FOR_SIZING) if getattr(self, f) is None]

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["unavailable"] = [k for k, v in d.items() if v is None]
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> SymbolSpec:
        known = {f for f in cls.__dataclass_fields__}
        clean = {k: v for k, v in d.items() if k in known}
        for k in ("tick_size", "tick_value", "contract_size", "volume_min", "volume_max"):
            v = clean.get(k)
            if v is not None and (not _num(v) or float(v) <= 0):
                raise ValueError(f"{k} must be positive or absent")
        if clean.get("volume_step") is not None and (
            not _num(clean["volume_step"]) or clean["volume_step"] <= 0
        ):
            raise ValueError("volume_step must be positive or absent")
        if not _SYMBOL.match(str(clean.get("symbol", ""))):
            raise ValueError("symbol is invalid")
        return cls(**clean)


def normalize_volume(volume: float, spec: SymbolSpec) -> tuple[float, str | None]:
    """Round down to the volume step and check the broker limits. Returns
    (volume, None) or (0, reason)."""
    missing = spec.missing(("volume_min", "volume_max", "volume_step"))
    if missing:
        return 0.0, f"symbol spec lacks {missing}"
    assert spec.volume_step and spec.volume_min and spec.volume_max
    steps = math.floor(volume / spec.volume_step + 1e-9)
    v = round(steps * spec.volume_step, 8)
    if v < spec.volume_min:
        return 0.0, f"volume {volume:.6f} is below the minimum {spec.volume_min}"
    return min(v, spec.volume_max), None
