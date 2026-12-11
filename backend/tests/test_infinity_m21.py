"""Infinity M21: market physics.

Every estimator is checked on a system whose answer is known (the logistic
and Henon maps, white noise, fractional Gaussian noise, a random walk, an
ARCH process). Every physics template finds its structure in a planted
positive control, stays quiet on a linear Gaussian process, says when the
data are too short, and joins the cycle with a placebo. The profile route
reads only research rows and never a holdout.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from research.amqi_x.knowledge import KnowledgeStore
from research.infinity import controls as c
from research.infinity import physics as ph
from research.infinity import templates as tp
from research.infinity.engine import CycleConfig, Dataset, run_cycle, state
from research.infinity.holdout import HoldoutRegistry

sys.path.insert(0, str(Path(__file__).parent))

V = "/api/v1/infinity"
LOCAL = ("127.0.0.1", 50000)
PHYSICS = [i for i in tp.ORDER if tp.get(i).family == "physics"]


def _logistic(n: int, seed: int = 1) -> np.ndarray:
    return c._logistic(n, np.random.default_rng(seed)) / 0.01 + 0.5


def _henon(n: int, seed: int = 1) -> np.ndarray:
    return c._henon(n, np.random.default_rng(seed)) / 0.01


def _acf1(x: np.ndarray) -> float:
    x = x - x.mean()
    return float((x[1:] * x[:-1]).sum() / (x * x).sum())


# ------------------------------------------------------------ surrogates
def test_surrogates_keep_what_they_claim_to_keep():
    x = c._ar1(4096, np.random.default_rng(0))
    rng = np.random.default_rng(1)
    s = ph.iaaft(x, rng)
    assert np.array_equal(np.sort(s), np.sort(x))  # exactly the same values
    assert abs(_acf1(s) - _acf1(x)) < 0.05  # and the linear correlation
    sh = ph.shuffle(x, rng)
    assert np.array_equal(np.sort(sh), np.sort(x)) and abs(_acf1(sh)) < 0.06
    pr = ph.phase_randomised(x, rng)
    assert np.allclose(np.abs(np.fft.rfft(pr - pr.mean()))[1:],
                       np.abs(np.fft.rfft(x - x.mean()))[1:], rtol=1e-6)
    assert ph.SURROGATES.keys() == {"shuffle", "phase", "iaaft"}


# ------------------------------------------------------------ estimators
def test_lyapunov_exponents_of_known_chaotic_maps():
    lam = ph.lyapunov(_logistic(1000), dim=1)["lambda"]
    assert abs(lam - math.log(2)) < 0.03, lam  # logistic map at r = 4: ln 2
    for dim in (2, 3):
        assert abs(ph.lyapunov(_logistic(1000), dim=dim)["lambda"] - math.log(2)) < 0.03
    henon = ph.lyapunov(_henon(1000), dim=2)["lambda"]
    assert abs(henon - 0.419) < 0.05, henon  # Henon map: about 0.42


def test_the_henon_correlation_dimension_saturates_and_noise_does_not():
    cd = ph.correlation_dimension(_henon(1000))
    sat = ph.saturation(cd["D2"], cd["limit"])
    assert sat["saturated"] and 1.1 < sat["plateau"] < 1.35, sat  # about 1.21
    noise = ph.correlation_dimension(np.random.default_rng(2).normal(size=1000))
    nsat = ph.saturation(noise["D2"], noise["limit"])
    assert not nsat["saturated"] and "still changes" in nsat["reason"]
    assert noise["limit"] == pytest.approx(6.0)  # Eckmann-Ruelle: 2 log10(1000)


def test_dfa_recovers_known_scaling_exponents():
    rng = np.random.default_rng(3)
    w = rng.normal(size=8192)
    assert abs(ph.dfa(w)["alpha"] - 0.5) < 0.07
    assert abs(ph.dfa(np.cumsum(w))["alpha"] - 1.5) < 0.08
    fgn = c._fgn(8192, 0.7, rng)
    assert abs(ph.dfa(fgn)["alpha"] - 0.7) < 0.08
    assert abs(ph.mfdfa(w)["width"]) < 0.1  # a monofractal


def test_entropies_of_known_series():
    rng = np.random.default_rng(4)
    w = rng.normal(size=4096)
    assert ph.permutation_entropy(w) > 0.99
    assert ph.permutation_entropy(np.arange(500.0)) == 0.0
    assert ph.permutation_entropy(_logistic(4096)) < 0.8  # forbidden patterns
    assert abs(ph.sample_entropy(w[:1000]) - 2.2) < 0.3
    assert ph.sample_entropy(np.sin(np.arange(1000) * 0.2)) < 0.5


def test_bds_and_time_reversal_on_known_processes():
    rng = np.random.default_rng(5)
    w = ph.bds(rng.normal(size=1000))["W"]
    assert all(abs(v) < 3 for v in w.values()), w
    e = rng.normal(size=1000)
    arch = np.zeros(1000)
    for i in range(1, 1000):
        arch[i] = e[i] * math.sqrt(0.2 + 0.7 * arch[i - 1] ** 2)
    assert min(ph.bds(arch)["W"].values()) > 5
    assert abs(ph.time_reversal(c._ar1(4000, rng))) < 0.15  # linear Gaussian: reversible
    assert abs(ph.time_reversal(_henon(4000))) > 0.3


def test_the_iaaft_null_has_its_stated_size_on_a_linear_gaussian_process():
    """False-positive calibration: on 40 AR(1) series the surrogate tests at
    alpha = 0.05 (19 surrogates) reject about 5% of the time."""
    rng = np.random.default_rng(6)
    hits = {"bds": 0, "pe": 0}
    for _ in range(40):
        x = c._ar1(600, rng)
        sur = [ph.iaaft(x, rng) for _ in range(19)]
        b = ph._bds_stat(x)
        hits["bds"] += ph.surrogate_p(b, [ph._bds_stat(s) for s in sur]) <= 0.05
        pe = ph.permutation_entropy(x, order=3)
        hits["pe"] += ph.surrogate_p(pe, [ph.permutation_entropy(s, order=3) for s in sur],
                                     lower=True) <= 0.05
    # expected 2 of 40; P(X >= 7 | n = 40, p = 0.05) is about 0.014
    assert hits["bds"] <= 6 and hits["pe"] <= 6, hits


# ------------------------------------------------------------ templates
def test_physics_templates_state_their_claims_and_minimum_lengths():
    # M21 made the registry version 2; M23 (flow and breaks) made it 3.
    assert len(PHYSICS) == 4 and int(tp.VERSION.rsplit("-", 1)[1]) >= 2
    for tid in PHYSICS:
        t = tp.get(tid)
        d = t.describe()
        assert d["family"] == "physics" and not d["verifiable_by_m9"]
        assert "surrogate" in d["baseline"].lower() and "IAAFT" in d["placebo"]
        short = c.generate_m14("tpl_random_walk", t.min_rows - 1, 1)
        ok, why = t.testable(short)
        assert not ok and why == f"needs at least {t.min_rows} bars"
    assert tp.get("physics.multifractality").min_rows == 10000
    out = tp.run("physics.multifractality", state(short := c.generate_m14("tpl_garch", 6000, 1)),
                 short)
    assert out["status"] == "not_testable" and out["primary_p"] is None


def test_flat_filler_bars_make_the_physics_templates_refuse():
    """Dukascopy candles carry flat, zero-volume bars while FX is closed (CP-034):
    ties then dominate every physics measure, so the templates refuse."""
    b = c.generate_m14("tpl_garch", 6000, 5)
    close = b.close.copy()
    for start in range(1000, 6000, 1500):  # a flat "weekend" every 1,500 bars
        close[start:start + 120] = close[start - 1]
    flat = type(b)(instrument=b.instrument, timeframe=b.timeframe, t=b.t, open=close,
                   high=close, low=close, close=close, volume=b.volume, source=b.source,
                   series=b.series, meta=b.meta)
    zr = ph.zero_returns(ph.log_returns(flat.close))
    assert zr["longest_run"] == 120 and zr["share"] > ph.ZERO_LIMIT
    run_ids, refused = tp.offered(flat, PHYSICS)
    assert run_ids == [] and len(refused) == 4
    why = {r["template"]: r["reason"] for r in refused}
    assert why.pop("physics.multifractality") == "needs at least 10000 bars"  # checked first
    assert all("exactly zero" in r and "longest run 120" in r for r in why.values())
    assert tp.offered(b, PHYSICS)[0] == [i for i in PHYSICS if i != "physics.multifractality"]
    prof = ph.profile(ph.log_returns(flat.close), surrogates=9)
    assert prof["data_check"]["reliable"] is False
    assert all(not m["reliable"] and m["reading"].startswith("not reliable")
               for m in prof["measurements"])
    assert ph.profile(ph.log_returns(b.close), surrogates=9)["data_check"]["reliable"] is True


def test_the_chaos_template_runs_surrogates_only_when_its_structure_holds():
    rw = c.generate_m14("tpl_random_walk", 3000, 2)
    res = tp.run("physics.low_dim_chaos", state(rw), rw, null_runs=39, seed=2)
    assert res["status"] == "rejected"
    assert res["statistic"]["train"]["surrogates_run"] == 0
    assert "D2 still changes" in res["reasons"][0]
    hn = c.generate_m14("tpl_henon", 3000, 2)
    res = tp.run("physics.low_dim_chaos", state(hn), hn, null_runs=39, seed=2)
    assert res["status"] == "statistically_interesting", res["reasons"]
    tr = res["statistic"]["train"]
    assert tr["surrogates_run"] == 39 and tr["lambda1"] > 0
    assert 1.0 < tr["saturation"]["plateau"] < 1.5 and tr["value"] < tr["iaaft_median"]
    pl = tp.run("physics.low_dim_chaos", state(hn), hn, null_runs=39, seed=2, placebo=True)
    assert pl["status"] != "statistically_interesting"


def test_multifractality_power_meets_the_floor_at_its_calibrated_length():
    out = c.run_m14_scenario("tpl_cascade", seeds=10, permutations=49)
    assert out["rows_per_series"] == 20000
    assert out["passed"] and out["checks"]["physics.multifractality_power"]["rate"] >= 0.8


def test_physics_templates_stay_quiet_on_a_linear_gaussian_process():
    out = c.run_m14_scenario("tpl_ar1_gauss", seeds=2, permutations=49)
    assert out["passed"]
    assert sorted(out["checks"]) == sorted(f"{t}_false_positive" for t in PHYSICS)
    assert all(v["count"] == 0 for v in out["checks"].values())


def test_a_physics_cycle_records_model_tests_with_placebos_and_replication():
    a = c.generate_m14("tpl_garch", 6000, 3)
    b = c.generate_m14("tpl_garch", 6000, 4)
    store = KnowledgeStore("sqlite://")
    cfg = CycleConfig(max_questions=6, kinds=("template",), seed=1, template_null_runs=39,
                      replication_null_runs=39,
                      templates=("physics.nonlinear_dependence", "physics.low_dim_chaos"))
    out = run_cycle(store, [Dataset("g_a", "v1", a), Dataset("g_b", "v1", b)], cfg)
    assert out["questions_run"] == 2 and out["candidates"] == 4
    assert out["negative_controls"] == {"tested": 2, "passed_wrongly": []}
    good = {r["subject"]: r for r in out["results"]
            if "statistically_interesting" in r["classifications"]}
    assert set(good) == {"template:physics.nonlinear_dependence"}
    assert good["template:physics.nonlinear_dependence"]["reproduced_on"] == ["g_b@v1"]
    mt = store.records(kind="model_test", limit=10)
    tpls = {r["payload"]["template"]["template"] for r in mt}
    assert tpls == {"physics.nonlinear_dependence", "physics.low_dim_chaos"}
    for r in mt:
        stat = r["payload"]["template"]["statistic"]
        assert stat["physics_version"] == ph.VERSION and stat["surrogates_per_null"] == 39
    assert not store.records(kind="equation", limit=10)  # physics claims are not equations


# ------------------------------------------------------------ profile route
def _app(tmp_path: Path) -> Any:
    from app.config.settings import Settings
    from app.main import create_app

    return create_app(Settings(research_data_path=str(tmp_path / "research"),
                               workflow_url=f"sqlite:///{tmp_path / 'wf.db'}"))


def test_the_profile_reads_only_research_rows_and_never_the_holdout(tmp_path):
    from fastapi.testclient import TestClient

    app = _app(tmp_path)
    rt = app.state.infinity
    bars = c.generate_m14("tpl_garch", 4000, 7)
    rt.datasets.save("garch_x", bars)
    label = [f"{d['dataset_id']}@{d['version']}" for d in rt.datasets.list()][0]
    reg = HoldoutRegistry(rt.store)
    h = reg.register(dataset_id=label.split("@")[0], version=label.split("@")[1], bars=bars,
                     holdout_start=int(bars.t[3000]), budget=5)
    client = TestClient(app, client=LOCAL)
    r = client.post(f"{V}/physics/profile", json={"dataset": label, "surrogates": 9})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["research_rows"] == 3000 and body["holdout_cut"] == int(bars.t[3000])
    assert body["data_end"] < int(bars.t[3000])
    names = [m["name"] for m in body["measurements"]]
    assert names == ["dfa_alpha", "mfdfa_width", "permutation_entropy", "sample_entropy",
                     "bds_w2", "time_reversal", "lyapunov_lambda1",
                     "correlation_dimension_m6"]
    assert body["surrogates"] == 9 and "not tested claims" in body["note"]
    assert all(0 < m["p"] <= 1 and m["reading"] for m in body["measurements"])
    assert reg.get(h["record_id"])["accesses"] == []  # the holdout was never read
    # The same request gives the same numbers.
    again = client.post(f"{V}/physics/profile", json={"dataset": label, "surrogates": 9})
    assert again.json()["measurements"] == body["measurements"]
    # Refusals: too few research rows, unknown data, out-of-range surrogates.
    reg.retire(h["record_id"], "replaced in this test", actor="test")
    reg.register(dataset_id=label.split("@")[0], version=label.split("@")[1], bars=bars,
                 holdout_start=int(bars.t[1200]), budget=5)
    short = client.post(f"{V}/physics/profile", json={"dataset": label, "surrogates": 9})
    assert short.status_code == 400 and "1500" in short.json()["error"]["message"]
    assert client.post(f"{V}/physics/profile",
                       json={"dataset": "nope@v1"}).status_code == 400
    assert client.post(f"{V}/physics/profile",
                       json={"dataset": label, "surrogates": 5}).status_code == 422
    assert client.post(f"{V}/physics/profile",
                       json={"dataset": label, "extra": 1}).status_code == 422


def test_the_profile_route_is_an_audited_authenticated_compute_read(tmp_path):
    from test_phase14_api import Env

    from app.security.route_policy import POLICY

    assert len(POLICY) >= 393  # M20 392 + the physics profile; M23 adds two and holds the count
    pol = POLICY[("POST", "/infinity/physics/profile")]
    assert (pol.auth, pol.permission, pol.mutation, pol.rate, pol.audit) == (
        "authenticated", "research:read", "compute", "heavy", True)
    env = Env(tmp_path)
    url = f"{V}/physics/profile"
    assert env.call("POST", url, json={"dataset": "x@1"}).status_code == 401
    r = env.call("POST", url, env.h("observer"), json={"dataset": "x@1"})
    assert r.status_code in (400, 503), r.text  # allowed through; no such dataset
