"""Infinity M24: tick replay, measured costs and strategy conditions.

The replay fills a Phase 08 rule on stored quotes: a signal at a bar's
close, the entry on the first quote at or after the latency (at the ask
for a buy, the bid for a sell), stops and targets on the opposite side of
the quote, a stop that the price gaps through filled at the crossing quote,
and time and end-of-data exits. Hand-built quotes fix every expected price.
The API reads the raw hourly files an acquisition stored (a mocked
transport, never a live test), refuses quotes that do not rebuild the
stored bars, and cuts at the first active holdout. Strategy conditions gain
three causal series; Strategy DNA gains measured costs and a context filter
from a template record the M22 verifier supported.
"""

from __future__ import annotations

import dataclasses
import lzma
import struct
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pytest

from research.amqi_x.knowledge import KnowledgeStore
from research.discovery import series as se
from research.discovery.bars import Bars
from research.discovery.features import atr as atr_fn
from research.discovery.store import ResearchStore
from research.discovery.strategy import StrategyError, signals, validate
from research.infinity import controls as c
from research.infinity import physics
from research.infinity import strategy_dna as sd
from research.infinity.holdout import HoldoutRegistry
from research.infinity.verification import Verifier, VerifyConfig
from research.quant.providers import ticks_to_minutes
from research.trading import replay as rp

sys.path.insert(0, str(Path(__file__).parent))

LOCAL = ("127.0.0.1", 50000)
H0 = int(datetime(2024, 1, 2, 10, tzinfo=timezone.utc).timestamp())  # a Tuesday
PT = 1e-5  # EURUSD point
K = 39  # the signal bar
WIGGLE = [(500, 0.0), (10_000, 0.0002), (20_000, -0.0002), (30_000, 0.0001),
          (40_000, -0.0001), (50_000, 0.0)]
FLOW = {"name": "flow", "long_when": [{"series": "flow_imbalance", "op": ">", "value": 0.5}],
        "short_when": [{"series": "flow_imbalance", "op": "<", "value": -0.5}],
        "exit": {"stop_atr": 1.0, "target_atr": 2.0, "max_bars": 3}}


# ------------------------------------------------------------------ helpers
def _flat(m0: int, m1: int, base: float = 1.1) -> list[tuple[int, float]]:
    return [((H0 + 60 * m) * 1000 + off, base + w) for m in range(m0, m1) for off, w in WIGGLE]


def _scenario(post: list[tuple[int, float]], minutes: int = 50, side: int = 1,
              spread: float = 2 * PT) -> tuple[Bars, rp.Quotes]:
    """Flat quotes for bars 0..K, then ``post`` (offsets in ms from the
    close of bar K, bid prices) and flat quotes after it, as rounded
    minute bars with one signal at bar K."""
    close_k = (H0 + 60 * (K + 1)) * 1000
    q = _flat(0, K + 1) + [(close_k + off, b) for off, b in post]
    last_post = max(off for off, _ in post)
    tail_from = K + 2 + last_post // 60_000
    tail_base = post[-1][1]
    q += [(ms, b) for ms, b in _flat(tail_from, minutes, tail_base)]
    q.sort()
    ms = np.array([x[0] for x in q], dtype=np.int64)
    bid = np.round(np.array([x[1] for x in q]), 5)
    ask = np.round(bid + spread, 5)
    m = ticks_to_minutes(ms, ask, bid)
    n = m["t"].size
    buy = m["volume"] / 2
    k = int(np.searchsorted(m["t"], H0 + 60 * K))
    buy[k] = m["volume"][k] if side == 1 else 0.0
    bars = Bars("EURUSD", "M1", m["t"], *(np.round(m[f], 5) for f in
                                         ("open", "high", "low", "close")),
                m["volume"], spread=np.round(m["spread"], 5), source="dukascopy_ticks",
                series="synthetic", buy_volume=buy)
    assert n == minutes
    return bars, rp.Quotes(ms, bid, ask)


def _run(bars: Bars, q: rp.Quotes, **cfg: Any) -> dict[str, Any]:
    return rp.run(FLOW, bars, q, start=20, end=len(bars), point=PT, digits=5,
                  cfg=rp.ReplayConfig(**cfg))


# ------------------------------------------------------------------ fills
def test_a_long_fills_at_the_ask_after_the_latency_and_exits_at_its_target():
    bars, q = _scenario([(500, 1.1), (10_000, 1.1005), (20_000, 1.1009)])
    a = float(atr_fn(bars)[K])
    assert abs(a - 0.0004) < 1e-9
    out = _run(bars, q)
    (t,) = out["trades"]
    assert t["signal_index"] == K and t["direction"] == 1
    assert t["entry_ms"] == (H0 + 60 * (K + 1)) * 1000 + 500  # first quote >= close + 250 ms
    assert t["entry_price"] == pytest.approx(1.10002)  # the ask
    assert t["stop"] == pytest.approx(1.10002 - a) and t["target"] == pytest.approx(1.10002 + 2 * a)
    assert t["exit_reason"] == "target" and t["exit_price"] == pytest.approx(t["target"])
    assert t["exit_ms"] == (H0 + 60 * (K + 1)) * 1000 + 20_000
    assert t["entry_spread_points"] == pytest.approx(2.0)
    assert t["r_multiple"] == pytest.approx(2.0)
    assert out["orders"] == {"filled": 1, "expired": 0, "rejected": 0}
    # A longer latency fills on a later quote.
    late = _run(bars, q, latency_ms=10_000)["trades"][0]
    assert late["entry_ms"] == (H0 + 60 * (K + 1)) * 1000 + 10_000
    assert late["entry_price"] == pytest.approx(1.10052)


def test_a_stop_the_price_gaps_through_fills_at_the_crossing_quote():
    bars, q = _scenario([(500, 1.1), (10_000, 1.0990)])
    a = float(atr_fn(bars)[K])
    (t,) = _run(bars, q)["trades"]
    assert t["exit_reason"] == "stop" and t["exit_price"] == pytest.approx(1.0990)
    assert t["stop_overshoot_points"] == pytest.approx((1.10002 - a - 1.0990) / PT)
    # Slippage moves the stop fill further against the position.
    (s,) = _run(bars, q, slippage_points=3)["trades"]
    assert s["exit_price"] == pytest.approx(1.0990 - 3 * PT)


def test_a_short_sells_at_the_bid_and_its_exits_read_the_ask():
    bars, q = _scenario([(500, 1.1), (10_000, 1.0995), (20_000, 1.0990)], side=-1)
    a = float(atr_fn(bars)[K])
    (t,) = _run(bars, q)["trades"]
    assert t["direction"] == -1 and t["entry_price"] == pytest.approx(1.1)
    assert t["target"] == pytest.approx(1.1 - 2 * a)
    # The ask at 20 s is 1.09902, at or below the target 1.0992: a target exit.
    assert t["exit_reason"] == "target" and t["exit_ms"] == (H0 + 60 * (K + 1)) * 1000 + 20_000


def test_time_and_end_of_data_exits():
    bars, q = _scenario([(500, 1.1)])
    (t,) = _run(bars, q)["trades"]
    # Filled in bar K+1; max_bars 3 ends at the close of bar K+3, i.e. the
    # first quote of minute K+4.
    assert t["exit_reason"] == "time"
    assert t["exit_ms"] == (H0 + 60 * (K + 4)) * 1000 + 500
    short, sq = _scenario([(500, 1.1)], minutes=K + 3)
    (e,) = _run(short, sq)["trades"]
    assert e["exit_reason"] == "end_of_data" and e["exit_ms"] == int(sq.ms[-1])


def test_the_replay_is_deterministic_and_compared_with_the_bar_backtester():
    bars, q = _scenario([(500, 1.1), (10_000, 1.1005), (20_000, 1.1009)])
    a, b = _run(bars, q), _run(bars, q)
    assert a["result_hash"] == b["result_hash"] and len(a["result_hash"]) == 64
    assert _run(bars, q, latency_ms=100)["result_hash"] != a["result_hash"]
    cmp_ = a["comparison"]
    assert cmp_["bar_trades"] == 1 and cmp_["matched_by_signal"] == 1
    assert cmp_["same_exit_reason"] == 1
    assert a["data"]["quotes"] == len(q) and a["data"]["quotes_hash"] == q.digest()
    assert any("live trading is disabled" in x for x in a["limitations"])
    with pytest.raises(rp.ReplayError):
        rp.ReplayConfig(latency_ms=-1).check()
    with pytest.raises(StrategyError):
        rp.run({"exit": {}}, bars, q, start=20, end=len(bars), point=PT, digits=5)


def test_quotes_rebuild_their_bars_and_a_changed_bar_is_found():
    bars, q = _scenario([(500, 1.1)])
    assert rp.rebuild_check(q, bars, 5)["matched"] is True
    close = bars.close.copy()
    close[7] += PT
    bad = rp.rebuild_check(q, dataclasses.replace(bars, close=close), 5)
    assert bad["matched"] is False and bad["field"] == "close"
    assert bad["first_mismatch"] == int(bars.t[7])


def test_frames_page_the_quotes_with_their_trade_events():
    bars, q = _scenario([(500, 1.1), (10_000, 1.1005), (20_000, 1.1009)])
    out = _run(bars, q)
    start = (H0 + 60 * (K + 1)) * 1000
    page = rp.frames(q, out["trades"], start, 60_000, max_frames=6)
    assert [f[0] for f in page["frames"]] == [start + 500, start + 10_000, start + 20_000]
    assert page["frames"][1][1:3] == [pytest.approx(1.1005), pytest.approx(1.10052)]
    assert [e["kind"] for e in page["events"]] == ["entry", "exit"]
    assert page["events"][1]["reason"] == "target"
    assert page["next_from_ms"] == start + 60_000 and page["prev_from_ms"] == start - 60_000
    # The next minute holds six quotes; two frames of thirty seconds hold three each,
    # with the lowest bid and highest ask of their slice.
    thin = rp.frames(q, out["trades"], start + 60_000, 60_000, max_frames=2)
    assert [f[5] for f in thin["frames"]] == [3, 3]
    assert thin["frames"][0][3] == pytest.approx(1.1007)
    assert thin["frames"][0][4] == pytest.approx(1.10112)
    later = rp.frames(q, out["trades"], start + 30_000, 60_000)
    assert later["events"] == [] and later["open_at_start"] is None
    with pytest.raises(rp.ReplayError):
        rp.frames(q, [], start, rp.MAX_PAGE_SPAN_MS + 1)


def test_measured_costs_read_the_quotes_and_drop_stale_ones():
    bars, q = _scenario([(500, 1.1)])
    out = rp.measured_costs(q, bars, PT)
    assert out["spread_points"]["median"] == 2.0 and out["spread_points"]["p99"] == 2.0
    assert out["spread_points_by_utc_hour_median"][10] == 2.0
    zero = out["latency_drift"]["0"]
    assert zero["samples"] > 0 and zero["abs_points"]["median"] == 0.0
    # 1000 ms after a close the next quote is 9 s later: older than 5 s, so dropped.
    assert out["latency_drift"]["1000"]["samples"] == 0
    assert rp.bar_costs(bars, PT)["spread_points"]["median"] == 2.0
    with pytest.raises(rp.ReplayError) as e:
        rp.bar_costs(dataclasses.replace(bars, spread=None))
    assert e.value.code == "no_measured_spread"


def test_stored_replays_are_immutable_and_named_by_their_hash(tmp_path):
    bars, q = _scenario([(500, 1.1)])
    out = _run(bars, q)
    st = rp.ReplayStore(tmp_path)
    doc, created = st.save(out, {"dataset": "d@v"})
    again, created2 = st.save(out, {"dataset": "other"})
    assert created and not created2 and again["dataset"] == "d@v"
    assert doc["replay_id"] == "rp_" + out["result_hash"][:24]
    assert st.get(doc["replay_id"])["result_hash"] == out["result_hash"]
    assert [d["replay_id"] for d in st.list()] == [doc["replay_id"]]
    for bad in ("rp_../../etc", "nope"):
        with pytest.raises(rp.ReplayError):
            st.get(bad)


# ---------------------------------------------------------------- series
def test_series_conditions_are_causal_and_match_their_references():
    b = c.generate_m14("tpl_kyle", 1500, 4)
    assert b.buy_volume is not None
    full = {name: se.values(name, b) for name in se.SERIES}
    for k in (600, 900, 1499):
        cut = b.slice(0, k + 1)
        for name in se.SERIES:
            assert np.allclose(se.values(name, cut)[k], full[name][k], equal_nan=True), name
    r = se.log_returns(b)
    pe = se.rolling_perm_entropy(r, 240, 3)
    window = r[1000 - 239:1001]
    assert pe[1000] == pytest.approx(physics.permutation_entropy(window, order=3))
    flow = full["flow_imbalance"]
    assert np.allclose(flow, (2 * b.buy_volume - b.volume) / b.volume)
    spec = validate({"long_when": [{"series": "flow_imbalance", "op": ">", "value": 0.2}],
                     "exit": {"stop_atr": 1, "target_atr": 1, "max_bars": 2}})
    long_, _ = signals(spec, b)
    assert np.array_equal(long_, np.nan_to_num(flow > 0.2, nan=False).astype(bool))
    for bad in ({"series": "volume", "op": ">", "value": 0}, {"series": "flow_imbalance",
                                                             "op": ">=", "value": 0},
                {"series": "flow_imbalance", "op": ">", "value": "x"}):
        with pytest.raises(StrategyError):
            validate({"long_when": [bad], "exit": {"stop_atr": 1, "target_atr": 1,
                                                   "max_bars": 2}})
    no_flow = dataclasses.replace(b, buy_volume=None)
    with pytest.raises(StrategyError, match="taker-buy"):
        signals(spec, no_flow)


# ------------------------------------------------------------ Strategy DNA
def test_measured_costs_need_a_spread_column():
    b = c.generate_m14("tpl_feedback", 2000, 1)
    cfg = sd.InventConfig(cost_source="measured").check()
    costs, info, why = sd.cost_model(cfg, b)
    assert costs is None and why and "measured spread" in why[0]
    with_spread = dataclasses.replace(b, spread=b.close * 2e-4)
    costs, info, why = sd.cost_model(cfg, with_spread)
    assert not why and costs.commission_rate == 0.0 and costs.spread is None
    assert info["source"] == "measured" and info["relative_spread_median"] == pytest.approx(2e-4)
    assumed, ainfo, _ = sd.cost_model(sd.InventConfig().check(), b)
    assert assumed.commission_rate == pytest.approx(5e-4) and ainfo["source"] == "assumed"
    with pytest.raises(sd.InventionError):
        sd.InventConfig(cost_source="guessed").check()


def test_a_context_filter_comes_only_from_a_supported_template_record():
    from test_infinity_m22 import SCALING, TAIL, _fgn_bars, _record, _setup, _verifier

    bars = _fgn_bars(3, 0.7, 0.7)
    store, data = _setup(bars, SCALING, TAIL)
    rec = _record(store, SCALING)
    g = {"instrument": rec["instrument"], "timeframe": rec["timeframe"]}
    train = slice(0, 3000)
    ctx, why = sd.context_filter(store, rec["record_id"], g, bars.slice(0, 6000), train)
    assert ctx is None and any("latest template verdict is None" in w for w in why)
    rep = _verifier(store, data).run(rec["record_id"], VerifyConfig())
    assert rep["payload"]["verdict"] == "out_of_sample_supported"
    ctx, why = sd.context_filter(store, rec["record_id"], g, bars.slice(0, 6000), train)
    assert not why, why
    assert ctx["report_id"] == rep["record_id"] and ctx["template"] == SCALING
    assert ctx["long"] == {"series": "dfa_alpha_512", "op": ">", "value": 0.5} == ctx["short"]
    _, why = sd.context_filter(store, rec["record_id"], {**g, "instrument": "OTHER"},
                               bars.slice(0, 6000), train)
    assert any("another instrument" in w for w in why)
    tail = _record(store, TAIL)
    _, why = sd.context_filter(store, tail["record_id"], g, bars.slice(0, 6000), train)
    assert any("no per-bar condition" in w for w in why)
    _, why = sd.context_filter(store, "kr_missing", g, bars, train)
    assert why == ["unknown context record"]
    # The filter is one more condition on each side of a valid Phase 08 spec.
    spec = sd.make_spec({"record": "x"} | _signal(), 0.001, sd.EXITS[0], "both", "n", ctx)
    assert spec["long_when"][-1] == ctx["long"] and spec["short_when"][-1] == ctx["short"]
    validate(spec)


def _signal() -> dict[str, Any]:
    from research.infinity import signal as sg
    from research.infinity import templates as tp

    return {"structure_spec": tp.spec_of(tp.get("control.p_feedback"), [-0.08]), "window": 20,
            "center": 0.0, "target": "next_ret", "version": sg.VERSION}


def test_invention_with_measured_costs_and_a_refused_context():
    from test_infinity_m15 import _pipeline

    def spread(b: Bars) -> Bars:
        return dataclasses.replace(b, spread=np.round(b.close * 1e-4, 6))

    data = {"syn_a@v1": spread(c.generate_m14("tpl_feedback", 8000, 3)),
            "syn_b@v1": spread(c.generate_m14("tpl_feedback", 8000, 4))}
    store = KnowledgeStore("sqlite://")
    rec = _pipeline(store, data)

    def load(d: str, v: str) -> Bars:
        return data[f"{d}@{v}"]

    Verifier(store, load).run(rec["record_id"], VerifyConfig(permutations=49, cv_permutations=49,
                                                            max_rows=None))
    research = ResearchStore("sqlite://")
    cfg = sd.InventConfig(cost_source="measured", max_trials=4, monte_carlo_runs=100)
    out = sd.invent(store, research, load, rec["record_id"], cfg)
    p = out["payload"]
    assert p["outcome"] in ("survivor", "no_survivor"), p["reasons"]
    assert p["costs"]["source"] == "measured" and p["costs"]["spread_coverage"] == 1.0
    assert p["config"]["cost_source"] == "measured" and p["context"] is None
    assert any("measured spread column" in x for x in out["limitations"])
    exps = research.experiments(kind="validation", limit=50)
    assert exps and all(e["params"]["cost_source"] == "measured" for e in exps)
    refused = sd.invent(store, research, load, rec["record_id"],
                        dataclasses.replace(cfg, context=rec["record_id"]))
    rp_ = refused["payload"]
    assert rp_["outcome"] == "refused"
    assert any("template model_test" in r for r in rp_["reasons"])


# -------------------------------------------------------------------- API
def _rec(ms: int, ask: float, bid: float) -> bytes:
    return struct.pack(">3I2f", ms, round(ask * 100_000), round(bid * 100_000), 1.0, 1.0)


def _hour_file(hour: int) -> bytes:
    """A seeded random walk, one quote every five seconds, 1-3 points wide."""
    rng = np.random.default_rng(100 + hour)
    steps = rng.choice([-2, -1, 0, 1, 2], size=720)
    bid = 110_000 + hour * 7 + np.cumsum(steps)
    width = rng.integers(1, 4, size=720)
    recs = [_rec(i * 5_000 + 100, (b + w) / 100_000, b / 100_000)
            for i, (b, w) in enumerate(zip(bid, width, strict=True))]
    return lzma.compress(b"".join(recs), format=lzma.FORMAT_ALONE)


def _app(tmp_path: Path) -> Any:
    from app.config.settings import Settings
    from app.main import create_app

    return create_app(Settings(research_data_path=str(tmp_path / "research"),
                               workflow_url=f"sqlite:///{tmp_path / 'wf.db'}"))


def _tick_dataset(app: Any) -> dict[str, str]:
    def handler(req: httpx.Request) -> httpx.Response:
        hour = int(req.url.path.rsplit("/", 1)[1][:2]) - 10
        return httpx.Response(200, content=_hour_file(hour))

    acq_svc = app.state.quant.acquisitions
    acq_svc.client_factory = lambda: httpx.Client(transport=httpx.MockTransport(handler))
    acq_svc.live = False
    acq_svc.sleep = lambda s: None
    acq, _ = acq_svc.create(provider_id="dukascopy_ticks", instrument="EURUSD",
                            timeframe="M1", start=H0, end=H0 + 12 * 3600)
    out = acq_svc.step(acq["acquisition_id"], budget_s=60)
    assert out["status"] == "completed", out
    return {"dataset_id": out["dataset_id"], "version": out["dataset_version"]}


RSI = {"name": "rsi fade", "long_when": [{"feature": "rsi14", "op": "<", "value": 35}],
       "short_when": [{"feature": "rsi14", "op": ">", "value": 65}],
       "exit": {"stop_atr": 2.0, "target_atr": 2.0, "max_bars": 20}}


def test_the_replay_api_reads_stored_quotes_and_cuts_at_the_holdout(tmp_path):
    from fastapi.testclient import TestClient

    from app.security.route_policy import POLICY

    app = _app(tmp_path)
    ref = _tick_dataset(app)
    client = TestClient(app, client=LOCAL)
    r = client.post("/api/v1/quant/replays", json={**ref, "strategy": RSI})
    assert r.status_code == 201, r.text
    doc = r.json()
    assert doc["created"] is True and doc["rebuild"]["matched"] is True
    assert doc["data"]["rows"] == 720 and doc["quotes_info"]["quotes"] == 12 * 720
    assert doc["quotes_info"]["missing_hours"] == [] and doc["holdout_cut"] is None
    assert doc["summary"]["trades"] == len(doc["trades"]) > 0
    rid = doc["replay_id"]
    again = client.post("/api/v1/quant/replays", json={**ref, "strategy": RSI}).json()
    assert again["created"] is False and again["replay_id"] == rid
    assert client.get("/api/v1/quant/replays").json()["replays"][0]["replay_id"] == rid
    assert client.get(f"/api/v1/quant/replays/{rid}").json()["result_hash"] == doc["result_hash"]
    page = client.get(f"/api/v1/quant/replays/{rid}/frames",
                      params={"span_ms": 3_600_000, "max_frames": 120})
    assert page.status_code == 200, page.text
    body = page.json()
    assert len(body["frames"]) == 120 and body["from_ms"] == H0 * 1000
    assert sum(f[5] for f in body["frames"]) == 720
    assert client.get("/api/v1/quant/replays/rp_000000000000000000000000").status_code == 404
    costs = client.post("/api/v1/quant/costs", json=ref)
    assert costs.status_code == 200, costs.text
    cb = costs.json()
    assert cb["kind"] == "quotes" and 1.0 <= cb["spread_points"]["median"] <= 3.0
    # Errors: a bad rule, a dataset without quotes, a dataset without a spread.
    bad = client.post("/api/v1/quant/replays", json={**ref, "strategy": {"exit": {}}})
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "invalid_strategy"
    rt = app.state.infinity
    rt.datasets.save("syn_flat", c.generate_m14("tpl_kyle", 600, 2))
    syn = next(x for x in rt.datasets.list() if x["dataset_id"] == "syn_flat")
    sref = {"dataset_id": syn["dataset_id"], "version": syn["version"]}
    nq = client.post("/api/v1/quant/replays", json={**sref, "strategy": RSI})
    assert nq.status_code == 409 and nq.json()["error"]["code"] in ("not_tick_data",
                                                                    "no_provenance")
    ns = client.post("/api/v1/quant/costs", json=sref)
    assert ns.status_code == 400 and ns.json()["error"]["code"] == "no_measured_spread"
    # A holdout registered later withholds the stored replay; a new one reads research rows.
    full = rt.load(ref["dataset_id"], ref["version"])
    HoldoutRegistry(rt.store).register(dataset_id=ref["dataset_id"], version=ref["version"],
                                       bars=full, holdout_start=int(full.t[520]), budget=5)
    held = client.get(f"/api/v1/quant/replays/{rid}")
    assert held.status_code == 409 and held.json()["error"]["code"] == "holdout_overlap"
    assert client.get(f"/api/v1/quant/replays/{rid}/frames").status_code == 409
    listed = client.get("/api/v1/quant/replays").json()["replays"][0]
    assert listed["summary"] is None and "holdout" in listed["withheld"]
    cut = client.post("/api/v1/quant/replays", json={**ref, "strategy": RSI}).json()
    assert cut["holdout_cut"] == int(full.t[520]) and cut["data"]["rows"] == 520
    assert cut["data"]["last_bar"] < int(full.t[520])
    assert cut["quotes_info"]["quotes"] == 8 * 720 + 40 * 12  # 8 h 40 min of quotes
    # Policy: five routes; writing a replay needs research:write.
    m24 = {("POST", "/quant/replays"), ("GET", "/quant/replays"),
           ("GET", "/quant/replays/{replay_id}"), ("GET", "/quant/replays/{replay_id}/frames"),
           ("POST", "/quant/costs")}
    # The model selection routes add two; test_model_selection holds the count.
    assert m24 <= set(POLICY) and len(POLICY) >= 400
    assert (POLICY[("POST", "/quant/replays")].permission,
            POLICY[("POST", "/quant/replays")].audit) == ("research:write", True)
    assert POLICY[("POST", "/quant/costs")].mutation == "compute"


def test_the_replay_routes_are_enforced(tmp_path):
    from test_phase14_api import Env

    env = Env(tmp_path)
    body = {"dataset_id": "x", "version": "v1", "strategy": RSI}
    assert env.call("POST", "/api/v1/quant/replays", json=body).status_code == 401
    assert env.call("POST", "/api/v1/quant/replays", env.h("observer"),
                    json=body).status_code == 403
    assert env.call("GET", "/api/v1/quant/replays", env.h("observer")).status_code == 200
    costs = env.call("POST", "/api/v1/quant/costs", env.h("observer"),
                     json={"dataset_id": "x", "version": "v1"})
    assert costs.status_code == 404  # allowed for research:read; the dataset is unknown
