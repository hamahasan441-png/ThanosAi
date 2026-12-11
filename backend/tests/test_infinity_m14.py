"""Infinity M14: cross-disciplinary model templates.

Each template is one pre-specified, falsifiable claim borrowed from physics,
control or game theory. These tests check that every template states its
mapping and how it fails, detects what is planted, stays quiet on its null,
refuses what the data cannot test, joins the cycle-wide BH family with a
placebo, and that only templates whose claim is one linear equation reach M9.
"""

from __future__ import annotations

import re
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from research.amqi_x.knowledge import KnowledgeStore
from research.discovery.bars import Bars
from research.infinity import controls as c
from research.infinity import mathlab, temporal
from research.infinity import templates as tp
from research.infinity.engine import CycleConfig, Dataset, run_cycle, state
from research.infinity.finding import FindingError, from_record
from research.infinity.holdout import HoldoutRegistry
from research.infinity.verification import Verifier, VerifyConfig

sys.path.insert(0, str(Path(__file__).parent))

V = "/api/v1/infinity"
LOCAL = ("127.0.0.1", 50000)
FAST = VerifyConfig(permutations=49, cv_permutations=49, max_rows=None)
# tpl_cascade (M21 multifractality) has a calibrated power of 0.8 at 20,000 bars,
# so two fixed seeds would fail by design; test_infinity_m21 checks it over ten.
POWER = [n for n, t in c.M14_SCENARIOS.items() if "power" in t and n != "tpl_cascade"]


def _cfg(**kw: Any) -> CycleConfig:
    base = {"max_questions": 12, "kinds": ("template",), "seed": 1,
            "template_null_runs": 49, "replication_null_runs": 49}
    return CycleConfig(**(base | kw))


# ------------------------------------------------------------- registry
def test_every_template_states_its_claim_and_how_it_fails():
    cat = tp.catalogue()
    assert [t["id"] for t in cat] == list(tp.ORDER) and len(cat) == 14  # 9 + 4 (M21) + 1 (M23)
    # M23 added the statistics discipline (statistics.drift_regimes).
    assert {t["discipline"] for t in cat} == {"physics", "control", "game_theory", "statistics"}
    for t in cat:
        for k in ("model", "reference", "prediction", "baseline", "falsification", "placebo"):
            assert isinstance(t[k], str) and len(t[k]) > 10, (t["id"], k)
        assert t["mapping"] and t["required_data"] and t["limitations"]
        assert t["version"] == tp.VERSION
    with pytest.raises(tp.TemplateError):
        tp.get("physics.perpetual_motion")


def test_templates_the_data_cannot_test_refuse_with_a_reason():
    kyle = tp.get("game_theory.kyle_lambda")
    gm = tp.get("game_theory.glosten_milgrom")
    plain = c.generate_m14("tpl_random_walk", 3000, 1)
    spread = c.generate_m14("tpl_spread", 3000, 1)
    for bars in (None, plain, spread):
        ok, why = kyle.testable(bars)
        assert not ok and "signed order flow" in why
    assert gm.testable(plain) == (False, "these bars carry no usable spread")
    assert gm.testable(spread)[0] is True
    assert tp.get("physics.anomalous_diffusion").testable(plain.slice(0, 200))[0] is False
    run_ids, refused = tp.offered(plain)
    assert "game_theory.glosten_milgrom" not in run_ids and "game_theory.kyle_lambda" not in run_ids
    # M21: 3,000 bars are too few for the physics templates (1,500 per the
    # pairwise ones is met; multifractality needs 10,000).
    assert {r["template"] for r in refused} == {"game_theory.glosten_milgrom",
                                                "game_theory.kyle_lambda",
                                                "physics.multifractality"}
    assert all(r["reason"] for r in refused)
    out = tp.run("game_theory.kyle_lambda", state(plain), plain)
    assert out["status"] == "not_testable" and out["primary_p"] is None


def test_only_templates_whose_claim_is_one_equation_are_verifiable_by_m9():
    m9 = {t["id"] for t in tp.catalogue() if t["verifiable_by_m9"]}
    assert m9 == {"physics.ou_volatility", "control.p_feedback"}
    pi = tp.get("control.pi_feedback")
    assert pi.linear and pi.nested and not pi.verifiable_by_m9


# ------------------------------------------------------ planted and null
@pytest.mark.parametrize("name", POWER)
def test_each_template_detects_what_is_planted_and_its_placebo_does_not(name):
    tid = c.M14_SCENARIOS[name]["power"]
    for seed in (11, 1011):
        b = c.generate_m14(name, max(6000, c.M14_SCENARIOS[name].get("min_rows", 0)), seed)
        st = state(b)
        res = tp.run(tid, st, b, null_runs=49, seed=seed)
        assert res["status"] == "statistically_interesting", (name, seed, res["reasons"])
        assert res["primary_p"] is not None and res["primary_p"] <= 0.05
        assert tp.run(tid, st, b, null_runs=49, seed=seed, placebo=True)["status"] != (
            "statistically_interesting")
    if tid == "physics.anomalous_diffusion":
        assert res["parameters"]["H_train"] > 0.5
    if tid == "control.p_feedback":
        assert res["parameters"]["coef_dev20"] < 0  # Kp > 0


@pytest.mark.parametrize("seed", [11, 1011])
def test_a_random_walk_and_gaussian_tails_pass_no_template(seed):
    b = c.generate_m14("tpl_random_walk", 6000, seed)
    st = state(b)
    run_ids, _ = tp.offered(b)
    # 7 + M21's three physics templates that fit 6,000 bars + M23's drift regimes
    assert len(run_ids) == 11
    for tid in run_ids:
        assert tp.run(tid, st, b, null_runs=49, seed=seed)["status"] != (
            "statistically_interesting"), tid
    g = c.generate_m14("tpl_gaussian_iid", 6000, seed)
    assert tp.run("physics.power_law_tail", state(g), g, null_runs=49, seed=seed)["status"] != (
        "statistically_interesting")


def test_the_calibration_scenarios_report_power_and_quiet_checks():
    rw = c.run_m14_scenario("tpl_random_walk", seeds=2, n=4000, permutations=49)
    assert rw["passed"] and all(k.endswith("_false_positive") for k in rw["checks"])
    assert not any(":" in k for k in rw["checks"])
    fb = c.run_m14_scenario("tpl_feedback", seeds=2, n=6000, permutations=49)
    assert fb["passed"] and list(fb["checks"]) == ["control.p_feedback_power"]
    assert "tpl_feedback" in c.ALL_SCENARIOS


# ------------------------------------------------------ linear structure
def test_a_linear_template_spec_round_trips_and_replicates():
    a = c.generate_m14("tpl_feedback", 6000, 3)
    b = c.generate_m14("tpl_feedback", 6000, 4)
    sa, sb = state(a), state(b)
    res = tp.run("control.p_feedback", sa, a, null_runs=49, seed=3)
    spec = res["structure_spec"]
    assert spec["kind"] == "template" and spec["terms"] == ["dev20"]
    assert spec["inputs"] == ["close"] and spec["lookback"] == 20
    x1 = mathlab._design(spec, sa["variables"], sa["targets"]["next_ret"].dimension)
    x2 = tp.design(spec, sa["variables"])
    assert x1 is not None and np.array_equal(x1, x2, equal_nan=True)
    # the dev20 column at t reads closes up to t only
    head = tp.column("dev20", state(a.slice(0, 3000))["variables"])
    assert np.allclose(head[~np.isnan(head)], x1[:3000, 0][~np.isnan(head)])
    rep = tp.replicate(res, sb, b, null_runs=49, seed=4)
    assert rep["status"] == "reproduced", rep
    bad = dict(spec, terms=["dev20", "idev20"])
    assert tp.design(bad, sa["variables"]) is None


# ------------------------------------------------------------------ cycle
def test_a_template_cycle_joins_the_bh_family_with_placebos_and_refusals():
    a = c.generate_m14("tpl_feedback", 6000, 3)
    b = c.generate_m14("tpl_feedback", 6000, 4)
    store = KnowledgeStore("sqlite://")
    out = run_cycle(store, [Dataset("syn_a", "v1", a), Dataset("syn_b", "v1", b)], _cfg())
    # 7 M14 templates and 3 of M21's physics templates run on 6,000 bars;
    # multifractality needs 10,000 and is refused with the two flow templates.
    assert out["questions_run"] == 10
    # one real candidate and one placebo per template, in one BH family
    assert out["candidates"] == 20
    assert out["negative_controls"] == {"tested": 10, "passed_wrongly": []}
    tpl = out["templates"]
    assert tpl["version"] == tp.VERSION and len(tpl["offered"]) == 10
    assert {r["template"] for r in tpl["refused"]} == {"game_theory.glosten_milgrom",
                                                       "game_theory.kyle_lambda",
                                                       "physics.multifractality"}
    good = {r["subject"]: r for r in out["results"]
            if "statistically_interesting" in r["classifications"]}
    assert "template:control.p_feedback" in good
    assert good["template:control.p_feedback"]["reproduced_on"] == ["syn_b@v1"]
    assert not any(s.endswith(":placebo") for s in good)
    eq = store.records(kind="equation", limit=10)
    mt = store.records(kind="model_test", limit=10)
    assert {r["payload"]["template"]["template"] for r in eq} == {
        "physics.ou_volatility", "control.p_feedback"}
    assert "control.pi_feedback" in {r["payload"]["template"]["template"] for r in mt}
    for r in eq:
        assert r["payload"]["structure_spec"]["kind"] == "template"
        assert r["payload"]["equation"]["method"] == "template_test"
        f = from_record(r)
        assert f.kind == "equation" and f.spec["kind"] == "template"
    for r in mt:
        with pytest.raises(FindingError, match="model_test"):
            from_record(r)


def test_template_findings_purge_by_the_template_lookback():
    a = c.generate_m14("tpl_feedback", 6000, 3)
    store = KnowledgeStore("sqlite://")
    run_cycle(store, [Dataset("syn_a", "v1", a)], _cfg())
    rec = next(r for r in store.records(kind="equation", limit=10)
               if r["payload"]["template"]["template"] == "control.p_feedback")
    f = from_record(rec)
    assert temporal.inputs_of(f) == ["close"]
    width = temporal.purge_width(f, state(a))
    assert width["lookback"] >= 20


def test_default_kinds_do_not_run_templates():
    a = c.generate_m14("tpl_feedback", 3000, 3)
    store = KnowledgeStore("sqlite://")
    out = run_cycle(store, [Dataset("syn_a", "v1", a)], CycleConfig(max_questions=4, seed=1))
    assert out["templates"] is None
    assert not any(r["subject"].startswith("template:") for r in out["results"])
    assert store.records(kind="model_test", limit=5) == []


def test_a_chosen_template_list_is_respected():
    a = c.generate_m14("tpl_round_levels", 5000, 1)
    out = run_cycle(KnowledgeStore("sqlite://"), [Dataset("a", "v1", a)],
                    _cfg(templates=("game_theory.focal_points", "game_theory.glosten_milgrom")))
    assert out["templates"]["offered"] == ["game_theory.focal_points"]
    assert [r["template"] for r in out["templates"]["refused"]] == [
        "game_theory.glosten_milgrom"]
    assert out["questions_run"] == 1


def test_a_parallel_isolated_template_cycle_equals_the_serial_cycle():
    from ai.compute import isolation as iso
    from ai.compute import probes
    from ai.compute.pool import ComputePool
    from ai.compute.resources import ResourceRequest
    from research.infinity.engine import CycleCompute

    if not iso.available()[0]:
        pytest.skip("POSIX isolation unavailable")
    for job_id, name in probes.REGISTERED.items():
        iso.register_job(job_id, "ai.compute.probes", name)
    sets = [Dataset("a", "v1", c.generate_m14("tpl_round_levels", 5000, 1)),
            Dataset("b", "v1", c.generate_m14("tpl_round_levels", 5000, 2))]

    def key(o: dict[str, Any]) -> Any:
        return ([(r["subject"], r["classifications"], r["posterior_upper_bound"],
                  r["reproduced_on"]) for r in o["results"]], o["by_classification"])

    serial = run_cycle(KnowledgeStore("sqlite://"), sets, _cfg(seed=2))
    par = run_cycle(KnowledgeStore("sqlite://"), sets, _cfg(seed=2),
                    compute=CycleCompute(ComputePool(4, 8192), 3,
                                         ResourceRequest(cpu_seconds=60, memory_mb=1024,
                                                         wall_seconds=60)))
    assert key(par) == key(serial)
    assert par["compute"]["mode"] == "isolated_processes" and par["compute"]["failed"] == []


# -------------------------------------------------------------------- M9
def test_m9_verifies_a_linear_template_equation_with_its_holdout():
    a = c.generate_m14("tpl_feedback", 8000, 3)
    b = c.generate_m14("tpl_feedback", 8000, 4)
    store = KnowledgeStore("sqlite://")
    reg = HoldoutRegistry(store)
    ha = reg.register(dataset_id="syn_a", version="v1", bars=a, holdout_start=int(a.t[6500]))
    reg.register(dataset_id="syn_b", version="v1", bars=b, holdout_start=int(b.t[6500]))
    run_cycle(store, [Dataset("syn_a", "v1", a.slice(0, 6500)),
                      Dataset("syn_b", "v1", b.slice(0, 6500))], _cfg())
    data: dict[str, Bars] = {"syn_a@v1": a, "syn_b@v1": b}
    v = Verifier(store, lambda d, ver: data[f"{d}@{ver}"])
    rec = next(r for r in store.records(kind="equation", limit=10)
               if r["payload"]["template"]["template"] == "control.p_feedback")
    rep = v.run(rec["record_id"], FAST)
    p = rep["payload"]
    assert p["verdict"] == "robust_under_stress", p["reasons"]
    assert p["evidence"]["holdout"]["status"] == "evaluated"
    assert reg.get(ha["record_id"])["distinct_configurations"] == 1
    assert v.reproduce(rep["record_id"])["verdict"] == "reproduced"


# -------------------------------------------------------------------- API
def _app(tmp_path: Path, **kw: Any) -> Any:
    from app.config.settings import Settings
    from app.main import create_app

    return create_app(Settings(research_data_path=str(tmp_path / "research"),
                               workflow_url=f"sqlite:///{tmp_path / 'wf.db'}",
                               infinity_cycle_seconds=30, **kw))


def test_templates_route_is_authenticated_read_only_and_honest(tmp_path):
    from test_phase14_api import Env

    from app.security.route_policy import POLICY

    pol = POLICY[("GET", "/infinity/templates")]
    assert (pol.auth, pol.permission, pol.mutation) == ("authenticated", "research:read", "read")
    env = Env(tmp_path, workflow_url=f"sqlite:///{tmp_path / 'wf.db'}")
    assert env.call("GET", f"{V}/templates").status_code == 401
    r = env.call("GET", f"{V}/templates", env.h("observer"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["version"] == tp.VERSION and len(body["templates"]) == 14
    kyle = next(t for t in body["templates"] if t["id"] == "game_theory.kyle_lambda")
    assert kyle["testable_on_stored_ohlcv"] is False and kyle["not_testable_reason"]
    # No "online" indicator (as a word: "nonlinear" is a physics template's model).
    assert not re.search(r"\bonline\b", str(body).lower())
    assert env.call("POST", f"{V}/templates", env.h("administrator")).status_code in (403, 404, 405)


def test_cycle_api_validates_templates_and_passes_them_to_the_worker(tmp_path):
    from fastapi.testclient import TestClient

    from ai.workflows.worker import Worker

    app = _app(tmp_path)
    rt = app.state.infinity
    rt.datasets.save("syn_0", c.generate_m14("tpl_round_levels", 3000, 1))
    label = [f"{d['dataset_id']}@{d['version']}" for d in rt.datasets.list()][0]
    client = TestClient(app, client=LOCAL)
    url = f"{V}/cycles"
    r = client.post(url, json={"datasets": [label], "kinds": ["template"],
                               "templates": ["physics.perpetual_motion"]})
    assert r.status_code == 422
    r = client.post(url, json={"datasets": [label], "kinds": ["template"],
                               "templates": ["control.p_feedback", "control.p_feedback"]})
    assert r.status_code == 422
    r = client.post(url, json={"datasets": [label], "templates": ["control.p_feedback"]})
    assert r.status_code == 400 and "template question kind" in r.json()["error"]["message"]
    res = client.post(url, json={"datasets": [label], "kinds": ["template"], "max_questions": 3,
                                 "templates": ["game_theory.focal_points",
                                               "game_theory.kyle_lambda"]})
    assert res.status_code == 202, res.text
    run_id = res.json()["workflow_run_id"]
    engine = app.state.workflows.engine
    assert engine.execution(run_id)["inputs"]["templates"] == [
        "game_theory.focal_points", "game_theory.kyle_lambda"]
    w = Worker(engine, None, worker_id="m14-test", reconcile_every_s=0.2)
    for _ in range(900):
        w.tick(block_ms=0)
        w.drain(10)
        if engine.execution(run_id)["status"] in ("completed", "failed", "timed_out"):
            break
        time.sleep(0.05)
    ex = engine.execution(run_id)
    assert ex["status"] == "completed", ex
    summary = ex["outputs"]["cycle"]
    assert summary["templates"]["offered"] == ["game_theory.focal_points"]
    assert summary["templates"]["refused"][0]["template"] == "game_theory.kyle_lambda"
    assert summary["questions_run"] == 1
