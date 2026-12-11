"""Infinity M22: symbolic regression GP-2 and the template verifier.

GP-2 keeps the complexity/loss Pareto front, selects by PySR's score, refines
constants on the training split only, and adds exp, square and abs with their
dimension rules. The template verifier tests an M14/M21 ``model_test`` record
on its own forward holdout: everything is fixed from the research result, the
holdout is read once per configuration through ``HoldoutRegistry``, and it is
never read when an earlier stage failed. These tests plant structure that
holds, structure that flips in the holdout, and the refusals.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from research.amqi_x.knowledge import KnowledgeStore
from research.discovery.bars import Bars
from research.infinity import controls as c
from research.infinity import mathlab as ml
from research.infinity import strategy_dna as sd
from research.infinity import template_verify as tv
from research.infinity.engine import CycleConfig, Dataset, run_cycle
from research.infinity.holdout import HoldoutRegistry
from research.infinity.verification import VerifyConfig

sys.path.insert(0, str(Path(__file__).parent))

V = "/api/v1/infinity"
LOCAL = ("127.0.0.1", 50000)
D0 = ml.DIMENSIONLESS
P = ml.dim(price=1)
SCALING = "physics.anomalous_diffusion"
TAIL = "physics.power_law_tail"


# ------------------------------------------------------------------ GP-2
def test_new_operators_follow_the_dimension_rules():
    dims = {"p": P, "z": D0}
    assert ml.tree_dim(("exp", ("var", "p")), dims) is None  # exp needs a pure number
    assert ml.tree_dim(("exp", ("var", "z")), dims) == D0
    assert ml.tree_dim(("square", ("var", "p")), dims) == ml.dim(price=2)
    assert ml.tree_dim(("abs", ("var", "p")), dims) == P
    env = {"z": np.array([-1.0, 0.0, 1000.0]), "p": np.array([-2.0, 3.0, 4.0])}
    e = ml.evaluate(("exp", ("var", "z")), env)
    assert np.isfinite(e).all() and e[2] == pytest.approx(np.exp(ml.EXP_CLIP))
    assert ml.evaluate(("square", ("var", "p")), env).tolist() == [4.0, 9.0, 16.0]
    assert ml.evaluate(("abs", ("var", "p")), env).tolist() == [2.0, 3.0, 4.0]
    assert ml.GP_VERSION == "infinity-gp-2" and {"exp", "square", "abs"} <= set(ml.UNARY)


def test_the_pareto_front_keeps_only_members_that_beat_every_simpler_one():
    t = ("var", "x")
    hall = {1: (1.0, t), 2: (1.2, t), 3: (0.5, t), 5: (0.5, t), 7: (0.1, t),
            9: (float("inf"), t)}
    assert [cx for cx, _, _ in ml.pareto_front(hall)] == [1, 3, 7]
    # A gain of floating-point size is no gain: the simpler member stays alone.
    hall = {1: (1.52273, t), 3: (1.52273 * (1 - 1e-12), t), 4: (1.0, t)}
    assert [cx for cx, _, _ in ml.pareto_front(hall)] == [1, 4]


def test_score_selection_takes_the_largest_drop_within_the_tolerance():
    rows = [{"complexity": 1, "validation_mse": 1.0}, {"complexity": 3, "validation_mse": 0.2},
            {"complexity": 9, "validation_mse": 0.19}]
    i = ml.select_by_score(rows, scale=1.0)
    assert i == 1  # 1 -> 3 cuts the loss five-fold; 3 -> 9 barely moves it
    assert rows[0]["score"] == 0.0 and rows[1]["score"] > rows[2]["score"] > 0
    # Outside 1.5 x the lowest validation loss, a high score does not win.
    rows = [{"complexity": 1, "validation_mse": 1.0}, {"complexity": 2, "validation_mse": 0.5},
            {"complexity": 30, "validation_mse": 0.01}]
    assert ml.select_by_score(rows, scale=1.0) == 2
    assert ml.select_by_score([{"complexity": 1, "validation_mse": float("inf")}], 1.0) is None


def test_constant_refinement_finds_the_exponent_on_training_rows_only():
    rng = np.random.default_rng(4)
    z = rng.normal(size=3000)
    y = 0.8 * np.exp(-1.5 * z) + 0.05 * rng.normal(size=3000)
    tr, va = slice(0, 1800), slice(1800, 2400)
    tree = ("exp", ("mul", ("const", -1.0), ("var", "z")))
    out = ml.refine_constants(tree, {"z": z[tr]}, y[tr], {"z": z[va]}, y[va])
    assert out is not None and out["accepted"]
    assert out["constants_after"][0] == pytest.approx(-1.5, abs=0.02)
    assert out["validation_mse_after"] <= out["validation_mse_before"]
    assert ml.refine_constants(("var", "z"), {"z": z[tr]}, y[tr], {"z": z[va]}, y[va]) is None


def test_a_constant_the_linear_scaling_absorbs_is_not_refined():
    # CP-035 real run: in a + b*(c - x) the constant c is not identifiable (the
    # intercept absorbs it). Levenberg-Marquardt may move it anywhere for a gain
    # of floating-point size; that must not be accepted.
    # Seed 6: without the minimum gain the drift is accepted (c -> -3.2e6).
    rng = np.random.default_rng(6)
    x = rng.normal(size=3000)
    y = -0.03 * x + rng.normal(size=3000)
    tr, va = slice(0, 1800), slice(1800, 2400)
    tree = ("sub", ("const", -0.502), ("var", "x"))
    out = ml.refine_constants(tree, {"x": x[tr]}, y[tr], {"x": x[va]}, y[va])
    assert out is not None and out["accepted"] is False
    assert out["min_relative_gain"] == ml.MIN_RELATIVE_GAIN
    assert out["tree"] == tree and out["validation_mse"] == out["validation_mse_before"]


def test_gp2_records_the_front_and_finds_a_square_law():
    rng = np.random.default_rng(2)
    n = 2000
    x = np.abs(rng.normal(size=n)) + 0.5
    v = np.abs(rng.normal(size=n)) + 0.5
    y = 2.0 * x * x + 0.3 * rng.normal(size=n)
    vs = [ml.Variable("x", x, P, "x"), ml.Variable("v", v, P, "v")]
    out = ml.discover(vs, ml.Variable("y", y, ml.dim(price=2), "y"), method="gp", seed=2,
                      null_runs=19, gp=ml.GPConfig(generations=12, max_seconds=6))
    eq = out["equation"]
    assert out["status"] == "statistically_interesting", out.get("reasons")
    assert eq["errors"]["test_r2"] > 0.9
    front = eq["pareto_front"]
    assert front and sum(r["selected"] for r in front) == 1
    cx = [r["complexity"] for r in front]
    assert cx == sorted(cx) and len(set(cx)) == len(cx)
    assert all(np.isfinite(r["train_loss"]) for r in front)
    assert out["search"]["gp_version"] == "infinity-gp-2"
    assert out["search"]["pareto_front_size"] == len(front)
    assert "x" in eq["formula"]


# ---------------------------------------------------------- template verifier
def _cfg(*templates: str) -> CycleConfig:
    return CycleConfig(max_questions=6, kinds=("template",), seed=1, template_null_runs=49,
                       replication_null_runs=49, templates=templates)


def _fgn_bars(seed: int, h_research: float, h_holdout: float, n: int = 8000,
              cut: int = 6000) -> Bars:
    rng = np.random.default_rng(seed)
    r = np.concatenate((0.01 * c._fgn(cut, h_research, rng),  # noqa: SLF001
                        0.01 * c._fgn(n - cut, h_holdout, rng)))  # noqa: SLF001
    return c.bars_from(r, None, seed, "tpl_fgn_persistent")


def _setup(bars: Bars, *templates: str, holdout: bool = True, cut: int = 6000,
           others: dict[str, Bars] | None = None) -> tuple[KnowledgeStore, dict[str, Any]]:
    store = KnowledgeStore("sqlite://")
    data = {"syn_a@v1": bars, **(others or {})}
    if holdout:
        HoldoutRegistry(store).register(dataset_id="syn_a", version="v1", bars=bars,
                                        holdout_start=int(bars.t[cut]), budget=5)
    run_cycle(store, [Dataset("syn_a", "v1", bars.slice(0, cut))], _cfg(*templates))
    return store, data


def _record(store: KnowledgeStore, template: str) -> dict[str, Any]:
    return next(r for r in store.records(kind="model_test", limit=50)
                if r["payload"]["template"]["template"] == template)


def _verifier(store: KnowledgeStore, data: dict[str, Bars]) -> tv.TemplateVerifier:
    return tv.TemplateVerifier(store, lambda d, ver: data[f"{d}@{ver}"])


def test_a_persistent_series_is_supported_on_its_forward_holdout():
    bars = _fgn_bars(3, 0.7, 0.7)
    store, data = _setup(bars, SCALING)
    rec = _record(store, SCALING)
    assert rec["payload"]["template"]["status"] == "statistically_interesting"
    v = _verifier(store, data)
    run_id = "vr_m22_supported"
    first = v.step(run_id, rec["record_id"], VerifyConfig(), budget_seconds=0.0)
    assert first["done"] is False and first["stages_done"] == ["integrity"]  # one per call
    assert v.owns(run_id) and v.progress(run_id)["method"] == "template"
    rep = v.run(rec["record_id"], VerifyConfig(), run_id=run_id)
    p = rep["payload"]
    assert p["verdict"] == "out_of_sample_supported", p["reasons"]
    # The store caps every synthetic series at "experimental"; real data gets the mapped grade.
    assert tv.GRADE["out_of_sample_supported"] == "out_of_sample_validated"
    assert rep["evidence_grade"] == "experimental" and bars.series == "synthetic"
    assert p["method"] == "template" and "robust_under_stress" in p["never_assigned"]
    assert all(s["passed"] for s in p["stages"].values())
    hold = p["evidence"]["holdout"]
    assert hold["status"] == "evaluated" and hold["result"]["rows"] == 2000
    assert hold["result"]["same_side_as_research"] is True
    assert hold["result"]["first_bar"] == int(bars.t[6000])
    assert set(v.stage_records(run_id)) == set(tv.STAGES)
    reg = HoldoutRegistry(store)
    hid = reg.list(instrument=bars.instrument)[0]["record_id"]
    assert reg.get(hid)["distinct_configurations"] == 1
    # A finished run returns its report; a reproduction serves the holdout from
    # its access record, so the budget is not spent again.
    assert v.step(run_id, rec["record_id"], VerifyConfig())["report"]["record_id"] == \
        rep["record_id"]
    again = v.reproduce(rep["record_id"])
    assert again["verdict"] == "reproduced", again
    assert reg.get(hid)["distinct_configurations"] == 1
    runs = store.records(kind="method_run", limit=50)
    assert any(r["payload"].get("method") == "template_test" and r["payload"].get("verdict")
               == "out_of_sample_supported" for r in runs)
    # The M15 gate stays closed: no template verdict is robust_under_stress.
    g = sd.gate(store, rec["record_id"])
    assert g["eligible"] is False and any("not verifiable by M9" in x for x in g["reasons"])


def test_a_claim_that_flips_in_the_holdout_is_rejected():
    bars = _fgn_bars(3, 0.7, 0.25)
    store, data = _setup(bars, SCALING)
    rep = _verifier(store, data).run(_record(store, SCALING)["record_id"], VerifyConfig())
    p = rep["payload"]
    assert p["verdict"] == "rejected", p["reasons"]
    assert p["stages"]["holdout"]["passed"] is False
    assert p["evidence"]["holdout"]["result"]["same_side_as_research"] is False
    assert rep["evidence_grade"] == "rejected" and p["epistemic"] == "rejected_claim"


def test_without_a_holdout_the_verdict_is_inconclusive():
    bars = _fgn_bars(3, 0.7, 0.7)
    store, data = _setup(bars, SCALING, holdout=False)
    rep = _verifier(store, data).run(_record(store, SCALING)["record_id"], VerifyConfig())
    p = rep["payload"]
    assert p["verdict"] == "inconclusive"
    assert "no registered, untouched holdout" in p["reasons"][0]


def test_a_failed_stage_keeps_the_holdout_unread():
    bars = _fgn_bars(3, 0.7, 0.7)
    other = _fgn_bars(9, 0.7, 0.7)  # the same instrument, different rows
    store, data = _setup(bars, SCALING, others={"syn_b@v1": other})
    v = _verifier(store, data)
    rep = v.run(_record(store, SCALING)["record_id"], VerifyConfig(dataset="syn_b@v1"))
    p = rep["payload"]
    assert p["verdict"] == "rejected" and "integrity" in p["reasons"][0]
    st = v.stage_records(p["run_id"])
    assert st["integrity"]["payload"]["result"]["version_substitution"]["rows_identical"] is False
    assert st["holdout"]["payload"]["result"]["status"] == "not_run"
    reg = HoldoutRegistry(store)
    h = reg.list(instrument=bars.instrument)[0]
    assert reg.get(h["record_id"])["distinct_configurations"] == 0


def test_an_earlier_active_holdout_refuses_the_evaluation():
    bars = _fgn_bars(3, 0.7, 0.7)
    store = KnowledgeStore("sqlite://")
    reg = HoldoutRegistry(store)
    reg.register(dataset_id="syn_a", version="v1", bars=bars, holdout_start=int(bars.t[6000]))
    # Another version of the same instrument with an earlier holdout: the cycle
    # stops before it, and evaluating the later one would read its rows.
    reg.register(dataset_id="syn_c", version="v1", bars=bars, holdout_start=int(bars.t[5000]))
    run_cycle(store, [Dataset("syn_a", "v1", bars)], _cfg(SCALING))
    rec = _record(store, SCALING)
    assert rec["data_end"] < int(bars.t[5000])
    rep = _verifier(store, {"syn_a@v1": bars}).run(rec["record_id"], VerifyConfig())
    p = rep["payload"]
    assert p["verdict"] == "inconclusive"
    assert p["evidence"]["holdout"]["status"] == "not_run_earlier_holdout_active"


def test_records_the_verifier_does_not_take_are_refused():
    bars = _fgn_bars(3, 0.7, 0.7)
    store, data = _setup(bars, SCALING, TAIL)
    v = _verifier(store, data)
    tail = _record(store, TAIL)  # fGn has Gaussian tails: the claim is not supported
    assert tail["payload"]["template"]["status"] != "statistically_interesting"
    with pytest.raises(tv.TemplateVerificationError, match="statistically interesting"):
        v.context(tail["record_id"], VerifyConfig())
    pi = c.generate_m14("tpl_pi_feedback", 6000, 3)
    s2 = KnowledgeStore("sqlite://")
    run_cycle(s2, [Dataset("syn_p", "v1", pi)], _cfg("control.pi_feedback"))
    nested = _record(s2, "control.pi_feedback")
    v2 = tv.TemplateVerifier(s2, lambda d, ver: pi)
    with pytest.raises(tv.TemplateVerificationError, match="linear template"):
        v2.context(nested["record_id"], VerifyConfig())
    eq = s2.records(kind="hypothesis", limit=1)[0]
    with pytest.raises(tv.TemplateVerificationError, match="only template model_test"):
        v2.context(eq["record_id"], VerifyConfig())
    with pytest.raises(tv.TemplateVerificationError, match="unknown record"):
        v.context("kr_nope", VerifyConfig())


def test_the_holdout_test_fixes_everything_from_the_research_result():
    bars = _fgn_bars(3, 0.7, 0.7)
    hold = bars.slice(6000, 8000)
    t = tv.tp.get(TAIL)
    research = {"statistic": {"threshold": 1e9}, "parameters": {"tail_alpha": 3.0,
                                                                 "gaussian_sigma": 0.01}}
    out = tv.holdout_test(t, research, hold, bars.slice(0, 6000), alpha=0.05, null_runs=9,
                          seed=0)
    # A research threshold no holdout return exceeds: nothing to test, not a pass.
    assert out["passed"] is None and "30 needed" in out["reason"]
    short = tv.holdout_test(tv.tp.get(SCALING), {"parameters": {"H_train": 0.7}},
                            hold.slice(0, 100), bars, alpha=0.05, null_runs=9, seed=0)
    assert short["passed"] is None


# -------------------------------------------------------------------- API
def _app(tmp_path: Path) -> Any:
    from app.config.settings import Settings
    from app.main import create_app

    return create_app(Settings(research_data_path=str(tmp_path / "research"),
                               workflow_url=f"sqlite:///{tmp_path / 'wf.db'}",
                               infinity_cycle_seconds=30))


def test_the_verification_api_runs_a_template_record_in_the_worker(tmp_path):
    from fastapi.testclient import TestClient

    from ai.workflows.worker import Worker

    app = _app(tmp_path)
    rt = app.state.infinity
    bars = _fgn_bars(3, 0.7, 0.7)
    rt.datasets.save("syn_a", bars)
    d = next(x for x in rt.datasets.list() if x["dataset_id"] == "syn_a")
    full = rt.load(d["dataset_id"], d["version"])
    HoldoutRegistry(rt.store).register(dataset_id=d["dataset_id"], version=d["version"],
                                       bars=full, holdout_start=int(full.t[6000]), budget=5)
    run_cycle(rt.store, [Dataset(d["dataset_id"], d["version"], full)], _cfg(SCALING, TAIL))
    rec = _record(rt.store, SCALING)
    client = TestClient(app, client=LOCAL)
    bad = client.post(f"{V}/verifications",
                      json={"record_id": _record(rt.store, TAIL)["record_id"]})
    assert bad.status_code == 400 and "statistically interesting" in bad.text
    res = client.post(f"{V}/verifications", json={"record_id": rec["record_id"]})
    assert res.status_code == 202, res.text
    run_id, ex_id = res.json()["run_id"], res.json()["workflow_run_id"]
    engine = app.state.workflows.engine
    w = Worker(engine, None, worker_id="m22-test", reconcile_every_s=0.2)
    for _ in range(3000):
        w.tick(block_ms=0)
        w.drain(10)
        if engine.execution(ex_id)["status"] in ("completed", "failed", "cancelled"):
            break
        time.sleep(0.02)
    assert engine.execution(ex_id)["status"] == "completed", engine.execution(ex_id)
    got = client.get(f"{V}/verifications/{run_id}").json()
    assert got["progress"]["method"] == "template" and got["progress"]["done"]
    assert [s["stage"] for s in got["progress"]["stages"]] == list(tv.STAGES)
    assert got["report"]["payload"]["verdict"] == "out_of_sample_supported"
    assert got["verified"] is True
    lst = client.get(f"{V}/verifications",
                     params={"verdict": "out_of_sample_supported"}).json()
    assert [x["run_id"] for x in lst["verifications"]] == [run_id]
    assert lst["verifications"][0]["method"] == "template"
    assert lst["template_verdicts"] == list(tv.VERDICTS)
    rr = client.post(f"{V}/verifications/{got['report']['record_id']}/reproduce").json()
    assert rr["verdict"] == "reproduced", rr
