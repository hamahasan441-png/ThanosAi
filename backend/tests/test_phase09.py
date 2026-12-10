"""Phase 09: chart intelligence and autonomous market learning.

All series here are synthetic and labelled so. A random walk has no edge,
so nothing may be validated on it; planted structure must be found. These
are tests of the machinery, not market findings.
"""

from __future__ import annotations

import asyncio
import lzma
import struct
import threading
import time
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config.settings import Settings
from app.main import create_app
from research.discovery.bars import Bars, synthetic_walk
from research.discovery.datasets import DatasetStore
from research.discovery.discovery import chrono_split
from research.discovery.store import LivePromotionRefused, StoreError
from research.intelligence import (
    acquire,
    annotations,
    candles,
    challenge,
    crossmarket,
    events,
    hypotheses,
    interface,
    liquidity,
    mtf,
    orchestrator,
    patterns,
    profiles,
    ranking,
    regimes,
    report,
    sessions,
    sr,
    structure,
    validation,
    zones,
)
from research.intelligence.memory import IntelligenceStore, PatternEvaluationRow

START = 1_704_067_200  # 2024-01-01 00:00 UTC


def walk(n: int = 3000, seed: int = 1, inst: str = "AAA") -> Bars:
    return synthetic_walk(n, seed=seed, instrument=inst)


def bars_from_close(close: np.ndarray, inst: str = "PLT", step: int = 3600) -> Bars:
    op = np.r_[close[0], close[:-1]]
    return Bars(
        inst,
        "H1",
        START + step * np.arange(len(close)),
        op,
        np.maximum(op, close) * 1.0004,
        np.minimum(op, close) * 0.9996,
        close,
        np.ones(len(close)),
        series="synthetic",
    )


def motif_series(n: int = 8000, seed: int = 5) -> Bars:
    """Walk with a planted rule: after three falling closes the next bar
    rises by at least 1.5 sigma. Its one-bar edge is real by construction."""
    rng = np.random.default_rng(seed)
    r = rng.normal(0, 0.002, n)
    for i in range(3, n):
        if r[i - 1] < 0 and r[i - 2] < 0 and r[i - 3] < 0:
            r[i] = abs(r[i]) + 0.003
    c = 100 * np.exp(np.cumsum(r))
    o = np.r_[100.0, c[:-1]]
    h = np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.0007, n)))
    lo = np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.0007, n)))
    return Bars(
        "PLT",
        "H1",
        START + 3600 * np.arange(n),
        o,
        h,
        lo,
        c,
        rng.gamma(2, 500, n),
        series="synthetic",
    )


@pytest.fixture()
def store() -> IntelligenceStore:
    return IntelligenceStore("sqlite://")


# --- events, structure, no future leakage --------------------------------------
def test_event_records_carry_point_in_time_fields() -> None:
    b = walk()
    ev = structure.detect(b)
    assert ev
    for e in ev[:300]:
        assert e.confirm >= e.index
        assert e.known_at == int(b.t[e.confirm]) + b.step
        assert e.instrument == "AAA" and e.timeframe == "H1"
        assert e.algorithm and e.algorithm_version == structure.VERSION
        assert e.invalidation and e.status
        assert np.isfinite(e.price)
    with pytest.raises(ValueError):
        events.make_event(b, "x", "f", 10, 9, 1, 1.0, algorithm="a", version="1")


@pytest.mark.parametrize(
    "detect",
    [structure.detect, liquidity.interactions, sr.detect, candles.detect],
    ids=["structure", "liquidity", "support_resistance", "candles"],
)
def test_truncated_redetection_finds_every_visible_event(detect) -> None:
    b = walk(2200, seed=52)
    ev = detect(b)
    res = annotations.consistency_check(b, detect, ev, samples=10, seed=3)
    assert res["checked"] > 0
    assert res["consistent"], res["mismatches"]


def test_timeline_and_as_of_never_show_later_events() -> None:
    b = walk()
    tl = events.Timeline(structure.detect(b))
    t = int(b.t[1500])
    assert all(e.known_at <= t for e in tl.known_by(t))
    cut = events.as_of(b, t)
    assert int(cut.t[-1]) + b.step <= t


def test_structure_legs_and_state() -> None:
    b = walk()
    lg = structure.legs(b, 5, structure.StructureParams())
    assert lg and all(x["known"] >= x["end"] for x in lg)
    st = structure.state_at(b, len(b) - 1)
    assert "trend" in st or st


# --- sessions ---
def test_sessions_follow_daylight_saving() -> None:
    winter = int(datetime(2024, 1, 15, 21, 30, tzinfo=UTC).timestamp())
    summer = int(datetime(2024, 7, 15, 20, 30, tzinfo=UTC).timestamp())
    d = sessions.fx_day(np.array([winter, winter + 3600, summer, summer + 3600]))
    assert d[1] == d[0] + 1  # winter roll at 22:00 UTC
    assert d[3] == d[2] + 1  # summer roll at 21:00 UTC
    london_summer = int(datetime(2024, 7, 15, 7, 30, tzinfo=UTC).timestamp())
    london_winter = int(datetime(2024, 1, 15, 7, 30, tzinfo=UTC).timestamp())
    lab = sessions.session_labels(np.array([london_summer, london_winter]))
    assert lab[0] == "london" and lab[1] != "london"


# --- liquidity ---
def test_liquidity_sweep_rule_on_constructed_bars() -> None:
    close = np.full(120, 100.0) + np.sin(np.arange(120) / 3) * 0.2
    b = bars_from_close(close)
    lv = liquidity.Level("swing_high", "buy_side", 100.4, 60, 50)
    hi = b.high.copy()
    hi[80] = 100.45  # pierces the level by a fraction of ATR, closes back below
    b2 = Bars(
        b.instrument, b.timeframe, b.t, b.open, hi, b.low, b.close, b.volume, series="synthetic"
    )
    ev = liquidity.interactions(b2, lvls=[lv])
    names = [e.name for e in ev]
    assert names and names[0] == "liquidity_sweep"
    assert ev[0].direction == -1  # a rejected buy-side breach points down
    assert ev[0].confirm >= ev[0].index
    assert ev[0].context["level_kind"] == "swing_high"
    assert liquidity.OBSERVABILITY_NOTE


def test_liquidity_event_ids_are_unique_per_level() -> None:
    for seed in (4, 5):
        ev = liquidity.interactions(walk(3000, seed=seed))
        ids = [e.event_id for e in ev]
        assert len(ids) == len(set(ids))
    lv = liquidity.levels(walk(3000, seed=4))
    keys = [(x.kind, x.side, x.price, x.source_index) for x in lv]
    assert len(keys) == len(set(keys))


# --- zones ---
def test_zone_statistics_report_controls_and_correction() -> None:
    b = walk(4000, seed=7)
    zs = zones.detect(b)
    stats = zones.zone_stats(b, zs, seed=0)
    assert stats["rows"] and "Benjamini-Hochberg" in stats["multiple_testing"]
    for row in stats["rows"]:
        assert {"control", "p_value", "q_value", "verdict", "by_session"} <= set(row)
        # A random walk gives zones no special power over random controls.
        assert row["verdict"] == "no_difference_from_control", row["kind"]
    grid = zones.sensitivity(b)
    assert len(grid) >= 2


# --- regimes ---
def test_environment_label_is_mostly_neutral_on_random_walks() -> None:
    # Before 9.2 a random walk was labelled "breakout" about half the time.
    shares = []
    for seed in range(3):
        env = regimes._environment(walk(6000, seed=seed))
        shares.append(float(np.mean((env == "breakout") | (env == "reversal"))))
    assert np.mean(shares) < 0.2


def test_environment_label_detects_planted_continuation() -> None:
    rng = np.random.default_rng(4)
    r = rng.normal(0, 0.002, 6000)
    for _ in range(4):  # momentum: each return partly repeats the previous ones
        r[1:] += 0.6 * r[:-1]
    env = regimes._environment(bars_from_close(100 * np.exp(np.cumsum(r))))
    assert np.mean(env == "breakout") > 0.3


def test_hmm_and_cusum_detect_planted_volatility_change() -> None:
    rng = np.random.default_rng(0)
    r = np.r_[rng.normal(0, 0.001, 3000), rng.normal(0, 0.004, 3000)]
    b = bars_from_close(100 * np.exp(np.cumsum(r)))
    res = regimes.classify(b, train_end=4500)
    assert res.hmm.get("available")
    st = np.asarray(res.hmm["state"])
    wild = res.hmm["names"].index("turbulent")
    assert np.mean(st[3200:] == wild) > 0.9
    assert np.mean(st[200:2800] == wild) < 0.05
    assert any(2800 <= c["index"] <= 3400 for c in res.changes)
    tr = regimes.transitions(b, res)
    assert all(e.confirm >= e.index for e in tr)


# --- validation ladder and patterns ---------------------------------------------------
def test_random_walk_validates_no_pattern() -> None:
    pr = patterns.discover(walk(8000, seed=11), methods=("sax", "precursor"))
    assert pr["patterns"]
    assert not [
        p
        for p in pr["patterns"]
        if validation.at_least(p["evidence_level"], "out_of_sample_validated")
    ]


def test_planted_motif_is_found_and_validated() -> None:
    pr = patterns.discover(motif_series(), methods=("sax",), horizon=1)
    good = [
        p
        for p in pr["patterns"]
        if validation.at_least(p["evidence_level"], "out_of_sample_validated")
    ]
    assert good
    p = good[0]
    for key in (
        "dna",
        "occurrences",
        "sample_size",
        "evidence",
        "evidence_level",
        "regime_distribution",
        "expected_behavior",
        "failure_conditions",
    ):
        assert key in p
    assert p["dna"]["pattern_key"].startswith("pk_") and p["dna"]["definition"]
    ev = p["evidence"]
    assert {
        "train",
        "validation",
        "test",
        "walk_forward",
        "purged_kfold",
        "circular_shift_p",
    } <= set(ev)


def test_ladder_classification_rules() -> None:
    base = {"n": 200, "edge_atr": 0.2, "p": 0.001, "q": 0.001, "mde_atr": 0.05}
    v = {
        "train": dict(base),
        "validation": {"n": 50, "edge_atr": -0.1, "p": 0.2},
        "test": {"n": 50, "edge_atr": 0.1, "p": 0.2},
        "walk_forward": {"same_sign_share": 0.9},
        "circular_shift_p": 0.01,
    }
    assert validation.classify(v)[0] == "rejected"
    v["validation"]["edge_atr"] = 0.1
    assert validation.classify(v)[0] == "walk_forward_validated"
    # Same sign on both holdouts without combined significance is not validation.
    weak = {**v, "validation": {**v["validation"], "p": 0.9}, "test": {**v["test"], "p": 0.9}}
    assert validation.classify(weak)[0] == "statistically_supported"
    # A finding that fires on most bars is the baseline, not a pattern.
    assert validation.classify({**v, "coverage": 0.9})[0] == "statistically_supported"
    v["train"]["n"] = 5
    assert validation.classify(v)[0] == "requires_more_data"
    assert "robust_under_adversarial_testing" in validation.LEVELS


# --- multi-timeframe ---
def test_temporal_context_uses_only_closed_higher_bars() -> None:
    b = walk(3000)
    fr = mtf.frames(b, ["H4", "D1"])
    tc = mtf.TemporalContext(b, fr)
    for tf in ("H4", "D1"):
        ct = tc.layers[tf]["closed_time"]
        known = b.t + b.step
        ok = ct >= 0
        assert (ct[ok] <= known[ok]).all()
    snap = tc.snapshot(2000)
    assert set(snap["timeframes"]) >= {"H1", "H4", "D1"}


# --- profiles and cross-market -----------------------------------------------------------
def test_profile_is_versioned_and_tested() -> None:
    b = walk(4000)
    p1 = profiles.build(b, code_version="c1")
    p2 = profiles.build(b, code_version="c1")
    p3 = profiles.build(b, code_version="c2")
    assert p1["profile_version"] == p2["profile_version"] != p3["profile_version"]
    assert p1["sessions"]["definition"] and p1["tests"]
    assert all("q" in t for t in p1["tests"])
    assert p1["series"] == "synthetic"


def test_cross_market_lead_lag_planted_and_independent() -> None:
    a = walk(5000, seed=21, inst="AAA")
    rng = np.random.default_rng(5)
    ra = np.diff(np.log(a.close))
    rb = 0.5 * np.r_[0.0, 0.0, ra[:-2]] + rng.normal(0, 0.002, len(ra))
    b = bars_from_close(100 * np.exp(np.r_[0.0, np.cumsum(rb)]), inst="CCC")
    b = Bars("CCC", "H1", a.t.copy(), b.open, b.high, b.low, b.close, b.volume, series="synthetic")
    s = crossmarket.study(a, b)
    assert s["relationship"] == "predictive_lead_lag"
    assert any(r["leader"] == "a" and r["lag"] == 2 for r in s["lead_lag"]["confirmed"])
    assert "not established" in s["causality"]
    s2 = crossmarket.study(a, walk(5000, seed=23, inst="BBB"))
    assert s2["relationship"] == "no_relationship_detected"
    assert not crossmarket.study(a, walk(100, seed=2))["available"]


# --- hypotheses ---
def test_hypothesis_decision_rules() -> None:
    m = {
        "train": {"n_a": 100, "n_b": 100, "difference": 0.01, "p": 0.8, "q": 0.9, "mde_atr": 0.05},
        "validation": {"n_a": 20, "n_b": 20, "difference": 0.0, "p": 1},
        "test": {"n_a": 20, "n_b": 20, "difference": 0.0, "p": 1},
    }
    assert hypotheses.decide(m)[0] == "rejected"
    m["train"]["mde_atr"] = 0.5
    assert hypotheses.decide(m)[0] == "inconclusive"
    m["train"].update(p=0.001, q=0.001, difference=0.3)
    m["validation"]["difference"] = 0.2
    m["test"]["difference"] = 0.1
    # Same sign on both holdouts with no out-of-sample significance is not enough.
    assert hypotheses.decide(m)[0] == "inconclusive"
    m["validation"]["p"] = 0.24
    m["test"]["p"] = 0.17
    assert hypotheses.oos_combined_p(1.0, m["validation"], m["test"]) < 0.05
    assert hypotheses.decide(m)[0] == "accepted"
    m["test"]["difference"] = -0.1
    assert hypotheses.decide(m)[0] == "rejected"
    m["train"]["n_a"] = 5
    assert hypotheses.decide(m)[0] == "requires_more_data"


def test_retest_requires_a_recorded_reason() -> None:
    prev = [
        {
            "data_end": 100,
            "outcome": "rejected",
            "method_version": hypotheses.VERSION,
            "regime_at_end": "trend",
        }
    ]
    assert hypotheses.retest_reason([], data_end=100, regime_now=None) == (True, "first_test")
    assert hypotheses.retest_reason(prev, data_end=100, regime_now="trend")[0] is False
    assert hypotheses.retest_reason(prev, data_end=200, regime_now="trend") == (True, "new_data")
    assert hypotheses.retest_reason(prev, data_end=100, regime_now="range") == (
        True,
        "regime_change",
    )
    old = [{**prev[0], "method_version": "0.1"}]
    assert hypotheses.retest_reason(old, data_end=100, regime_now="trend") == (
        True,
        "newer_method_version",
    )


def test_hypothesis_engine_has_all_fields_and_rejects_itself(store, monkeypatch) -> None:
    b = walk(4000, seed=31)
    h = hypotheses.make("sweep_then_structure_shift", b)
    assert set(hypotheses.FIELDS) <= set(h) and len(hypotheses.FIELDS) >= 17

    def no_effect(h, ctx):
        z = {"n_a": 500, "n_b": 500, "mean_a": 0.0, "mean_b": 0.0, "difference": 0.001, "p": 0.9}
        return {
            "groups": {"a": 500, "b": 500},
            "train": {**z, "mde_atr": 0.05},
            "validation": dict(z),
            "test": dict(z),
            "by_regime": {},
            "by_year": {},
        }

    monkeypatch.setattr(hypotheses, "measure", no_effect)
    ctx = hypotheses.Context(b, [], {}, chrono_split(len(b)), np.array(["x"] * len(b)), {})
    eng = hypotheses.HypothesisEngine(store)
    r = eng.run(b, ctx=ctx)
    assert r["outcome_counts"]["rejected"] == r["tested"] > 0
    assert len(store.search_negative(kind="hypothesis")) == r["tested"]
    again = eng.run(b, ctx=ctx)
    assert again["tested"] == 0 and len(again["skipped"]) == r["tested"]


# --- adversarial ---
def test_challenge_breaks_a_random_walk_finding_and_marks_not_applicable() -> None:
    b = walk(5000, seed=41)
    det = challenge.event_detector(["mss_bull", "mss_bear"])
    idx, d = det(b)
    r = challenge.challenge(
        b, idx, d, detector=det, other_instruments={"BBB": walk(5000, seed=42, inst="BBB")}
    )
    assert r["verdict"] in ("broken", "insufficient_tests")
    assert r["evidence_level"] is None
    r2 = challenge.challenge(b, idx, d)
    na = [t for t in r2["tests"] if t["status"] == "not_applicable"]
    assert na and all(t["reason"] for t in na)
    assert r2["verdict"] != "robust" and len(r2["challenge_hash"]) == 64


# --- research memory and lineage ---
def test_store_immutability_lineage_and_jobs(store) -> None:
    pr = patterns.discover(walk(3000, seed=51), methods=("sax",))
    p = pr["patterns"][0]
    eid = store.save_pattern_evaluation(p)
    assert store.verify("research_pattern_evaluations", eid)
    with Session(store.engine) as s:
        row = s.get(PatternEvaluationRow, eid)
        row.evidence_level = "walk_forward_validated"
        with pytest.raises(StoreError):
            s.commit()
    with pytest.raises(StoreError):
        store.link("strategy", "s1", "pattern", "pk_unknown", "cites")
    with pytest.raises(StoreError):
        store.link("strategy", "s1", "observation", "o1", "skips a level")
    store.link("pattern", p["dna"]["pattern_key"], "observation", "evt_1", "derived_from")
    assert store.ancestry("pattern", p["dna"]["pattern_key"])
    job, created = store.create_job("manual", {"a": 1}, 0, "t")
    dup, created2 = store.create_job("manual", {"a": 1}, 0, "t")
    assert created and not created2 and dup["job_id"] == job["job_id"]
    with pytest.raises(StoreError):
        store.update_job(job["job_id"], status="completed")  # queued -> completed is invalid


def test_research_context_is_advisory_and_refuses_live(store) -> None:
    pr = patterns.discover(motif_series(), methods=("sax",), horizon=1)
    good = [p for p in pr["patterns"] if p["evidence_level"] == "walk_forward_validated"]
    assert good
    store.save_pattern_evaluation(good[0])
    key = good[0]["dna"]["pattern_key"]
    with pytest.raises(StoreError, match="synthetic"):
        interface.request_review(store, key, "alice", "looks interesting")
    with pytest.raises(StoreError):
        store.approve("pattern", key, "approved_for_live_trading", "alice", "no")
    with pytest.raises(StoreError):
        store.approve("pattern", key, interface.APPROVAL, "autonomous", "no")
    ctx = interface.research_context(store, "PLT")
    assert ctx["advisory_only"] and ctx["live_execution"] == "refused"
    assert ctx["items"] and not any(i["production_eligible"] for i in ctx["items"])
    with pytest.raises(LivePromotionRefused):
        interface.consume(ctx, "live")
    assert interface.consume(ctx, "paper") == []


def test_rankings_are_explained_and_never_profit_claims(store) -> None:
    rk = ranking.rankings(store, {"AAA": None})
    assert len(rk) == 7
    for lst in rk.values():
        assert lst["disclaimer"] == ranking.DISCLAIMER and lst["criteria"]
    item = rk["instruments_to_research"]["items"][0]
    assert all(c["explanation"] for c in item["criteria"])
    assert "profit" not in str(rk).lower()


def test_restudied_pair_counts_once_in_rankings(store) -> None:
    a = walk(3000, seed=31, inst="AAA")
    b = bars_from_close(a.close * 1.0, inst="BBB")
    for _ in range(3):
        store.save_relationship(crossmarket.study(a, b))
    assert len(store.relationships()) == 3  # history is kept
    assert len(store.relationships(latest=True)) == 1
    rk = ranking.rankings(store, {"AAA": None})
    assert len(rk["cross_market_relationships"]["items"]) == 1
    rel = next(
        c
        for c in rk["instruments_to_research"]["items"][0]["criteria"]
        if c["criterion"] == "cross_market_relevance"
    )
    assert rel["value"] < 1.0  # one pair, not three


# --- annotations and visualization ---------------------------------------------
def test_annotations_separate_knowledge_times() -> None:
    b = walk(2000)
    ev = structure.detect(b)
    anns = annotations.from_events(ev) + annotations.outcome_labels(b, ev)
    assert not annotations.verify_annotations(anns)
    kinds = {a["kind"] for a in anns}
    assert {"known_at_time", "confirmed_later", "retrospective"} <= kinds
    t = int(b.t[1000])
    vis = annotations.visible_at(anns, t)
    assert vis and all(a["kind"] != "retrospective" and a["visible_from"] <= t for a in vis)
    with pytest.raises(annotations.AnnotationError):
        annotations.from_trades(b, [{"entry_index": 3, "direction": 1}], "research")
    trades = annotations.from_trades(b, [{"entry_index": 3, "direction": 1, "id": 1}], "backtest")
    assert trades[0]["kind"] == "executed_trade"
    payload = annotations.chart_payload(b, ev, anns, start=900, end=1100)
    assert payload["events_hash"] == events.events_hash(ev)
    html = annotations.render_html(payload, [{"index": 950, "label": "x"}])
    assert "<svg" in html and 'src="http' not in html and "Synthetic series" in html
    real = annotations.render_html({**payload, "series": "historical"})
    assert "Synthetic series" not in real


# --- acquisition ---
def _bi5(rows: int = 60) -> bytes:
    raw = b"".join(
        struct.pack(">5if", i * 60, 2_000_000 + i, 2_000_010 + i, 1_999_990 + i, 2_000_020 + i, 1.0)
        for i in range(rows)
    )
    return lzma.compress(raw, format=lzma.FORMAT_ALONE)


def test_acquisition_keeps_raw_bytes_and_records_failures(tmp_path: Path) -> None:
    calls: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req.url.path)
        if "/00/06/" in req.url.path:
            return httpx.Response(404)
        if "/00/07/" in req.url.path:
            return httpx.Response(429)
        return httpx.Response(200, content=_bi5())

    ds = DatasetStore(tmp_path / "datasets")

    async def go() -> tuple[dict, dict]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            r1 = await acquire.acquire(
                tmp_path,
                ds,
                "XAUUSD",
                date(2024, 1, 5),
                date(2024, 1, 8),
                client=c,
                delay=0,
                backoff=0,
                retries=1,
            )
            r2 = await acquire.acquire(
                tmp_path,
                ds,
                "XAUUSD",
                date(2024, 1, 5),
                date(2024, 1, 8),
                client=c,
                delay=0,
                backoff=0,
                retries=1,
            )
            return r1, r2

    r1, r2 = asyncio.run(go())
    assert r1["day_status"] == {"failed": 1, "fetched": 2, "missing": 1}
    assert r1["failed_days"][0]["reason"] == "HTTP 429"
    assert r1["dataset"]["rows"] == 120
    assert r2["day_status"]["cached"] == 2
    # Tamper with the day that is re-acquired below. Two days were fetched, and
    # rglob order depends on the filesystem, so the file is named, not picked.
    raw = tmp_path / "raw" / "dukascopy" / "XAUUSD" / "2024" / "01" / "05.bi5"
    assert raw.exists()
    assert raw.with_suffix(".sha256").exists()
    bars = ds.load(r1["dataset"]["dataset_id"], r1["dataset"]["version"], allow_rejected=True)
    assert bars.meta["raw_manifest_hash"] == r1["raw_manifest_hash"]
    raw.write_bytes(b"tampered")
    r3 = asyncio.run(
        acquire.acquire(
            tmp_path,
            ds,
            "XAUUSD",
            date(2024, 1, 5),
            date(2024, 1, 5),
            client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
            delay=0,
        )
    )
    assert r3["day_status"] == {"corrupt_raw": 1} and r3["dataset"] is None
    with pytest.raises(acquire.AcquisitionError):
        asyncio.run(acquire.acquire(tmp_path, ds, "BTCUSD", date(2024, 1, 5), date(2024, 1, 5)))


# --- orchestrator ---
def _orc(
    tmp_path: Path, **limits
) -> tuple[orchestrator.Orchestrator, DatasetStore, IntelligenceStore]:
    ds = DatasetStore(tmp_path / "datasets")
    st = IntelligenceStore(f"sqlite:///{tmp_path / 'r.db'}")
    return orchestrator.Orchestrator(ds, st, orchestrator.Limits(**limits)), ds, st


def _wait(st: IntelligenceStore, jid: str, states: set[str], timeout: float = 180) -> dict:
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = st.job(jid)
        if j["status"] in states:
            return j
        time.sleep(0.05)
    return st.job(jid)


def test_manual_research_job_produces_traceable_report(tmp_path: Path) -> None:
    orc, ds, st = _orc(tmp_path)
    va = ds.save("synth_a", walk(3000, seed=61))
    vb = ds.save("synth_b", walk(3000, seed=62, inst="BBB"))
    cfg = orchestrator.manual_config(
        dataset_id="synth_a",
        version=va.version,
        depth="quick",
        compare_with=[{"dataset_id": "synth_b", "version": vb.version}],
    )
    job, created = orc.submit("manual", cfg)
    assert created and not orc.submit("manual", cfg)[1]
    j = orc.run_now(job["job_id"])
    assert j["status"] == "completed", j["error"]
    stages = j["result"]["stages"]
    assert set(orchestrator.STAGES) <= set(stages)
    assert stages["zones"]["status"] == "skipped"  # quick depth
    assert len(orchestrator.STEPS) == 11
    rep = st.report(stages["report"]["report_id"])
    assert len(rep["sections"]) == len(report.SECTIONS) == 19
    assert rep["sections"][0]["content"]["synthetic_warning"]
    assert j["result"]["code_version"] and j["result"]["events_hash"]
    assert j["result"]["dataset"]["label"].startswith("synth_a@")
    assert rep["subject"].startswith("AAA:H1:synth_a@")
    assert st.profiles(instrument="AAA")
    assert st.chart_events(dataset=j["result"]["dataset"]["label"], limit=5)
    # The stored report itself carries the code and every algorithm version.
    lim = {s["key"]: s["content"] for s in rep["sections"]}["limitations"]
    assert lim["code_version"] == j["result"]["code_version"]
    assert {"regimes", "liquidity", "hypotheses", "crossmarket"} <= set(lim["algorithm_versions"])


def test_pause_resume_cancel_and_recovery(tmp_path: Path) -> None:
    orc, ds, st = _orc(tmp_path, max_workers=1)
    v = ds.save("synth_a", walk(2000, seed=63))
    hit = threading.Event()

    def hook(jid: str, stage: str) -> None:
        if stage == "profile" and not hit.is_set():
            hit.set()
            orc.pause(jid)

    orc._stage_hook = hook
    j1, _ = orc.submit(
        "manual", orchestrator.manual_config(dataset_id="synth_a", version=v.version, depth="quick")
    )
    orc.start()
    j = _wait(st, j1["job_id"], {"paused", "failed", "completed"})
    assert j["status"] == "paused"
    assert j["checkpoint"]["done"][-1] == "profile"
    orc.resume(j1["job_id"])
    j = _wait(st, j1["job_id"], {"completed", "failed"})
    assert j["status"] == "completed", j["error"]
    orc.pause_all()
    j2, _ = orc.submit(
        "manual",
        orchestrator.manual_config(dataset_id="synth_a", version=v.version, depth="standard"),
    )
    assert orc.cancel(j2["job_id"])["status"] == "cancelled"
    orc.stop()
    j3, _ = orc.submit(
        "manual",
        orchestrator.manual_config(dataset_id="synth_a", version=v.version, depth="quick", seed=7),
    )
    st.update_job(j3["job_id"], status="running")  # a process died mid-job
    orc2 = orchestrator.Orchestrator(ds, st)
    assert orc2.recovered == [j3["job_id"]]
    assert st.job(j3["job_id"])["status"] == "queued"


def test_limits_schedules_and_scan(tmp_path: Path) -> None:
    orc, ds, st = _orc(tmp_path, max_job_seconds=0.0)
    v = ds.save("synth_a", walk(2000, seed=64))
    for i, s in enumerate(("BBB", "CCC")):
        ds.save(f"synth_{s}", walk(2000, seed=70 + i, inst=s))
    j, _ = orc.submit(
        "manual", orchestrator.manual_config(dataset_id="synth_a", version=v.version, depth="quick")
    )
    j = orc.run_now(j["job_id"])
    assert j["status"] == "failed" and "longer than" in j["error"]
    with pytest.raises(ValueError):
        orc.add_schedule("too often", "autonomous_scan", {}, 60)
    orc.add_schedule("nightly", "autonomous_scan", {"max_instruments": 1}, 300)
    assert orc.tick() == [] and len(orc.tick(time.time() + 301)) == 1
    orc2 = orchestrator.Orchestrator(ds, st)
    scan, _ = orc2.submit(
        "autonomous_scan", {"include": ["AAA", "BBB", "CCC"], "max_instruments": 2}
    )
    r = orc2.run_now(scan["job_id"])
    assert r["status"] == "completed", r["error"]
    u = r["result"]["stages"]["universe"]
    assert u["available"] == 3 and len(u["chosen"]) == 2 and u["dropped_by_limit"] == 1
    assert len(r["result"]["stages"]["queue_research"]["children"]) == 2


# --- API ---
def test_api_not_configured() -> None:
    client = TestClient(create_app(Settings(_env_file=None)))
    assert client.get("/api/v1/intelligence/status").json()["status"] == "not_configured"
    assert client.get("/api/v1/intelligence/jobs").status_code == 503
    assert client.get("/api/v1/intelligence/dashboard").json()["live_trading"] is False


def test_api_end_to_end(tmp_path: Path) -> None:
    client = TestClient(create_app(Settings(_env_file=None, research_data_path=str(tmp_path))))
    api = "/api/v1/intelligence"
    v = client.post(
        "/api/v1/discovery/datasets/synthetic",
        json={"dataset_id": "synth_api", "bars": 2500, "seed": 3},
    ).json()
    st = client.get(f"{api}/status").json()
    assert st["status"] == "ok" and st["live_trading"] is False and len(st["steps"]) == 11
    r = client.post(
        f"{api}/research",
        json={"dataset_id": "synth_api", "version": v["version"], "depth": "standard"},
    )
    assert r.status_code == 201, r.text
    jid = r.json()["job"]["job_id"]
    t0 = time.time()
    while time.time() - t0 < 180:
        job = client.get(f"{api}/jobs/{jid}").json()
        if job["status"] in ("completed", "failed"):
            break
        time.sleep(0.2)
    assert job["status"] == "completed", job["error"]
    rid = job["result"]["stages"]["report"]["report_id"]
    assert client.get(f"{api}/reports/{rid}").json()["report_hash"]
    assert "Research report" in client.get(f"{api}/reports/{rid}?format=md").text
    assert "<h1>" in client.get(f"{api}/reports/{rid}?format=html").text
    ch = client.post(
        f"{api}/chart",
        json={
            "dataset_id": "synth_api",
            "version": v["version"],
            "start": 1000,
            "end": 1300,
            "check_consistency": True,
        },
    ).json()
    assert ch["consistency"]["consistent"] and not ch["problems"]
    assert ch["events_hash"] == job["result"]["events_hash"]
    rp = client.post(
        f"{api}/replay",
        json={
            "dataset_id": "synth_api",
            "version": v["version"],
            "start": 1000,
            "frames": 5,
            "outcomes": True,
        },
    ).json()
    assert len(rp["frames"]) == 5
    assert (
        client.post(
            f"{api}/chart/html",
            json={"dataset_id": "synth_api", "version": v["version"], "start": 0, "end": 200},
        ).status_code
        == 200
    )
    pats = client.get(f"{api}/patterns").json()["patterns"]
    assert pats and all(p["series"] == "synthetic" for p in pats)
    key = pats[0]["pattern_key"]
    assert client.get(f"{api}/patterns/{key}").json()["lineage"]["descendants"]
    view = client.post(
        f"{api}/patterns/{key}/view", json={"dataset_id": "synth_api", "version": v["version"]}
    )
    assert view.status_code in (200, 404)
    rev = client.post(f"{api}/patterns/{key}/review", json={"actor": "alice", "reason": "test"})
    assert rev.status_code == 400
    rk = client.get(f"{api}/rankings").json()
    assert len(rk) == 7
    ctx = client.get(f"{api}/context/AAA").json()
    assert ctx["live_execution"] == "refused"
    assert client.get(f"{api}/hypotheses").json()["hypotheses"]
    assert (
        client.post(
            f"{api}/acquire", json={"symbol": "BTCUSD", "start": "2024-01-01", "end": "2024-01-02"}
        ).status_code
        == 400
    )
    assert (
        client.post(
            f"{api}/schedules", json={"name": "x", "scan": {}, "interval_s": 10}
        ).status_code
        == 422
    )
    dash = client.get(f"{api}/dashboard").json()
    for k in (
        "A_overview",
        "B_jobs",
        "C_universe",
        "D_profiles",
        "E_patterns",
        "F_hypotheses",
        "G_relationships",
        "H_rankings_note",
        "I_knowledge",
    ):
        assert k in dash
    assert client.post(f"{api}/autonomous/pause").json()["paused"] is True
    assert client.post(f"{api}/autonomous/stop").status_code == 200
    assert client.get(f"{api}/evidence-levels").json()["levels"]
