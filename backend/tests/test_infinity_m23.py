"""Infinity M23: microstructure, change points and the structural_break kind.

Known answers for every new measure (a planted Kyle lambda, a bid/ask bounce
of known width for Roll and Corwin-Schultz, all-buy and balanced flow for
VPIN), PELT checked against exhaustive optimal partitioning, BOCPD checked
for causality, the two new templates against planted and null data, their
forward-holdout tests, the structural_break question kind in a cycle, and
the two new compute routes with their holdout cut and route policy.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from research.amqi_x.knowledge import KnowledgeStore
from research.discovery.bars import Bars
from research.infinity import controls as c
from research.infinity import template_verify as tv
from research.infinity import templates as tp
from research.infinity.engine import KINDS, CycleConfig, Dataset, run_cycle, state
from research.infinity.holdout import HoldoutRegistry
from research.infinity.verification import VerifyConfig
from research.intelligence import regimes as rg
from research.quant import microstructure as ms

sys.path.insert(0, str(Path(__file__).parent))

LOCAL = ("127.0.0.1", 50000)
KYLE = "game_theory.kyle_lambda"
DRIFT = "statistics.drift_regimes"


def _bars(c_: np.ndarray, *, source: str = "binance", volume: np.ndarray | None = None,
          buy: np.ndarray | None = None, spread: np.ndarray | None = None,
          high: np.ndarray | None = None, low: np.ndarray | None = None) -> Bars:
    n = c_.size
    return Bars("SYN", "M1", 1_600_000_020 // 60 * 60 + np.arange(n, dtype=np.int64) * 60,
                c_, c_ if high is None else high, c_ if low is None else low, c_,
                np.ones(n) if volume is None else volume, spread=spread, source=source,
                series="synthetic", buy_volume=buy)


# ------------------------------------------------------------ microstructure
def test_kyle_lambda_recovers_a_planted_impact_with_hac_errors():
    rng = np.random.default_rng(1)
    n = 20_000
    v = rng.gamma(2.0, 50.0, n)
    buy = np.clip(0.5 + 0.2 * rng.normal(size=n), 0, 1) * v
    q = (2 * buy - v) / np.median(v)
    r = 0.002 * q + rng.normal(0, 0.001, n)
    k = ms.kyle_lambda(_bars(100 * np.exp(np.cumsum(r)), volume=v, buy=buy))
    assert k["available"] and k["flow_source"] == "taker_buy_volume"
    assert abs(k["lambda"] - 0.002) < 4 * k["se_slope"]
    assert k["hac_lags"] == ms.newey_west_lags(k["rows"]) > 0
    assert "forecasts nothing" in k["reading"]
    # Without taker flow there is no signed flow and no lambda.
    none = ms.kyle_lambda(_bars(100 * np.exp(np.cumsum(r)), volume=v))
    assert none["available"] is False and "taker-buy" in none["reason"]


def test_hac_errors_widen_under_autocorrelated_residuals():
    rng = np.random.default_rng(2)
    n = 4000
    x = np.zeros(n)
    e = np.zeros(n)
    for i in range(1, n):
        x[i] = 0.8 * x[i - 1] + rng.normal()
        e[i] = 0.8 * e[i - 1] + rng.normal()
    fit = ms.ols_hac(x, 0.5 * x + e)
    naive = ms.ols_hac(x, 0.5 * x + e, lags=0)
    assert fit["se_slope"] > 1.5 * naive["se_slope"]


def _bounce(seed: int, n: int, spread: float, sub: int = 100) -> tuple[np.ndarray, ...]:
    """An efficient log-price walk observed through a bid/ask bounce of
    relative width ``spread``: closes, and highs/lows of ``sub`` sub-ticks."""
    rng = np.random.default_rng(seed)
    m = np.exp(np.cumsum(rng.normal(0, 0.0003 / math.sqrt(sub), n * sub)))
    side = rng.choice((-1.0, 1.0), n * sub)
    p = (m * (1 + side * spread / 2)).reshape(n, sub)
    return p[:, -1], p.max(axis=1), p.min(axis=1)


def test_roll_and_corwin_schultz_recover_a_known_bounce_spread():
    close, high, low = _bounce(3, 20_000, 0.001)
    assert ms.roll_spread(close) == pytest.approx(0.001, rel=0.15)
    assert float(np.nanmean(ms.corwin_schultz(high, low))) == pytest.approx(0.001, rel=0.2)
    # A trending series (positive autocovariance) leaves Roll undefined, not zero.
    trend = 100 * np.exp(np.cumsum(0.001 + np.convolve(
        np.random.default_rng(4).normal(0, 0.001, 5000), np.ones(5), "same")))
    assert math.isnan(ms.roll_spread(trend))


def test_spread_estimators_are_read_against_the_measured_spread():
    close, high, low = _bounce(5, 2880 * 3, 0.0008)
    measured = np.full(close.size, 0.0008) * close
    b = _bars(close, source="dukascopy_ticks", volume=np.full(close.size, 30.0),
              spread=measured, high=high, low=low)
    out = ms.spread_validation(b, window=1440)
    assert out["measured_available"] and out["windows"] == 6
    assert out["measured_mean"] == pytest.approx(0.0008, rel=1e-6)
    assert out["roll_vs_measured"]["median_ratio"] == pytest.approx(1.0, abs=0.35)
    assert out["corwin_schultz_vs_measured"]["median_ratio"] == pytest.approx(1.0, abs=0.35)
    rep = ms.analyze(b)
    # Dukascopy volume counts quotes: Amihud and VPIN are refused, with the reason.
    assert rep["volume_kind"] == "quote_count"
    assert rep["amihud"]["available"] is False and "quotes" in rep["amihud"]["reason"]
    assert rep["vpin"]["available"] is False and rep["flow"]["source"] is None


def test_vpin_is_one_for_one_sided_flow_and_zero_for_balanced_flow():
    rng = np.random.default_rng(6)
    v = rng.gamma(2.0, 50.0, 5000)
    t = np.arange(v.size) * 60
    assert ms.vpin(v, v, t)["mean"] == pytest.approx(1.0)
    assert ms.vpin(v / 2, v, t)["mean"] == pytest.approx(0.0, abs=1e-12)
    out = ms.vpin(v * 0.75, v, t, bucket_volume=float(v.sum()) / 200)
    assert out["buckets"] == 200 and out["mean"] == pytest.approx(0.5, abs=1e-9)
    with pytest.raises(ms.MicrostructureError):
        ms.vpin(v[:50], v[:50], t[:50])


def test_without_taker_flow_vpin_uses_a_labelled_bvc_estimate():
    rng = np.random.default_rng(7)
    r = rng.normal(0, 0.001, 3000)
    b = _bars(100 * np.exp(np.cumsum(r)), volume=rng.gamma(2, 50, 3000))
    rep = ms.analyze(b)
    assert rep["vpin"]["available"] and rep["vpin"]["classification"] == "bvc_estimate"
    assert rep["kyle"]["available"] is False and rep["amihud"]["available"] is True
    frac = ms.bvc_buy_fraction(r)
    assert np.isnan(frac[:50]).all() and ((frac[50:] > 0) & (frac[50:] < 1)).all()


# ------------------------------------------------------------ change points
def _optimal_partition(y: np.ndarray, pen: float, m: int) -> tuple[float, list[int]]:
    """Exhaustive optimal partitioning (Jackson et al. 2005), O(n^2)."""
    n = y.size
    c1 = np.concatenate(([0.0], np.cumsum(y)))
    c2 = np.concatenate(([0.0], np.cumsum(y * y)))

    def cost(a: int, b: int) -> float:
        s = c1[b] - c1[a]
        return (c2[b] - c2[a]) - s * s / (b - a)

    F = [math.inf] * (n + 1)
    F[0] = -pen
    last = [0] * (n + 1)
    for t in range(m, n + 1):
        for s in [0, *range(m, t - m + 1)]:
            if t - s < m or F[s] == math.inf:
                continue
            v = F[s] + cost(s, t) + pen
            if v < F[t]:
                F[t], last[t] = v, s
    cps, t = [], n
    while t > 0:
        t = last[t]
        if t > 0:
            cps.append(t)
    return F[n], sorted(cps)


@pytest.mark.parametrize("seed", [0, 1, 2])
def test_pelt_matches_exhaustive_optimal_partitioning(seed):
    rng = np.random.default_rng(seed)
    y = np.concatenate([rng.normal(mu, 1, k) for mu, k in ((0, 40), (1.5, 30), (-0.5, 50))])
    for pen in (1.0, 2 * math.log(y.size), 20.0):
        out = rg.pelt(y, cost="mean", penalty=pen, min_size=5)
        best, cps = _optimal_partition(y, pen, 5)
        assert out["change_points"] == cps
        whole = float(((y - y.mean()) ** 2).sum())
        assert out["gain"] == pytest.approx(whole - best)


def test_pelt_finds_mean_and_variance_changes_and_none_in_noise():
    rng = np.random.default_rng(3)
    y = np.concatenate([rng.normal(0, 1, 300), rng.normal(2, 1, 300), rng.normal(-1, 1, 400)])
    assert rg.pelt(y, min_size=20)["change_points"] == [300, 600]
    y2 = np.concatenate([rng.normal(0, 1, 500), rng.normal(0, 3, 500), rng.normal(0, 1, 500)])
    assert rg.pelt(y2, cost="meanvar", min_size=20)["change_points"] == [500, 1000]
    assert rg.pelt(rng.normal(size=5000), min_size=20)["change_points"] == []
    with pytest.raises(ValueError):
        rg.pelt(np.array([0.0, np.nan, 1.0]))


def test_bocpd_is_causal_and_reports_when_each_change_was_detected():
    rng = np.random.default_rng(3)
    x = np.concatenate([rng.normal(0, 1, 300), rng.normal(2, 1, 300), rng.normal(-1, 1, 400)])
    full = rg.bocpd(x)
    assert [cp["index"] for cp in full["change_points"]] == [300, 600]
    for cp in full["change_points"]:
        assert cp["detected_at"] >= cp["index"]
        # The same run lengths from the prefix alone: nothing after the bar is read.
        k = cp["confirmed_at"] + 1
        assert np.array_equal(rg.bocpd(x[:k])["map_run_length"], full["map_run_length"][:k])
    # On single noisy values BOCPD raises occasional false changes, so the
    # timeline runs it on 20-bar means of the log-volatility series: on iid
    # returns that configuration stays (almost) quiet.
    false = 0
    for seed in range(10):
        lv = rg.log_vol_series(np.random.default_rng(seed).normal(0, 0.001, 9000))
        b = lv.reshape(-1, rg.BOCPD_BLOCK).mean(axis=1)
        b = (b - np.median(b)) / (np.median(np.abs(b - np.median(b))) * 1.4826)
        false += len(rg.bocpd(b, hazard=rg.BOCPD_HAZARD)["change_points"])
    assert false <= 2


def test_the_timeline_lanes_find_planted_volatility_regimes_with_timestamps():
    rng = np.random.default_rng(3)
    n = 12_000
    r = rng.normal(0, 0.001, n) * np.repeat([1.0, 3.0, 1.0], n // 3)
    c_ = 100 * np.exp(np.cumsum(r))
    b = _bars(c_, high=c_ * 1.0002, low=c_ * 0.9998, source="synthetic")
    tl = rg.timeline(b)
    lanes = tl["lanes"]
    assert {k: v["causal"] for k, v in lanes.items() if "causal" in v} == {
        "trend": True, "volatility": True, "hmm": True, "pelt_volatility": False,
        "bocpd": True, "pelt_drift": False}
    cps = [p["index"] for p in lanes["pelt_volatility"]["change_points"]]
    assert len(cps) == 2 and abs(cps[0] - 4000) <= 20 and abs(cps[1] - 8000) <= 20
    states = [s["state"] for s in lanes["pelt_volatility"]["segments"]]
    assert states[1] == "high" and states[0] != "high" and states[2] != "high"
    bo = lanes["bocpd"]["change_points"]
    assert len(bo) == 2 and all(p["detected_at_index"] >= p["index"] for p in bo)
    assert all(p["t"] == int(b.t[p["index"]]) for p in bo)
    seg = lanes["trend"]["segments"]
    assert seg[0]["start"] == int(b.t[0]) and seg[-1]["end"] == int(b.t[-1])
    assert tl["data_hash"] == b.content_hash()
    with pytest.raises(ValueError, match="at most"):
        rg.timeline(_bars(np.ones(rg.TIMELINE_MAX_BARS + 1)))


# ------------------------------------------------------------ templates
def test_the_new_templates_say_which_question_kind_asks_them():
    kyle, drift = tp.get(KYLE), tp.get(DRIFT)
    assert kyle.family == "flow" and kyle.question_kind == "template"
    assert drift.family == "breaks" and drift.question_kind == "structural_break"
    assert "structural_break" in KINDS and drift.discipline in tp.DISCIPLINES
    assert not kyle.verifiable_by_m9 and not drift.verifiable_by_m9
    flow = c.generate_m14("tpl_kyle", 3000, 1)
    plain = c.generate_m14("tpl_random_walk", 3000, 1)
    assert kyle.testable(flow) == (True, "")
    assert kyle.testable(plain)[0] is False and "signed order flow" in kyle.testable(plain)[1]
    assert tp.offered(plain, kind="structural_break")[0] == [DRIFT]
    assert DRIFT not in tp.offered(plain, kind="template")[0]
    gm = tp.get("game_theory.glosten_milgrom").describe()
    assert "Dukascopy" in gm["not_testable_reason"]


@pytest.mark.parametrize("seed", [11, 1011])
def test_kyle_rejects_independent_flow_and_its_placebo(seed):
    b = c.generate_m14("tpl_flow_independent", 6000, seed)
    st = state(b)
    assert tp.run(KYLE, st, b, null_runs=49, seed=seed)["status"] != "statistically_interesting"
    planted = c.generate_m14("tpl_kyle", 6000, seed)
    res = tp.run(KYLE, state(planted), planted, null_runs=49, seed=seed)
    assert res["parameters"]["lambda"] > 0
    assert res["statistic"]["test_r2"] > res["statistic"]["unsigned_volume_test_r2"]


@pytest.mark.parametrize("name", ["tpl_garch_drift", "tpl_ar1_drift"])
def test_drift_regimes_stay_quiet_on_clustering_and_short_memory(name):
    for seed in (11, 1011):
        b = c.generate_m14(name, 6000, seed)
        assert tp.run(DRIFT, state(b), b, null_runs=39, seed=seed)["status"] != (
            "statistically_interesting")


def test_the_holdout_tests_fix_the_research_coefficients():
    b = c.generate_m14("tpl_kyle", 8000, 3)
    res = tp.run(KYLE, state(b.slice(0, 6000)), b.slice(0, 6000), null_runs=49, seed=3)
    assert res["status"] == "statistically_interesting"
    out = tv.holdout_test(tp.get(KYLE), res, b.slice(6000, 8000), b.slice(0, 6000),
                          alpha=0.05, null_runs=49, seed=3)
    assert out["passed"] is True
    assert out["statistic"]["flow_scale_from_research"] == res["parameters"]["flow_scale"]
    ind = c.generate_m14("tpl_flow_independent", 2000, 4)
    assert tv.holdout_test(tp.get(KYLE), res, ind, b, alpha=0.05, null_runs=49,
                           seed=3)["passed"] is False
    d = c.generate_m14("tpl_drift_regimes", 9000, 5)
    dres = tp.run(DRIFT, state(d.slice(0, 6000)), d.slice(0, 6000), null_runs=39, seed=5)
    assert dres["status"] == "statistically_interesting"
    hold = tv.holdout_test(tp.get(DRIFT), dres, d.slice(6000, 9000), d, alpha=0.05,
                           null_runs=39, seed=5)
    assert hold["passed"] is True
    assert hold["statistic"]["penalty"] == dres["parameters"]["penalty_train"]
    assert hold["statistic"]["ar1_phi"] == dres["parameters"]["ar1_phi_train"]


def test_a_structural_break_cycle_records_a_model_test_and_verifies_it():
    bars = c.generate_m14("tpl_drift_regimes", 9000, 5)
    store = KnowledgeStore("sqlite://")
    HoldoutRegistry(store).register(dataset_id="syn_d", version="v1", bars=bars,
                                    holdout_start=int(bars.t[6000]), budget=5)
    cfg = CycleConfig(max_questions=4, kinds=("structural_break",), seed=1,
                      template_null_runs=39, replication_null_runs=39)
    run_cycle(store, [Dataset("syn_d", "v1", bars)], cfg)
    qs = [r["payload"] for r in store.records(kind="research_question", limit=20)]
    assert [q["kind"] for q in qs] == ["structural_break"]
    assert qs[0]["key"].startswith("structural_break|") and "PELT" in qs[0]["question"]
    rec = next(r for r in store.records(kind="model_test", limit=20)
               if r["payload"]["template"]["template"] == DRIFT)
    assert rec["data_end"] < int(bars.t[6000])
    assert rec["payload"]["template"]["status"] == "statistically_interesting"
    rep = tv.TemplateVerifier(store, lambda d, v: bars).run(rec["record_id"], VerifyConfig())
    assert rep["payload"]["verdict"] == "out_of_sample_supported", rep["payload"]["reasons"]
    # The template kind alone does not ask the break template.
    s2 = KnowledgeStore("sqlite://")
    run_cycle(s2, [Dataset("syn_d", "v1", bars.slice(0, 6000))],
              CycleConfig(max_questions=12, kinds=("template",), seed=1,
                          template_null_runs=19, replication_null_runs=19))
    assert all(DRIFT not in r["payload"]["key"]
               for r in s2.records(kind="research_question", limit=50))


# -------------------------------------------------------------------- API
def _app(tmp_path: Path) -> Any:
    from app.config.settings import Settings
    from app.main import create_app

    return create_app(Settings(research_data_path=str(tmp_path / "research"),
                               workflow_url=f"sqlite:///{tmp_path / 'wf.db'}"))


def test_the_new_compute_routes_cut_at_the_holdout_and_are_policed(tmp_path):
    from fastapi.testclient import TestClient

    from app.security.route_policy import POLICY

    for key in (("POST", "/intelligence/regimes/timeline"), ("POST", "/quant/microstructure")):
        pol = POLICY[key]
        assert (pol.auth, pol.permission, pol.mutation, pol.audit) == (
            "authenticated", "research:read", "compute", True)
    assert len(POLICY) >= 395  # M22 393 + the timeline and microstructure routes; M24 adds 5
    app = _app(tmp_path)
    rt = app.state.infinity
    b = c.generate_m14("tpl_kyle", 4000, 2)
    rt.datasets.save("syn_k", b)
    d = next(x for x in rt.datasets.list() if x["dataset_id"] == "syn_k")
    ref = {"dataset_id": d["dataset_id"], "version": d["version"]}
    client = TestClient(app, client=LOCAL)
    ms_ = client.post("/api/v1/quant/microstructure", json=ref)
    assert ms_.status_code == 200, ms_.text
    body = ms_.json()
    assert body["holdout_cut"] is None and body["rows"] == 4000
    assert body["kyle"]["available"] and body["kyle"]["lambda"] > 0
    assert body["vpin"]["classification"] == "taker_buy_volume"
    tl = client.post("/api/v1/intelligence/regimes/timeline", json=ref)
    assert tl.status_code == 200, tl.text
    assert tl.json()["rows"] == 4000 and set(tl.json()["lanes"]) >= {"bocpd", "pelt_volatility"}
    full = rt.load(d["dataset_id"], d["version"])
    HoldoutRegistry(rt.store).register(dataset_id=d["dataset_id"], version=d["version"],
                                       bars=full, holdout_start=int(full.t[3000]), budget=5)
    cut_ms = client.post("/api/v1/quant/microstructure", json=ref).json()
    cut_tl = client.post("/api/v1/intelligence/regimes/timeline", json=ref).json()
    for out in (cut_ms, cut_tl):
        assert out["holdout_cut"] == int(full.t[3000]) and out["research_rows"] == 3000
        assert out["end"] < int(full.t[3000])
    late = client.post("/api/v1/intelligence/regimes/timeline", json={**ref, "start": 3500})
    assert late.status_code == 400 and "holdout cut" in late.text
    assert client.post("/api/v1/quant/microstructure",
                       json={**ref, "extra": 1}).status_code == 422


def test_an_omitted_start_reads_the_latest_research_rows(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app.api.v1 import quant as quant_api

    monkeypatch.setattr(rg, "TIMELINE_MAX_BARS", 1000)
    monkeypatch.setattr(quant_api, "MAX_MICROSTRUCTURE_BARS", 1500)
    app = _app(tmp_path)
    rt = app.state.infinity
    rt.datasets.save("syn_w", c.generate_m14("tpl_kyle", 4000, 3))
    d = next(x for x in rt.datasets.list() if x["dataset_id"] == "syn_w")
    ref = {"dataset_id": d["dataset_id"], "version": d["version"]}
    client = TestClient(app, client=LOCAL)
    tl = client.post("/api/v1/intelligence/regimes/timeline", json=ref).json()
    ms_ = client.post("/api/v1/quant/microstructure", json=ref).json()
    assert tl["range"] == [3000, 4000] and tl["rows"] == 1000
    assert ms_["range"] == [2500, 4000] and ms_["rows"] == 1500
    too_long = client.post("/api/v1/intelligence/regimes/timeline", json={**ref, "start": 0})
    assert too_long.status_code == 400 and "at most 1000" in too_long.text
