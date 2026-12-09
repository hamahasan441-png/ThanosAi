"""Phase 13: trading intelligence, MT5 bridge, paper trading and risk.

The "planted" series below is a test fixture: a random walk with a known
time-of-day drift, labelled historical only so the eligibility gates can
be exercised end to end. It is not market data and is never stored
outside the test's temporary directory.
"""

from __future__ import annotations

import copy
import dataclasses
import json
import os
import re
import time
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient

from ai.workflows.adapters import Capabilities, build_registry
from ai.workflows.registry import FORBIDDEN_PERMISSIONS, PERMISSIONS
from ai.workflows.worker import Worker
from app.config.settings import Settings
from app.main import create_app
from research.discovery.bars import Bars, synthetic_walk
from research.trading import capabilities, contracts, lifecycle, portfolio, risk, simulator
from research.trading import paper as paper_mod
from research.trading.contracts import PackageError, SymbolSpec, package_version
from research.trading.eligibility import new_version, structure
from research.trading.mt5 import PROTOCOL, REQUEST_TYPES, Bridge, BridgeRefused, sign
from research.trading.paper import PaperEngine, initial_state, report, trades_hash
from research.trading.store import TradingError, TradingStore

LOCAL = ("127.0.0.1", 50000)
REMOTE = ("203.0.113.9", 50000)
SECRET = "test-bridge-secret-0123456789"
ROOT = Path(__file__).resolve().parents[2]
EA = ROOT / "research" / "trading" / "mql5" / "ThanosBridge.mq5"

SPEC = {
    "symbol": "PLANTED",
    "digits": 5,
    "point": 1e-5,
    "tick_size": 1e-5,
    "tick_value": 0.001,
    "contract_size": 100,
    "volume_min": 0.01,
    "volume_max": 100,
    "volume_step": 0.01,
    "stops_level": 0,
    "freeze_level": 0,
    "margin_per_lot": 100.0,
}
LIMITS = {
    "max_risk_per_trade": 0.01,
    "max_open_risk": 0.05,
    "max_daily_loss": 0.05,
    "max_weekly_loss": 0.1,
    "max_drawdown": 0.3,
    "max_exposure_per_instrument": 50,
    "max_correlated_exposure": 50,
    "max_positions": 3,
    "min_margin_level": 0,
    "min_free_margin": 0,
    "max_leverage": 100,
    "max_consecutive_losses": 50,
    "max_execution_failures": 50,
    "max_price_age_s": 7200,
    "max_account_age_s": 7200,
    "max_spread_multiple": 5,
}


def planted(
    n: int = 8000,
    seed: int = 1,
    drift: float = 0.5,
    vol: float = 0.002,
    edge_until: int | None = None,
) -> Bars:
    rng = np.random.default_rng(seed)
    t = 1_600_000_000 - (1_600_000_000 % 86400) + 3600 * np.arange(n)
    hour = (t // 3600) % 24
    on = (hour >= 4) & (hour <= 7)
    if edge_until is not None:
        on &= np.arange(n) < edge_until  # the edge disappears: a regime break
    r = rng.normal(0, vol, n) + np.where(on, drift * vol, 0.0)
    close = 100 * np.exp(np.cumsum(r))
    op = np.concatenate([[100.0], close[:-1]])
    hi = np.maximum(op, close) * (1 + np.abs(rng.normal(0, vol / 2, n)))
    lo = np.minimum(op, close) * (1 - np.abs(rng.normal(0, vol / 2, n)))
    return Bars(
        instrument="PLANTED",
        timeframe="H1",
        t=t,
        open=op,
        high=hi,
        low=lo,
        close=close,
        volume=rng.integers(50, 500, n).astype(float),
        source="test_planted",
        series="historical",
    )


def package(label: str, h: str, **over: Any) -> dict[str, Any]:
    b: dict[str, Any] = {
        "schema": contracts.SCHEMA,
        "name": "planted hour edge",
        "rule": {
            "long_when": [
                {"feature": "hour", "op": ">", "value": 2.5},
                {"feature": "hour", "op": "<", "value": 3.5},
            ],
            "exit": {"stop_atr": 1.5, "target_atr": 2.0, "max_bars": 5},
        },
        "instruments": ["PLANTED"],
        "timeframes": ["H1"],
        "sizing": {"mode": "fixed_fractional", "risk_fraction": 0.005},
        "costs": {"spread": 0.01, "commission_per_lot": 0.0, "slippage_points": 1, "latency_ms": 0},
        "required_capabilities": ["OHLC"],
        "risk_limits": {"max_risk_per_trade": 0.01},
        "failure_conditions": {"max_drawdown": 0.3, "min_trades": 20},
        "provenance": {
            "source_records": ["test"],
            "datasets": [{"label": label, "hash": h}],
            "code_version": "t",
            "algorithm_versions": {"test": "1"},
            "seed": 3,
            "discovery_series": "historical",
            "experiments": [],
        },
        "limitations": ["test fixture: planted edge"],
    }
    b.update(over)
    return b


def _app(tmp_path: Path, workflows: bool = False, **kw: Any) -> Any:
    extra = {"workflow_url": f"sqlite:///{tmp_path / 'wf.db'}"} if workflows else {}
    return create_app(Settings(research_data_path=str(tmp_path / "research"), **extra, **kw))


def _setup(rt: Any, bars: Bars | None = None, disc_n: int = 5000) -> tuple[str, str, dict]:
    full = bars if bars is not None else planted()
    disc = full.slice(0, disc_n)
    dv = rt.datasets.save("planted", disc)
    fv = rt.datasets.save("planted", full)
    rt.store.save_symbol_spec(SPEC, reason="test fixture", actor="t")
    body = package(f"planted@{dv.version}", disc.content_hash())
    return f"planted@{dv.version}", f"planted@{fv.version}", body


def _profile(store: TradingStore, **over: Any) -> dict[str, Any]:
    return store.save_risk_profile("p", LIMITS | over, reason="test", actor="t")


# ------------------------------------------------------------------ settings
def test_settings_keep_live_trading_off_and_check_the_bridge_secret() -> None:
    with pytest.raises(ValueError, match="hard-disabled"):
        Settings(live_trading_enabled=True)
    with pytest.raises(ValueError, match="16 characters"):
        Settings(mt5_bridge_secret="short")
    assert Settings(mt5_bridge_secret="   ").mt5_bridge_secret is None
    s = Settings(mt5_bridge_secret=SECRET)
    assert SECRET not in repr(s) and SECRET not in str(s.model_dump())


# ------------------------------------------------------------------ contracts
def test_package_is_typed_data_and_its_version_is_its_hash() -> None:
    body = package("planted@x", "a" * 64)
    contracts.validate_package(body)
    v = package_version(body)
    assert v == package_version(copy.deepcopy(body))
    changed = copy.deepcopy(body)
    changed["rule"]["exit"]["max_bars"] = 6
    assert package_version(changed) != v
    for bad in (
        body | {"code": "import os"},
        body | {"url": "http://x"},
        body | {"risk_limits": {}},
        body | {"limitations": []},
        body | {"required_capabilities": ["TICK"]},
        body | {"tuning": {"long_when.0.value": [1, 2]}},
    ):
        with pytest.raises(PackageError):
            contracts.validate_package(bad)
    nb = new_version(body, v, name="planted v2")
    assert nb["parent_version"] == v
    with pytest.raises(TradingError, match="no material change"):
        new_version(body, v)


def test_symbol_spec_missing_is_unavailable_not_zero() -> None:
    spec = SymbolSpec(symbol="EURUSD", source="operator_declared", as_of=1.0, point=1e-5)
    d = spec.to_dict()
    assert d["tick_value"] is None and "tick_value" in d["unavailable"]
    assert "tick_size" in spec.missing()
    with pytest.raises(ValueError):
        SymbolSpec.from_dict({"symbol": "EURUSD", "source": "x", "as_of": 1, "tick_size": 0})
    vol, why = contracts.normalize_volume(
        0.123, SymbolSpec.from_dict(SPEC | {"source": "t", "as_of": 1})
    )
    assert vol == 0.12 and why is None
    vol, why = contracts.normalize_volume(
        0.001, SymbolSpec.from_dict(SPEC | {"source": "t", "as_of": 1})
    )
    assert vol == 0 and why


# ------------------------------------------------------------------ capabilities
def test_capabilities_are_never_promoted() -> None:
    syn = synthetic_walk(500, seed=1)
    caps = capabilities.of_bars(syn)
    assert "SPREAD" not in caps["capabilities"]  # synthetic spread is not observed
    assert "ORDER_FLOW" not in caps["capabilities"] and "TICK" not in caps["capabilities"]
    hist = dataclasses.replace(syn, series="historical")
    assert "SPREAD" in capabilities.of_bars(hist)["capabilities"]
    # Declared types can confirm a column but never add a capability.
    only_ohlcv = capabilities.of_bars(hist, ["ohlcv_candles"])["capabilities"]
    assert "SPREAD" not in only_ohlcv and "OHLCV" in only_ohlcv
    assert capabilities.check(["OHLC", "TICK"], only_ohlcv)


# ------------------------------------------------------------------ risk
def _ctx(**over: Any) -> risk.RiskContext:
    now = 1_000_000.0
    spec = SymbolSpec.from_dict(SPEC | {"source": "t", "as_of": now})
    base = dict(
        now=now,
        account=risk.AccountState(
            equity=10_000.0,
            balance=10_000.0,
            margin_used=0.0,
            free_margin=10_000.0,
            as_of=now,
            day_start_equity=10_000.0,
            week_start_equity=10_000.0,
            peak_equity=10_000.0,
        ),
        positions=[],
        market=risk.MarketState(
            bid=100.0, ask=100.01, as_of=now, market_open=True, typical_spread=0.01
        ),
        spec=spec,
    )
    base.update(over)
    return risk.RiskContext(**base)


INTENT = risk.OrderIntent(
    symbol="PLANTED",
    direction=1,
    entry=100.01,
    stop=99.5,
    target=101.0,
    volume=1.0,
    strategy_version="v",
    account_id="a",
)


def test_risk_engine_fails_closed() -> None:
    assert risk.evaluate(LIMITS, INTENT, _ctx())["approved"]
    # No profile, or a profile missing one limit, rejects everything.
    assert risk.evaluate(None, INTENT, _ctx())["failed"] == ["risk_profile"]
    partial = {k: v for k, v in LIMITS.items() if k != "max_drawdown"}
    assert not risk.evaluate(partial, INTENT, _ctx())["approved"]
    with pytest.raises(risk.RiskConfigError):
        risk.validate_profile(LIMITS | {"max_risk_per_trade": 0.5})
    now = 1_000_000.0
    cases = {
        "kill_switch": _ctx(kill={"global": True}),
        "market_open": _ctx(
            market=risk.MarketState(bid=100.0, ask=100.01, as_of=now, market_open=None)
        ),
        "price_fresh": _ctx(
            market=risk.MarketState(
                bid=100.0, ask=100.01, as_of=now - 10_000, market_open=True, typical_spread=0.01
            )
        ),
        "spread_normal": _ctx(
            market=risk.MarketState(
                bid=100.0, ask=100.5, as_of=now, market_open=True, typical_spread=0.01
            )
        ),
        "account_state_available": _ctx(account=dataclasses.replace(_ctx().account, equity=None)),
        "daily_loss": _ctx(account=dataclasses.replace(_ctx().account, equity=9_000.0)),
    }
    for check, ctx in cases.items():
        out = risk.evaluate(LIMITS, INTENT, ctx)
        assert not out["approved"] and check in out["failed"], (check, out["failed"])
    big = dataclasses.replace(INTENT, volume=50.0)
    assert "risk_per_trade" in risk.evaluate(LIMITS, big, _ctx())["failed"]
    # A strategy's own limit is applied on top of the profile.
    assert risk.strategy_gate(LIMITS | {"max_risk_per_trade": 0.001}, package("x@y", "a" * 64))


def test_portfolio_treats_unknown_correlation_as_worst_case() -> None:
    pos = [
        {
            "symbol": "A",
            "direction": 1,
            "notional": 5000.0,
            "currency_base": "EUR",
            "currency_profit": "USD",
            "risk_cash": 50.0,
        },
        {
            "symbol": "B",
            "direction": 1,
            "notional": 5000.0,
            "currency_base": "GBP",
            "currency_profit": "USD",
            "risk_cash": 50.0,
        },
    ]
    worst = portfolio.exposure(pos, 10_000.0)
    known = portfolio.exposure(pos, 10_000.0, {("A", "B"): 0.0})
    assert worst["correlated"] > known["correlated"]
    assert worst["by_currency"]["USD"] == pytest.approx(-1.0)


# ------------------------------------------------------------------ simulator
def _bars(rows: list[tuple[float, float, float, float]], spread: float | None = 0.01) -> Bars:
    n = len(rows)
    o, h, lo, c = (np.array(x) for x in zip(*rows, strict=True))
    return Bars(
        instrument="PLANTED",
        timeframe="H1",
        t=3600 * np.arange(n),
        open=o,
        high=h,
        low=lo,
        close=c,
        volume=np.ones(n),
        spread=None if spread is None else np.full(n, spread),
        series="historical",
    )


def test_simulator_is_conservative_on_candles() -> None:
    spec = SymbolSpec.from_dict(SPEC | {"source": "t", "as_of": 0})
    asm = simulator.ExecutionAssumptions(
        spread="observed", commission_per_lot=0, slippage_points=0, latency_ms=0
    )
    pos = {
        "direction": 1,
        "entry_index": 0,
        "entry_price": 100.0,
        "stop": 99.0,
        "target": 101.0,
        "max_bars": 10,
        "entry_spread": 0.01,
    }
    # One candle touches both the stop and the target: the stop is assumed first.
    both = _bars([(100, 100, 100, 100), (100, 101.5, 98.5, 100.5)])
    assert simulator.check_exit(pos, both, 1, spec, asm) == (99.0, "stop")
    # A gap through the stop fills at the open, not at the stop.
    gap = _bars([(100, 100, 100, 100), (98.0, 98.2, 97.5, 98.1)])
    assert simulator.check_exit(pos, gap, 1, spec, asm) == (98.0, "stop_gap")
    # Shorts exit at the ask: the spread is added to the bid candle.
    short = dict(pos, direction=-1, stop=101.0, target=99.0)
    hit = simulator.check_exit(
        short, _bars([(100, 100, 100, 100), (100, 100.995, 99.5, 100)]), 1, spec, asm
    )
    assert hit == (101.0, "stop")
    rng = np.random.default_rng(0)
    no_spread = _bars([(100, 100, 100, 100)] * 3, spread=None)
    assert simulator.fill_bar(1, 1.0, no_spread, 0, spec, asm, rng)["status"] == "rejected"
    ok = simulator.fill_bar(1, 1.0, both, 0, spec, asm, rng)
    assert ok["status"] == "filled" and ok["price"] == pytest.approx(100.01) and ok["index"] == 1
    # Partial fills exist only when depth says so.
    part = simulator.fill_bar(1, 1.0, both, 0, spec, asm, rng, depth=[(100.01, 0.4)])
    assert part["status"] == "partially_filled" and part["volume"] == pytest.approx(0.4)
    late = dataclasses.replace(asm, latency_ms=3_600_000)
    assert simulator.fill_bar(1, 1.0, both, 0, spec, late, rng)["status"] == "expired"


# ------------------------------------------------------------------ lifecycle and store
def test_lifecycle_never_skips_risk_and_unknown_needs_evidence(tmp_path: Path) -> None:
    assert not lifecycle.path_ok(["created", "submitted_to_simulator"])
    assert not lifecycle.path_ok(["created", "risk_check", "submitted_to_simulator"])
    assert lifecycle.path_ok(
        [
            "created",
            "risk_check",
            "risk_approved",
            "submitted_to_simulator",
            "accepted",
            "filled",
            "position_open",
            "exit_requested",
            "closed",
        ]
    )
    s = TradingStore(f"sqlite:///{tmp_path / 't.db'}")
    for st in ("created", "risk_check", "risk_approved", "submitted_to_simulator", "unknown"):
        s.trade_event("a", "t1", st, {})
    assert s.trade_event("a", "t1", "unknown", {})["duplicate"]
    with pytest.raises(TradingError, match="evidence"):
        s.trade_event("a", "t1", "rejected", {})
    s.trade_event("a", "t1", "rejected", {"evidence": "terminal reported no order"})
    with pytest.raises(lifecycle.TransitionError):
        s.trade_event("a", "t1", "filled", {})


def test_store_rows_are_append_only_and_the_journal_detects_edits(tmp_path: Path) -> None:
    from sqlalchemy import text
    from sqlalchemy.orm import Session

    from research.trading.store import RiskProfileRow

    s = TradingStore(f"sqlite:///{tmp_path / 't.db'}")
    p1 = _profile(s)
    assert p1["id"] == "p@1" and _profile(s)["id"] == "p@1"  # unchanged: no new version
    p2 = _profile(s, max_positions=2)
    assert p2["id"] == "p@2" and s.risk_profile("p@1")["limits"]["max_positions"] == 3
    with pytest.raises(TradingError):
        s.save_risk_profile("p", LIMITS, reason=" ", actor="t")
    with Session(s.engine) as sess:
        row = sess.get(RiskProfileRow, "p@1")
        row.reason = "edited"
        with pytest.raises(TradingError, match="append-only"):
            sess.commit()
    assert s.verify_journal()["intact"]
    with s.engine.begin() as c:
        c.execute(text("UPDATE trading_journal SET payload = '{}' WHERE seq = 1"))
    assert not s.verify_journal()["intact"]


# ------------------------------------------------------------------ MT5 bridge
class _EA:
    """A test terminal speaking thanos.mt5/1."""

    def __init__(self, bridge: Bridge, tid: str = "mt5-test", session: str = "s1") -> None:
        self.bridge, self.tid, self.session, self.seq = bridge, tid, session, 0

    def body(self, kind: str, payload: dict[str, Any], seq: int | None = None, **kw: Any) -> bytes:
        if seq is None:
            self.seq += 1
            seq = self.seq
        env = {
            "protocol": PROTOCOL,
            "terminal_id": self.tid,
            "session_id": self.session,
            "message_id": f"{self.session}-{seq}",
            "seq": seq,
            "kind": kind,
            "sent_at_ms": int(time.time() * 1000),
            "payload": payload,
        } | kw
        return json.dumps(env).encode()

    def send(self, kind: str, payload: dict[str, Any], **kw: Any) -> dict[str, Any]:
        b = self.body(kind, payload, **kw)
        return self.bridge.ingest(b, sign(SECRET, b))


def test_bridge_refuses_unsigned_malformed_and_unpaired(tmp_path: Path) -> None:
    store = TradingStore(f"sqlite:///{tmp_path / 't.db'}")
    off = Bridge(store, None)
    assert off.status()["status"] == "not_configured"
    with pytest.raises(BridgeRefused) as e:
        off.ingest(b"{}", "x")
    assert e.value.code == "bridge_not_configured"
    br = Bridge(store, SECRET)
    ea = _EA(br)
    hello = ea.body("hello", {"build": 4000})
    with pytest.raises(BridgeRefused) as e:
        br.ingest(hello, sign("another-secret-0123456789", hello))
    assert e.value.code == "bad_signature"
    for raw in (b"not json", json.dumps({"protocol": "other/1"}).encode()):
        with pytest.raises(BridgeRefused):
            br.ingest(raw, sign(SECRET, raw))
    assert br.status()["status"] == "never_connected"
    assert ea.send("hello", {"build": 4000})["status"] == "accepted"
    assert br.status()["status"] == "awaiting_pairing"
    with pytest.raises(BridgeRefused) as e:
        ea.send("heartbeat", {})
    assert e.value.code == "not_paired"
    br.pair("mt5-test", "t")
    assert ea.send("heartbeat", {})["paired"] is True
    other = _EA(br, session="s2")
    other.seq = 99
    with pytest.raises(BridgeRefused) as e:
        other.send("heartbeat", {})
    assert e.value.code == "unknown_session"
    assert br.status()["order_path"] == "none"


def test_bridge_handles_duplicate_reordered_missing_and_stale_data(tmp_path: Path) -> None:
    store = TradingStore(f"sqlite:///{tmp_path / 't.db'}")
    br = Bridge(store, SECRET, stale_s=5)
    ea = _EA(br)
    ea.send("hello", {})
    br.pair("mt5-test", "t")
    acct = ea.body("account", {"currency": "USD", "balance": 1000.0, "equity": 990.0})
    assert br.ingest(acct, sign(SECRET, acct))["status"] == "accepted"
    assert br.ingest(acct, sign(SECRET, acct))["status"] == "duplicate"
    view = br.terminal_view("mt5-test")
    assert view["account"]["equity"]["value"] == 990.0
    # Fields the EA did not send are unavailable, never zero.
    assert view["account"]["margin"]["value"] is None
    assert view["account"]["margin"]["quality"] == "unavailable"
    ea.send("heartbeat", {}, seq=10)  # a jump is applied and counted as a gap
    late = ea.body("account", {"equity": 1.0}, seq=7)
    assert br.ingest(late, sign(SECRET, late))["status"] == "out_of_order"
    view = br.terminal_view("mt5-test")
    assert view["account"]["equity"]["value"] == 990.0  # the reordered message was not applied
    assert view["counters"]["gaps"] == 7 and view["counters"]["out_of_order"] == 1
    assert view["counters"]["duplicates"] == 1
    ea.seq = 10
    with pytest.raises(BridgeRefused) as e:
        ea.send(
            "bars",
            {
                "symbol": "EURUSD",
                "timeframe": "H1",
                "items": [{"time": 1, "open": 1.1, "high": 1.0, "low": 1.0, "close": 1.0}],
            },
        )
    assert e.value.code == "malformed" and br.terminal_view("mt5-test")["counters"]["rejected"] == 1
    with pytest.raises(BridgeRefused):
        ea.send("quotes", {"items": [{"symbol": "EURUSD", "bid": 1.1, "ask": 1.0, "time_ms": 1}]})
    ea.send("depth", {"symbol": "EURUSD", "levels": [{"price": 1.1, "volume": 2, "side": "ask"}]})
    view = br.terminal_view("mt5-test", now=time.time() + 60)
    assert view["account"]["equity"]["quality"] == "stale"
    assert "broker" in view["depth"]["EURUSD"]["semantics"]
    assert view["connection"] == "stale"
    with pytest.raises(BridgeRefused):
        br.request("mt5-test", "order", {"symbol": "EURUSD"})
    assert "order" not in " ".join(REQUEST_TYPES)


def test_bridge_bars_record_their_time_basis(tmp_path: Path) -> None:
    store = TradingStore(f"sqlite:///{tmp_path / 't.db'}")
    saved: list[dict[str, Any]] = []
    br = Bridge(store, SECRET, on_bars=lambda *a: saved.append(a[4]) or {"saved": True})
    ea = _EA(br)
    ea.send("hello", {})
    br.pair("mt5-test", "t")
    item = {"time": 3600, "open": 1.0, "high": 1.1, "low": 0.9, "close": 1.05, "tick_volume": 7}
    ea.send("bars", {"symbol": "EURUSD", "timeframe": "H1", "items": [item]})
    ea.send(
        "bars",
        {
            "symbol": "EURUSD",
            "timeframe": "H4",
            "items": [item],
            "time_basis": "utc",
            "server_utc_offset_s": 7200,
        },
    )
    assert saved[0]["time_basis"] == "unknown"
    assert saved[1]["time_basis"] == "utc_from_current_server_offset"
    bars = br.terminal_view("mt5-test")["bars"]
    assert "not traded volume" in bars["EURUSD:H1"]["volume_semantics"]


def test_the_expert_advisor_has_no_trade_call() -> None:
    src = EA.read_text()
    code = re.sub(r"//[^\n]*", "", src)
    for call in (
        "OrderSend",
        "OrderSendAsync",
        "CTrade",
        "PositionClose",
        "PositionModify",
        "OrderModify",
        "TRADE_ACTION",
        "MqlTradeRequest",
        "#include <Trade",
    ):
        assert call not in code, call
    assert "HmacSha256Hex" in code and "X-Thanos-Signature" in code
    assert code.count("{") == code.count("}")


# ------------------------------------------------------------------ eligibility
def test_planted_edge_climbs_the_ladder_and_replays(tmp_path: Path) -> None:
    rt = _app(tmp_path).state.trading
    _, full, body = _setup(rt)
    pkg, created = rt.eligibility.register(body, "t")
    assert created and rt.store.eligibility_state(pkg["version"]) == "research_candidate"
    out = rt.eligibility.evaluate(pkg["version"], [full], actor="t")
    assert out["verdict"] == "completed" and out["reached"] == "paper_eligible", out["reasons"]
    states = [e["state"] for e in rt.store.eligibility(pkg["version"])]
    assert states[0] == "research_candidate" and states[-1] == "paper_eligible"
    assert "untouched_holdout_validated" in states
    # A version is graded once.
    with pytest.raises(TradingError, match="new version"):
        rt.eligibility.evaluate(pkg["version"], [full], actor="t")
    rep = rt.eligibility.replay(out["experiment_id"], "t")
    assert rep["verdict"] == "reproduced" and rep["integrity"] is True
    res = rt.store.reservations()
    assert len(res) == 1 and res[0]["status"] == "in_use"


def test_noise_fails_early_and_is_recorded(tmp_path: Path) -> None:
    rt = _app(tmp_path).state.trading
    _, full, body = _setup(rt, planted(drift=0.0, seed=4))
    pkg, _ = rt.eligibility.register(body, "t")
    out = rt.eligibility.evaluate(pkg["version"], [full], actor="t")
    gates = {g["state"]: g["passed"] for g in out["datasets"][0]["gates"]}
    assert gates["purged_cv_validated"] is False and "paper_eligible" not in gates
    assert rt.store.eligibility_state(pkg["version"]) == "rejected"
    exps = rt.research.experiments(kind="trading.validation")
    assert len(exps) == 1 and exps[0]["verdict"] == "rejected"
    assert rt.research.search_negative(instrument="PLANTED")  # negative knowledge
    # The holdout was never read by a strategy that failed earlier.
    assert rt.store.reservations()[0]["status"] == "untouched"


def test_a_failed_holdout_cannot_be_retried_by_changing_parameters(tmp_path: Path) -> None:
    rt = _app(tmp_path).state.trading
    # The edge holds over the discovery and research bars and is gone in the holdout.
    _, full, body = _setup(rt, planted(edge_until=5000, seed=11))
    pkg, _ = rt.eligibility.register(body, "t")
    out = rt.eligibility.evaluate(pkg["version"], [full], actor="t")
    d = out["datasets"][0]
    gates = {g["state"]: g["passed"] for g in d["gates"]}
    assert gates["embargoed_walk_forward_validated"] is True
    assert gates["untouched_holdout_validated"] is False and d["verdict"] == "holdout_failed"
    assert rt.store.eligibility_state(pkg["version"]) == "rejected"
    res = rt.store.reservations()[0]
    assert res["failed_structures"] == [structure(body["rule"])]
    # Same structure with other numbers: a new version, refused on this holdout.
    rule = copy.deepcopy(body["rule"])
    rule["exit"]["target_atr"] = 3.0
    rule["long_when"][0]["value"] = 1.5
    nb = new_version(body, pkg["version"], rule=rule)
    assert structure(nb["rule"]) == structure(body["rule"])
    pkg2, _ = rt.eligibility.register(nb, "t")
    assert pkg2["strategy_id"] == pkg["strategy_id"] and pkg2["parent_version"] == pkg["version"]
    out2 = rt.eligibility.evaluate(pkg2["version"], [full], actor="t")
    assert out2["datasets"][0]["verdict"] == "holdout_refused"
    assert rt.store.reservations()[0]["strategies_read"] == 1  # it was not read again
    assert len(rt.research.experiments(kind="trading.validation")) == 2


def test_synthetic_or_unprovenanced_packages_are_never_eligible(tmp_path: Path) -> None:
    rt = _app(tmp_path).state.trading
    disc, full, body = _setup(rt)
    syn = copy.deepcopy(body)
    syn["provenance"]["discovery_series"] = "synthetic"
    pkg, _ = rt.eligibility.register(syn, "t")
    out = rt.eligibility.evaluate(pkg["version"], [full], actor="t")
    assert out["verdict"] == "data_rejected"
    assert rt.store.eligibility_state(pkg["version"]) == "research_candidate"
    bad = copy.deepcopy(body)
    bad["provenance"]["datasets"][0]["hash"] = "b" * 64
    pkg, _ = rt.eligibility.register(bad, "t")
    out = rt.eligibility.evaluate(pkg["version"], [full], actor="t")
    assert out["verdict"] == "invalid" and "hash differs" in out["reasons"][0]
    # Every run, including refused ones, is an experiment.
    assert len(rt.research.experiments(kind="trading.validation")) == 2
    # The holdout must be newer than the discovery data: validating on the
    # discovery dataset itself leaves no untouched bars.
    pkg, _ = rt.eligibility.register(body | {"name": "same data"}, "t")
    out = rt.eligibility.evaluate(pkg["version"], [disc], actor="t")
    assert out["reached"] != "paper_eligible"


# ------------------------------------------------------------------ paper engine
def _paper(tmp_path: Path, bars: Bars, *, body: dict | None = None, **acct: Any) -> Any:
    s = TradingStore(f"sqlite:///{tmp_path / f'p{time.time_ns()}.db'}")
    b = body or package(
        "x@y",
        "a" * 64,
        instruments=[bars.instrument],
        costs={"spread": 0.01, "commission_per_lot": 1.0, "slippage_points": 2, "latency_ms": 0},
        management={"trailing_atr": 2.0},
    )
    pkg, _ = s.add_package(b, strategy_id="s1", research_version_id="r1", actor="t")
    prof = _profile(s)
    spec = SymbolSpec.from_dict(SPEC | {"symbol": bars.instrument, "source": "t", "as_of": 0})
    a = s.create_account(
        name="a",
        package_version=pkg["version"],
        risk_profile=prof["id"],
        feed={"type": "dataset"},
        symbol_spec=spec.to_dict(),
        seed=7,
        state=initial_state(10_000.0, 200),
        actor="t",
    )
    s.update_account(a["account_id"], status="running", **acct)
    return s, PaperEngine(s, lambda f: bars), a["account_id"], pkg


def _run(engine: PaperEngine, aid: str, batch: int) -> dict[str, Any]:
    while True:
        a = engine.step(aid, batch)
        if a["status"] != "running":
            return a


def test_paper_engine_is_deterministic_and_its_trades_follow_the_lifecycle(
    tmp_path: Path,
) -> None:
    bars = planted(3000, seed=2)
    s1, e1, a1, _ = _paper(tmp_path, bars)
    s2, e2, a2, _ = _paper(tmp_path, bars)
    r1, r2 = _run(e1, a1, 5000), _run(e2, a2, 137)
    assert r1["status"] == r2["status"] == "completed"
    t1 = s1.trades(account_id=a1, limit=100_000)
    t2 = s2.trades(account_id=a2, limit=100_000)
    assert t1 and trades_hash(t1) == trades_hash(t2)
    for t in t1:
        assert lifecycle.path_ok(t["states"]), t["states"]
        assert "risk_approved" in t["states"] or t["state"] == "rejected"
    rep = report(r1, t1)
    assert rep["mode"] == "paper" and "no broker order" in rep["note"]
    assert rep["closed_trades"] > 50 and rep["open_positions"] == 0
    assert s1.verify_journal()["intact"]


def test_paper_engine_recovers_after_a_crash(tmp_path: Path, monkeypatch: Any) -> None:
    bars = planted(2500, seed=3)
    s_ref, e_ref, a_ref, _ = _paper(tmp_path, bars)
    _run(e_ref, a_ref, 400)
    want = trades_hash(s_ref.trades(account_id=a_ref, limit=100_000))
    s, e, aid, _ = _paper(tmp_path, bars)
    real = s.update_account
    calls = {"n": 0}

    def flaky(account_id: str, **fields: Any) -> dict[str, Any]:
        calls["n"] += 1
        if calls["n"] in (40, 41, 90):
            raise RuntimeError("process killed")
        return real(account_id, **fields)

    monkeypatch.setattr(s, "update_account", flaky)
    crashes = 0
    while True:
        try:
            a = e.step(aid, 400)
        except RuntimeError:
            crashes += 1
            continue
        if a["status"] != "running":
            break
    assert crashes >= 2 and a["status"] == "completed"
    assert trades_hash(s.trades(account_id=aid, limit=100_000)) == want


def test_paper_controls_flatten_and_halt(tmp_path: Path) -> None:
    bars = planted(2500, seed=5)
    s, e, aid, _ = _paper(tmp_path, bars)
    e.step(aid, 300)
    assert s.update_account(aid, pause_requested=True)
    a = e.step(aid, 300)
    assert a["status"] == "paused"
    cur = a["state"]["cursor"]
    assert e.step(aid, 300)["state"]["cursor"] == cur  # paused: nothing moves
    s.update_account(aid, status="running")
    e.step(aid, 200)
    s.update_account(aid, stop_requested=True)
    a = e.step(aid)
    assert a["status"] == "stopped" and not a["state"]["open"] and not a["state"]["pending"]
    # A strict failure condition halts the account and closes its positions.
    body = package("x@y", "a" * 64, failure_conditions={"max_consecutive_losses": 1})
    s, e, aid, _ = _paper(tmp_path, planted(2500, seed=6, drift=-0.3), body=body)
    a = _run(e, aid, 5000)
    assert a["status"] == "halted" and "consecutive" in a["state"]["halted_reason"]
    assert not a["state"]["open"]


def test_kill_switch_blocks_paper_entries(tmp_path: Path) -> None:
    bars = planted(1500, seed=8)
    s, e, aid, pkg = _paper(tmp_path, bars)
    s.set_kill("strategy", pkg["strategy_id"], True, "test", "t")
    a = _run(e, aid, 5000)
    trades = s.trades(account_id=aid, limit=100_000)
    assert trades and all(t["state"] == "rejected" for t in trades)
    assert all("kill_switch" in t["detail"]["risk"]["failed"] for t in trades)
    assert a["state"]["closed"] == 0


def test_paper_engine_halts_a_rule_that_looks_ahead(tmp_path: Path, monkeypatch: Any) -> None:
    bars = planted(1200, seed=9)
    s, e, aid, _ = _paper(tmp_path, bars)

    def peeking(rule: dict, b: Bars) -> tuple[np.ndarray, np.ndarray]:
        future = np.concatenate([b.close[1:] > b.close[:-1], [False]])
        return future, np.zeros(len(b), dtype=bool)

    monkeypatch.setattr(paper_mod, "signals", peeking)
    a = e.step(aid, 500)
    assert a["status"] == "halted" and "later bars" in a["state"]["halted_reason"]
    assert not s.trades(account_id=aid)


# ------------------------------------------------------------------ workflow
def test_paper_task_has_no_broker_permission() -> None:
    assert "paper_trading" in PERMISSIONS
    assert {"trading", "order_execution", "broker_settings"} <= set(FORBIDDEN_PERMISSIONS)
    spec = build_registry(Capabilities()).get("trading.paper.run")
    assert spec is not None and spec.permissions == ("paper_trading",)
    assert spec.external_access == () and not set(spec.permissions) & set(FORBIDDEN_PERMISSIONS)


# ------------------------------------------------------------------ API
def test_api_status_without_configuration(tmp_path: Path) -> None:
    c = TestClient(create_app(Settings()), client=LOCAL)
    st = c.get("/api/v1/trading/status").json()
    assert st["status"] == "not_configured" and st["live_trading"] == "disabled"
    assert c.get("/api/v1/trading/paper/accounts").status_code == 503
    proto = c.get("/api/v1/trading/protocol").json()
    assert proto["order_messages"] == [] and "order" not in proto["request_types"]


def test_api_controls_are_trusted_only(tmp_path: Path) -> None:
    app = _app(tmp_path, mt5_bridge_secret=SECRET, mt5_legacy_v1=True)
    remote = TestClient(app, client=REMOTE)
    for path, body in (
        ("/api/v1/trading/strategies", {"package": {}}),
        ("/api/v1/trading/risk/profiles", {"profile_id": "pp", "limits": {}, "reason": "x x"}),
        ("/api/v1/trading/kill-switch", {"scope": "global", "engaged": True, "reason": "x x"}),
        ("/api/v1/trading/mt5/connect", {"terminal_id": "t"}),
        ("/api/v1/trading/mt5/bridge", None),
        ("/api/v1/trading/paper/accounts/x/start", None),
        ("/api/v1/trading/symbols", {"spec": {}, "reason": "x x"}),
    ):
        res = remote.post(path, json=body) if body is not None else remote.post(path)
        assert res.status_code == 403, path
        assert res.json()["error"]["code"] == "untrusted_client"
    assert remote.get("/api/v1/trading/status").status_code == 200


def test_api_end_to_end_bridge_strategy_and_paper(tmp_path: Path) -> None:
    app = _app(tmp_path, workflows=True, mt5_bridge_secret=SECRET, mt5_legacy_v1=True)
    c = TestClient(app, client=LOCAL)
    rt = app.state.trading
    # MT5 bridge through HTTP.
    ea = _EA(rt.bridge)
    hello = ea.body("hello", {"build": 4000, "name": "MetaTrader 5"})
    res = c.post(
        "/api/v1/trading/mt5/bridge",
        content=hello,
        headers={"X-Thanos-Signature": sign(SECRET, hello)},
    )
    assert res.status_code == 200 and res.json()["paired"] is False
    res = c.post("/api/v1/trading/mt5/bridge", content=hello, headers={"X-Thanos-Signature": "0"})
    assert res.status_code == 401 and res.json()["error"]["code"] == "bad_signature"
    assert (
        c.post("/api/v1/trading/mt5/connect", json={"terminal_id": "mt5-test"}).status_code == 200
    )
    acct = ea.body("account", {"login_hash": "ab" * 16, "currency": "USD", "equity": 5.0})
    assert (
        c.post(
            "/api/v1/trading/mt5/bridge",
            content=acct,
            headers={"X-Thanos-Signature": sign(SECRET, acct)},
        ).status_code
        == 200
    )
    view = c.get("/api/v1/trading/mt5/account").json()
    assert view["account"]["equity"]["value"] == 5.0 and view["account"]["balance"]["value"] is None
    req = c.post(
        "/api/v1/trading/mt5/requests",
        json={
            "terminal_id": "mt5-test",
            "type": "bars",
            "symbol": "EURUSD",
            "timeframe": "H1",
            "count": 10,
        },
    )
    assert req.status_code == 200 and req.json()["type"] == "bars"
    # Strategy, profile, evaluation.
    _, full, body = _setup(rt)
    reg = c.post("/api/v1/trading/strategies", json={"package": body})
    assert reg.status_code == 201 and reg.json()["state"] == "research_candidate"
    version = reg.json()["version"]
    bad = c.post("/api/v1/trading/strategies", json={"package": body | {"exec": "x"}})
    assert bad.status_code == 422 and bad.json()["error"]["details"]["reasons"]
    prof = c.post(
        "/api/v1/trading/risk/profiles",
        json={"profile_id": "default", "limits": LIMITS, "reason": "test profile"},
    )
    assert prof.status_code == 201 and prof.json()["id"] == "default@1"
    acct_in = {
        "name": "p1",
        "package_version": version,
        "risk_profile": "default@1",
        "feed": {
            "type": "dataset",
            "dataset_id": full.split("@")[0],
            "version": full.split("@")[1],
        },
    }
    early = c.post("/api/v1/trading/paper/accounts", json=acct_in)
    assert early.status_code == 409 and "paper_eligible" in early.json()["error"]["message"]
    ev = c.post(f"/api/v1/trading/strategies/{version}/evaluate", json={"datasets": [full]})
    assert ev.status_code == 200 and ev.json()["reached"] == "paper_eligible"
    elig = c.get(f"/api/v1/trading/strategies/{version}/eligibility").json()
    assert elig["state"] == "paper_eligible"
    exps = c.get("/api/v1/trading/experiments").json()
    assert exps and exps[0]["kind"] == "trading.validation"
    # Paper account through the workflow worker.
    made = c.post("/api/v1/trading/paper/accounts", json=acct_in)
    assert made.status_code == 201, made.json()
    aid = made.json()["account_id"]
    assert made.json()["mode"] == "paper"
    started = c.post(f"/api/v1/trading/paper/accounts/{aid}/start")
    assert started.status_code == 200 and started.json()["workflow_execution_id"]
    w = Worker(app.state.workflows.engine, None, worker_id="trading-test", reconcile_every_s=0.2)
    for _ in range(600):
        w.tick(block_ms=0)
        w.drain(10)
        if c.get(f"/api/v1/trading/paper/accounts/{aid}").json()["status"] == "completed":
            break
        time.sleep(0.02)
    acc = c.get(f"/api/v1/trading/paper/accounts/{aid}").json()
    assert acc["status"] == "completed" and acc["report"]["closed_trades"] > 0
    trades = c.get(f"/api/v1/trading/paper/accounts/{aid}/trades?state=closed").json()
    assert c.get("/api/v1/trading/paper/trades?state=closed").json()[0]["account_id"] == aid
    assert c.get("/api/v1/trading/paper/positions").json()["positions"] == []
    assert c.get("/api/v1/trading/paper/orders").json()["mode"] == "paper"
    hist = c.get(f"/api/v1/trading/trades/{trades[0]['trade_id']}").json()
    assert hist["legal_path"] and hist["mode"] == "paper"
    # Replayed historical bars are not forward evidence: no promotion.
    rev = c.post(f"/api/v1/trading/paper/accounts/{aid}/review", json={})
    assert rev.status_code == 200 and rev.json()["verdict"] == "paper_not_validated"
    assert any("replay" in p for p in rev.json()["problems"])
    assert rev.json()["state"] == "paper_testing"
    sim = c.post(
        "/api/v1/trading/execution/simulate",
        json={
            "dataset": full,
            "signal_index": 500,
            "direction": 1,
            "volume": 1.0,
            "spread": 0.01,
            "stop_distance": 0.3,
            "target_distance": 0.4,
        },
    )
    assert sim.status_code == 200 and sim.json()["mode"] == "simulation" and "exit" in sim.json()
    ks = c.post(
        "/api/v1/trading/kill-switch",
        json={"scope": "global", "engaged": True, "reason": "test stop"},
    )
    assert ks.status_code == 200 and c.get("/api/v1/trading/kill-switch").json()["switches"]
    j = c.get("/api/v1/trading/journal").json()
    assert j["integrity"]["intact"] and j["entries"]
    # No response carries the bridge secret.
    for path in (
        "/status",
        "/mt5/status",
        "/mt5/account",
        "/mt5/symbols",
        "/journal",
        f"/paper/accounts/{aid}",
        "/risk/profiles",
        "/mt5/messages",
    ):
        assert SECRET not in c.get(f"/api/v1/trading{path}").text, path


# ------------------------------------------------------------------ PostgreSQL
@pytest.mark.skipif(
    not os.environ.get("THANOS_TEST_POSTGRES_URL", "").strip(),
    reason="THANOS_TEST_POSTGRES_URL is not set",
)
def test_postgres_migration_0008(monkeypatch: Any) -> None:
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, inspect

    url = os.environ["THANOS_TEST_POSTGRES_URL"].strip()
    backend = Path(__file__).resolve().parents[1]
    monkeypatch.setenv("THANOS_DATABASE_URL", url)
    cfg = Config(str(backend / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend / "migrations"))
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    tables = set(inspect(create_engine(url)).get_table_names())
    assert {
        "trading_packages",
        "trading_journal",
        "trading_trade_events",
        "trading_mt5_messages",
        "trading_symbol_specs",
    } <= tables
    s = TradingStore(url, create=False)
    _profile(s)
    s.set_kill("global", "*", True, "pg test", "t")
    for st in ("created", "risk_check", "rejected"):
        s.trade_event("a", "t1", st, {})
    a = s.create_account(
        name="a",
        package_version="v",
        risk_profile="p@1",
        feed={},
        symbol_spec={},
        seed=0,
        state={"x": 1},
        actor="t",
    )
    assert s.update_account(a["account_id"], status="running")["status"] == "running"
    assert s.verify_journal()["intact"]
    command.downgrade(cfg, "0007_amqi")
    assert "trading_packages" not in set(inspect(create_engine(url)).get_table_names())
    command.upgrade(cfg, "head")
