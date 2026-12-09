"""THANOS Infinity: discovery methods with planted positives and null controls,
hypothesis contracts, novelty, knowledge graph, meta-research, and one
bounded discovery cycle."""

from __future__ import annotations

import time

import numpy as np
import pytest

from research.amqi_x.knowledge import KnowledgeStore
from research.discovery.bars import Bars
from research.infinity import hypothesis as hy
from research.infinity.engine import CycleConfig, Dataset, run_cycle, state
from research.infinity.graph import KnowledgeGraph, claim
from research.infinity.information import mutual_information, scan, transfer_entropy
from research.infinity.mathlab import (
    DIMENSIONLESS,
    GPConfig,
    Variable,
    dim,
    discover,
    library,
    replicate,
    tree_dim,
)
from research.infinity.meta import MetaError, MetaResearch
from research.infinity.novelty import NoveltyArchive, canonical, parse_sparse, skeleton

D = DIMENSIONLESS


def _store() -> KnowledgeStore:
    return KnowledgeStore("sqlite://")


def _rec(**kw):
    base = dict(
        source="test",
        dataset="ds@v1",
        instrument="BTCUSDT",
        timeframe="H1",
        series="historical",
        data_end=1,
        code_version="t1",
        evidence_grade="not_graded",
        confidence={"basis": "test"},
        limitations=["test record"],
    )
    base.update(kw)
    return base


# ------------------------------------------------------------ information
def test_transfer_entropy_finds_planted_lagged_link_and_rejects_noise():
    rng = np.random.default_rng(3)
    n = 3000
    x = rng.normal(size=n)
    y = np.zeros(n)
    for i in range(1, n):
        y[i] = 0.6 * x[i - 1] + 0.8 * rng.normal()
    w = rng.normal(size=n)
    res = scan({"x": x, "w": w}, {"y": y}, split=2000, lags=(1,), permutations=99)
    by = {(r["source"], r["measure"]): r for r in res["relations"]}
    assert by[("x", "te")]["status"] == "statistically_interesting"
    assert by[("w", "te")]["status"] == "rejected"
    assert by[("w", "mi")]["status"] == "rejected"
    assert res["family_size_for_bh"] == 4


def test_information_estimators_are_near_zero_for_independent_series():
    rng = np.random.default_rng(0)
    a = rng.integers(0, 6, 5000)
    b = rng.integers(0, 6, 5000)
    assert abs(mutual_information(a, b)) < 0.01
    assert abs(transfer_entropy(a, b, 1)) < 0.02


# ---------------------------------------------------------------- math lab
def _planted(n=1500, seed=1):
    rng = np.random.default_rng(seed)
    a, b, c = rng.normal(size=(3, n))
    vs = [Variable("a", a, D, "a"), Variable("b", b, D, "b"), Variable("c", c, D, "c")]
    y = 0.8 * a * b - 0.5 * c + 0.3 * rng.normal(size=n)
    return vs, Variable("y", y, D, "y"), rng


def test_sparse_discovery_recovers_planted_equation_and_rejects_noise():
    vs, y, rng = _planted()
    r = discover(vs, y, method="sparse", null_runs=19)
    assert r["status"] == "statistically_interesting"
    assert r["equation"]["structure"] == "a*b + c"
    assert r["equation"]["errors"]["test_r2"] > 0.8
    z = Variable("z", rng.normal(size=1500), D, "noise")
    assert discover(vs, z, method="sparse", null_runs=19)["status"] == "rejected"


def test_gp_recovers_planted_structure_and_rejects_noise():
    vs, y, rng = _planted()
    cfg = GPConfig(generations=10, max_seconds=5)
    r = discover(vs, y, method="gp", null_runs=9, gp=cfg)
    assert r["equation"]["errors"]["test_r2"] > 0.7
    z = Variable("z", rng.normal(size=1500), D, "noise")
    assert discover(vs, z, method="gp", null_runs=9, gp=cfg)["status"] == "rejected"


def test_dimensionally_inconsistent_models_are_never_admitted():
    n = 200
    price = Variable("p", np.ones(n), dim(1), "price")
    vol = Variable("v", np.ones(n), dim(volume=1), "volume")
    dims = {"p": dim(1), "v": dim(volume=1)}
    assert tree_dim(("add", ("var", "p"), ("var", "v")), dims) is None
    assert tree_dim(("log", ("var", "p")), dims) is None
    assert tree_dim(("div", ("var", "p"), ("var", "p")), dims) == D
    # price and volume cannot form a dimensionless term ...
    assert library([price, vol], D) == []
    # ... but their ratio has dimension price/volume, and only it does
    assert {t.name for t in library([price, vol], dim(1, -1))} == {"p/v"}


def test_replication_confirms_a_real_structure_and_rejects_it_on_noise():
    vs, y, _ = _planted(seed=1)
    spec = discover(vs, y, method="sparse", null_runs=19)["structure_spec"]
    vs2, y2, rng2 = _planted(seed=2)
    rep = replicate(spec, vs2, y2, null_runs=49)
    assert rep["status"] == "reproduced" and rep["same_sign"]
    noise = Variable("y", rng2.normal(size=1500), D, "noise")
    assert replicate(spec, vs2, noise, null_runs=49)["status"] == "rejected"


# -------------------------------------------------------------- hypotheses
def _hyp(**over):
    kw = dict(
        question="q",
        null_hypothesis="h0",
        alternative_hypothesis="h1",
        specification={"f": "x"},
        assumptions=["a"],
        data_requirements={"rows": 10},
        features={"x": "x"},
        targets={"y": "y"},
        expected_effect="e",
        timeframe="H1",
        experiment_design={"split": "60/20/20"},
        statistical_methods=["null"],
        multiple_testing={"family": 1},
        rejection_conditions=["p > 0.05"],
        reproducibility={"seed": 0},
    )
    kw.update(over)
    return hy.Hypothesis(**kw)


def test_hypothesis_needs_all_eighteen_fields_and_coherent_classes():
    assert len(hy.REQUIRED) == 18
    _hyp().check()
    with pytest.raises(hy.HypothesisError):
        _hyp(assumptions=[]).check()
    h = _hyp()
    with pytest.raises(hy.HypothesisError):
        h.record_experiment(validation={}, novelty={"n": 1})  # level 2 needs validation
    h = _hyp(classifications=["newly_generated", "rejected", "reproduced"])
    with pytest.raises(hy.HypothesisError):
        h.check()
    with pytest.raises(hy.HypothesisError):
        _hyp(level=3).check()  # not defined: the directive stops at level 2


def test_bayes_bound_never_inflates_belief_from_a_weak_p_value():
    assert hy.bayes_factor_bound(0.05) == pytest.approx(2.456, rel=1e-3)
    assert hy.bayes_factor_bound(0.5) == 1.0
    assert hy.posterior_upper_bound(0.1, [0.05]) < 0.22
    assert hy.posterior_upper_bound(0.1, [0.6, 0.9]) == pytest.approx(0.1)


def test_selection_respects_budget_and_skips_explored_questions():
    def cand(i, cost, explored=0.0):
        return {
            "id": f"q{i}",
            "cost": cost,
            "priority": hy.priority({"scientific_value": 1, "similarity_to_past": explored}),
        }

    out = hy.select(
        [cand(1, 5), cand(2, 5), cand(3, 5, 1.0), cand(4, 50)], budget_cost=12, max_items=5
    )
    assert [c["id"] for c in out["chosen"]] == ["q1", "q2"]
    reasons = {s["id"]: s["reason"] for s in out["skipped"]}
    assert reasons["q4"] == "budget" and reasons["q3"] in ("already tested", "budget")
    assert out["spent"] <= 12


# ------------------------------------------------------------------ novelty
def test_novelty_separates_syntax_structure_and_behaviour():
    assert canonical(parse_sparse("a*b + c")) == canonical(parse_sparse("c + b*a"))
    assert skeleton(parse_sparse("a*b")) == skeleton(parse_sparse("c*d"))
    rng = np.random.default_rng(0)
    env = {k: rng.normal(size=500) for k in "abcd"}
    env["e"] = env["a"] * 2.0
    arc = NoveltyArchive()
    arc.add("old", ("var", "a"), env)
    same = arc.assess("new1", ("var", "a"), env)
    assert not same["syntactically_novel"] and same["duplicate_of"] == "old"
    behaves = arc.assess("new2", ("var", "e"), env)
    assert behaves["syntactically_novel"] and behaves["behavioural_duplicate_of"] == "old"
    assert behaves["classifications"] == []
    fresh = arc.assess("new3", ("mul", ("var", "b"), ("var", "c")), env)
    assert fresh["structurally_novel"] and fresh["behavioural_duplicate_of"] is None


# -------------------------------------------------------------------- graph
def test_contradictions_keep_both_claims_and_record_the_reason():
    store = _store()
    g = KnowledgeGraph(store)
    a = g.add(
        kind="finding",
        epistemic="observation",
        title="x predicts y",
        payload={},
        claim_key=claim("x->y", "BTC H1", "supported"),
        config={"a": 1},
        **_rec(),
    )
    b = g.add(
        kind="rejected_finding",
        epistemic="rejected_claim",
        title="x predicts y (retest)",
        payload={},
        claim_key=claim("x->y", "BTC H1", "rejected"),
        config={"b": 1},
        **_rec(),
    )
    assert a["contradictions"] == [] and len(b["contradictions"]) == 1
    c = store.get(b["contradictions"][0])
    assert "same scope" in c["payload"]["reason"]
    assert store.get(a["record_id"]) and store.get(b["record_id"])  # neither overwritten
    parents = {e["id"] for e in store.lineage(c["record_id"])["parents"]}
    assert parents == {a["record_id"], b["record_id"]}
    inc = g.add(
        kind="finding",
        epistemic="observation",
        title="x predicts y (third)",
        payload={},
        claim_key=claim("x->y", "ETH H1", "inconclusive"),
        config={"c": 1},
        **_rec(),
    )
    assert inc["contradictions"] == []  # inconclusive contradicts nothing


def test_graph_neighbourhood_search_and_as_of():
    store = _store()
    g = KnowledgeGraph(store)
    q = g.add(
        kind="research_question",
        epistemic="unknown",
        title="does volume predict range",
        payload={},
        config={"q": 1},
        **_rec(),
    )
    h = g.add(
        kind="hypothesis",
        epistemic="hypothesis",
        title="volume predicts range",
        payload={},
        config={"h": 1},
        parents=[(q["record_id"], "generated_from")],
        **_rec(),
    )
    cut = time.time()
    time.sleep(0.01)
    g.add(
        kind="equation",
        epistemic="observation",
        title="range equation",
        payload={},
        config={"e": 1},
        parents=[(h["record_id"], "tests")],
        **_rec(),
    )
    nb = g.neighbourhood(q["record_id"], depth=2)
    assert {n["kind"] for n in nb["nodes"]} == {"research_question", "hypothesis", "equation"}
    hits = g.search("volume range")
    assert hits and hits[0]["similarity"] > 0
    assert {r["kind"] for r in g.as_of(cut)["records"]} == {"research_question", "hypothesis"}
    with pytest.raises(ValueError):
        g.add(kind="finding", epistemic="certain", title="t", payload={}, config={}, **_rec())


# -------------------------------------------------------------------- meta
def test_meta_research_refuses_protected_parameters():
    m = MetaResearch(_store())
    with pytest.raises(MetaError):
        m.experiment(
            method="information_scan",
            candidate={"alpha": 0.2},
            evaluate=lambda p: {"power": 1, "false_positive_rate": 0},
        )
    with pytest.raises(MetaError):
        m.experiment(
            method="genetic_programming",
            candidate={"null_runs": 1},
            evaluate=lambda p: {"power": 1, "false_positive_rate": 0},
        )


def test_meta_experiment_adopts_only_a_measured_improvement_and_rolls_back():
    m = MetaResearch(_store())

    def calib(params):
        # bins=8 finds more planted signals without more false positives
        return {"power": 0.9 if params["bins"] == 8 else 0.6, "false_positive_rate": 0.05}

    r = m.experiment(method="information_scan", candidate={"bins": 8}, evaluate=calib)
    assert r["payload"]["decision"] == "adopted"
    assert m.active("information_scan")["parameters"]["bins"] == 8

    def worse(params):
        return {"power": 0.9, "false_positive_rate": 0.2 if params["bins"] == 10 else 0.05}

    r2 = m.experiment(method="information_scan", candidate={"bins": 10}, evaluate=worse)
    assert r2["payload"]["decision"] == "kept_baseline"
    assert m.active("information_scan")["parameters"]["bins"] == 8
    m.rollback("information_scan", "operator request")
    assert m.active("information_scan")["parameters"]["bins"] == 6


def test_allocation_is_a_recorded_recommendation_with_a_floor():
    store = _store()
    m = MetaResearch(store)
    for i in range(3):
        m.record_run(
            method="sparse_regression",
            question_key=f"q{i}",
            dataset="d",
            instrument="X",
            timeframe="H1",
            data_end=1,
            candidates=1,
            survivors=1,
            reproduced=1,
            seconds=1.0,
            parameters={},
            cycle_id="c",
        )
    rec = m.allocate(100.0)
    assert rec["status"] == "recommendation only"
    assert min(rec["recommended_seconds"].values()) >= 10.0 - 1e-6
    assert store.decisions()[0]["kind"] == "meta_allocation"
    with pytest.raises(MetaError):
        m.record_run(
            method="sparse_regression",
            question_key="x",
            dataset="d",
            instrument="X",
            timeframe="H1",
            data_end=1,
            candidates=1,
            survivors=2,
            reproduced=0,
            seconds=1.0,
            parameters={},
            cycle_id="c",
        )


# ------------------------------------------------------------------ engine
def _bars(name, seed, n=2500, source="synthetic-gen"):
    """GARCH-like series: next-bar range depends on current range (planted
    volatility clustering); returns carry no directional signal."""
    rng = np.random.default_rng(seed)
    sig = np.empty(n)
    sig[0] = 0.01
    r = np.empty(n)
    for i in range(n):
        if i:
            sig[i] = np.sqrt(1e-6 + 0.25 * r[i - 1] ** 2 + 0.7 * sig[i - 1] ** 2)
        r[i] = sig[i] * rng.normal()
    close = 100 * np.exp(np.cumsum(r))
    open_ = np.concatenate(([100.0], close[:-1]))
    span = sig * close * (1.0 + 0.3 * np.abs(rng.normal(size=n)))
    high = np.maximum(open_, close) + span / 2
    low = np.minimum(open_, close) - span / 2
    return Bars(
        instrument=name,
        timeframe="H1",
        t=np.arange(n) * 3600,
        open=open_,
        high=high,
        low=low,
        close=close,
        volume=rng.uniform(50, 150, n),
        source=source,
        series="synthetic",
    )


def test_state_variables_are_causal_and_carry_units():
    st = state(_bars("AAA", 1))
    dims = {v.name: v.dimension for v in st["variables"]}
    assert dims["close"] == dim(1) and dims["volume"] == dim(volume=1) and dims["er20"] == D
    # targets are forward: the last row has no label
    assert np.isnan(st["targets"]["next_ret"].values[-1])


def test_discovery_cycle_writes_lineage_controls_and_does_not_repeat():
    store = _store()
    sets = [
        Dataset("aaa", "v1", _bars("AAA", 1)),
        Dataset("bbb", "v1", _bars("BBB", 2)),
        Dataset("ccc", "v1", _bars("CCC", 3, source="other-gen")),
    ]
    cfg = CycleConfig(
        max_seconds=120,
        max_questions=3,
        permutations=49,
        sparse_null_runs=39,
        replication_null_runs=39,
        kinds=("information", "dynamics"),
        targets=("next_range",),
        info_targets=("next_up",),
    )
    out = run_cycle(store, sets, cfg)
    assert out["questions_run"] == 3
    assert (
        out["negative_controls"]["tested"] >= 1 and not out["negative_controls"]["passed_wrongly"]
    )
    hyps = store.records(kind="hypothesis", limit=500)
    assert hyps
    for h in hyps:
        body = h["payload"]["hypothesis"]
        assert all(k in body for k in hy.REQUIRED)
        assert body["evidence_level"]["level"] == 2
        assert set(body["classifications"]) <= set(hy.CLASSIFICATIONS)
        assert "breakthrough" not in str(body).lower()
    # the planted volatility clustering is found on the home series
    assert any("range" in r["subject"] for r in out["results"])
    # nothing on synthetic data is graded above "experimental"
    graded = {r["evidence_grade"] for r in store.records(kind="information_relation", limit=500)}
    assert graded <= {"experimental", "rejected", "inconclusive"}
    assert "economically_relevant" not in out["by_classification"]
    assert "robust_under_stress" not in out["by_classification"]
    # every candidate is reachable from its question
    q = store.records(kind="research_question", limit=10)[0]
    assert any(c["relation"] == "generated_from" for c in store.lineage(q["record_id"])["children"])
    assert store.records(kind="method_run", limit=50)
    # a second cycle does not re-ask explored questions
    again = run_cycle(store, sets, cfg)
    assert again["questions_run"] == 0
    assert all(s["reason"] in ("already tested", "budget") for s in again["skipped_by_selection"])


# --------------------------------------------------------------------- API
LOCAL = ("127.0.0.1", 50000)
REMOTE = ("203.0.113.5", 50000)


def test_api_not_configured_without_a_research_path():
    from fastapi.testclient import TestClient

    from app.config.settings import Settings
    from app.main import create_app

    c = TestClient(create_app(Settings()), client=LOCAL)
    st_ = c.get("/api/v1/infinity/status").json()
    assert st_["configured"] is False and "2" in {str(k) for k in st_["evidence_levels"]}
    assert "truncated" in st_["evidence_levels_note"]
    assert c.get("/api/v1/infinity/hypotheses").status_code == 503


def test_api_cycle_runs_in_the_worker_and_is_readable(tmp_path):
    from fastapi.testclient import TestClient

    from ai.workflows.worker import Worker
    from app.config.settings import Settings
    from app.main import create_app

    app = create_app(
        Settings(
            research_data_path=str(tmp_path / "research"),
            workflow_url=f"sqlite:///{tmp_path / 'wf.db'}",
            infinity_cycle_seconds=20,
        )
    )
    rt = app.state.infinity
    from research.discovery.bars import synthetic_walk

    for name, seed in (("AAA", 41), ("BBB", 42)):
        rt.datasets.save(f"syn_{name.lower()}", synthetic_walk(2500, seed=seed, instrument=name))
    keys = [f"{d['dataset_id']}@{d['version']}" for d in rt.datasets.list()]
    client = TestClient(app, client=LOCAL)
    remote = TestClient(app, client=REMOTE)
    body = {"datasets": sorted(keys), "max_questions": 2}
    assert remote.post("/api/v1/infinity/cycles", json=body).status_code == 403
    assert client.post("/api/v1/infinity/cycles", json={"datasets": ["nope@1"]}).status_code == 400
    res = client.post("/api/v1/infinity/cycles", json=body)
    assert res.status_code == 202, res.text
    run_id = res.json()["workflow_run_id"]
    engine = app.state.workflows.engine
    w = Worker(engine, None, worker_id="infinity-test", reconcile_every_s=0.2)
    for _ in range(600):
        w.tick(block_ms=0)
        w.drain(10)
        if engine.execution(run_id)["status"] in ("completed", "failed", "timed_out"):
            break
        time.sleep(0.05)
    assert engine.execution(run_id)["status"] == "completed"
    assert engine.list_events(event_type="infinity.cycle.finished")
    cyc = client.get("/api/v1/infinity/cycles").json()["cycles"]
    assert len(cyc) == 1 and cyc[0]["questions_run"] >= 1
    assert client.get("/api/v1/infinity/questions").json()["questions"]
    hyps = client.get("/api/v1/infinity/hypotheses").json()["hypotheses"]
    assert hyps and all(len([k for k in hy.REQUIRED if k in h]) == 18 for h in hyps)
    rid = hyps[0]["record_id"]
    one = client.get(f"/api/v1/infinity/records/{rid}").json()
    assert one["verified"] is True and one["neighbourhood"]["nodes"]
    assert client.get("/api/v1/infinity/search", params={"q": "range"}).status_code == 200
    assert client.get("/api/v1/infinity/contradictions").status_code == 200
    assert client.get("/api/v1/infinity/as-of", params={"t": time.time()}).json()["records"]
    perf = client.get("/api/v1/infinity/meta/performance").json()
    assert perf["runs_considered"] >= 1
    assert (
        remote.post("/api/v1/infinity/meta/allocation", json={"budget_seconds": 60}).status_code
        == 403
    )
    alloc = client.post("/api/v1/infinity/meta/allocation", json={"budget_seconds": 60}).json()
    assert alloc["status"] == "recommendation only"
    st_ = client.get("/api/v1/infinity/status").json()
    assert st_["configured"] and st_["graph"]["records"] > 0
