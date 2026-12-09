"""Phase 12 AMQI X: knowledge library, rigor, discovery engines, causal ladder,
cross-market/MTF, evolution, adversarial testing, time machine, synthetic
calibration, research director, modes, workflow task and API.

Every engine runs here with no model provider configured. Synthetic series
are labelled synthetic and only used to check the machinery.
"""

from __future__ import annotations

import ast
import dataclasses
import os
import time
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient

from ai.workflows.adapters import Capabilities, build_registry
from ai.workflows.worker import Worker
from app.config.settings import Settings
from app.main import create_app
from research.amqi_x import (
    adversarial,
    anomalies,
    causal_ladder,
    director,
    evolution,
    genome,
    grammar,
    hypothesis_lab,
    markets,
    modes,
    motifs,
    rigor,
    synthetic,
    time_machine,
)
from research.amqi_x import study as st
from research.amqi_x.knowledge import (
    KnowledgeError,
    KnowledgeStore,
    RecordRow,
    effective_trials,
)
from research.discovery.bars import synthetic_walk
from research.discovery.datasets import DatasetStore
from research.discovery.store import ResearchStore
from research.intelligence import validation

LOCAL = ("127.0.0.1", 50000)
REMOTE = ("203.0.113.5", 50000)
AMQI = Path(__file__).resolve().parents[2] / "research" / "amqi_x"


def _store(negative: bool = False) -> KnowledgeStore:
    return KnowledgeStore("sqlite://", negative=ResearchStore("sqlite://") if negative else None)


def _rec(store: KnowledgeStore, **kw: Any) -> dict[str, Any]:
    base = dict(
        kind="observation",
        source="test",
        dataset="d@1",
        instrument="SYN",
        timeframe="H1",
        series="historical",
        data_end=100,
        code_version="c1",
        config={"k": 1},
        evidence_grade="not_graded",
        confidence={},
        limitations=["test"],
        title="t",
        payload={"x": 1},
    )
    base.update(kw)
    return store.add(**base)


# ------------------------------------------------------- provider freedom
def test_core_imports_no_provider_sdk_or_gateway() -> None:
    banned = ("openai", "anthropic", "httpx", "requests", "app.", "ai.providers", "ai.routing")
    for path in AMQI.glob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            for n in names:
                assert not n.startswith(banned), f"{path.name} imports {n}"


def test_modes_policy_never_needs_a_provider() -> None:
    for mode in modes.MODES:
        pol = modes.policy(mode, None, None)
        assert pol["core_requires_provider"] is False
        assert "statistics" in pol["core_capabilities"]
    assert modes.policy("full_offline", "openai", "m")["narration_enabled"] is False
    assert modes.policy("local_ai", "openai", "m")["narration_enabled"] is False
    assert modes.policy("local_ai", "ollama", "m")["narration_enabled"] is True
    assert modes.policy("hybrid", "xai", None)["narration_enabled"] is False
    with pytest.raises(ValueError):
        modes.policy("cloud", None, None)
    assert modes.check_route("ollama", "openai")[0] is False
    assert modes.check_route("ollama", "ollama")[0] is True


def test_settings_local_ai_requires_local_provider() -> None:
    with pytest.raises(ValueError):
        Settings(amqi_mode="local_ai", amqi_provider="openai")
    assert Settings(amqi_mode="local_ai", amqi_provider="vllm").amqi_mode == "local_ai"
    assert Settings().amqi_mode == "full_offline"


def test_narration_verifier_flags_invented_numbers() -> None:
    rec = {"confidence": {"q": 0.0123, "n_train": 412}, "payload": {"edge": -0.256}}
    good = modes.verify_narration("q was 0.012 on 412 events, edge -0.26 ATR.", rec)
    assert good["verified"], good
    bad = modes.verify_narration("This edge is 0.91 and guaranteed profitable.", rec)
    assert not bad["verified"]
    assert "0.91" in bad["unsupported_numbers"]
    assert "guaranteed" in bad["forbidden_phrases"]
    msgs = modes.narration_messages({"title": "x", "payload": {}})
    assert "Do not add numbers" in msgs[0]["content"]


# --------------------------------------------------------------- knowledge
def test_knowledge_records_idempotent_immutable_and_capped() -> None:
    store = _store()
    a = _rec(store)
    b = _rec(store)
    assert a["created"] and not b["created"] and a["record_id"] == b["record_id"]
    assert store.verify(a["record_id"])
    with pytest.raises(KnowledgeError):
        _rec(store, limitations=[], config={"k": 2})
    with pytest.raises(KnowledgeError):
        _rec(store, kind="profit", config={"k": 3})
    syn = _rec(store, series="synthetic", evidence_grade="walk_forward_validated", config={"k": 4})
    assert syn["evidence_grade"] == "experimental"
    child = _rec(store, config={"k": 5}, parents=[(a["record_id"], "derived_from")])
    lin = store.lineage(child["record_id"])
    assert lin["parents"][0]["id"] == a["record_id"]
    from sqlalchemy.orm import Session

    with Session(store.engine) as s:
        row = s.get(RecordRow, a["record_id"])
        row.title = "changed"
        with pytest.raises(KnowledgeError):
            s.commit()


def test_lifecycle_transitions_are_recorded_and_checked() -> None:
    store = _store()
    with pytest.raises(KnowledgeError):
        store.transition("h1", "experimental", "skip")
    store.transition("h1", "proposed", "made")
    with pytest.raises(KnowledgeError):
        store.transition("h1", "statistically_supported", "jump")
    store.transition("h1", "feasibility_checking", "check")
    store.transition("h1", "experimental", "ok")
    store.transition("h1", "rejected", "failed")
    assert store.state("h1") == "rejected"
    assert [t["to"] for t in store.transitions("h1")] == [
        "proposed",
        "feasibility_checking",
        "experimental",
        "rejected",
    ]


def test_trial_ledger_repeats_and_near_duplicates() -> None:
    store = _store()
    sig = list(range(0, 200, 2))
    store.add_trial(
        family="f", config_hash="a", dataset="d", statistic=1, p_value=0.1, n=5, signature=sig
    )
    rep = store.add_trial(
        family="f", config_hash="a", dataset="d", statistic=1, p_value=0.1, n=5, signature=sig
    )
    assert rep["repeat_of"]
    store.add_trial(
        family="f", config_hash="b", dataset="d", statistic=1, p_value=0.1, n=5, signature=sig[:-2]
    )
    store.add_trial(
        family="f",
        config_hash="c",
        dataset="d",
        statistic=1,
        p_value=0.1,
        n=5,
        signature=list(range(1, 200, 2)),
    )
    s = store.trial_summary(dataset="d")
    assert (s["total"], s["repeats"], s["distinct"], s["effective"]) == (4, 1, 3, 2)
    assert effective_trials([{1, 2}, {1, 2}, {3}]) == 2


def test_holdout_register_counts_configurations() -> None:
    store = _store()
    assert store.touch_holdout("d", 100, "a", "confirm") == 1
    assert store.touch_holdout("d", 100, "a", "confirm") == 1
    assert store.touch_holdout("d", 100, "b", "confirm") == 2
    assert store.holdout_uses("d") == 2


# ------------------------------------------------------------------- rigor
def test_rigor_bh_family_and_pbo() -> None:
    assert rigor.bh_with_m([0.01], 1)[0] == pytest.approx(0.01)
    assert rigor.bh_with_m([0.01], 50)[0] == pytest.approx(0.5)
    rng = np.random.default_rng(0)
    noise = rng.normal(0, 1, (400, 10))
    p = rigor.pbo(noise)
    assert 0.2 <= p["pbo"] <= 0.8
    signal = noise.copy()
    signal[:, 0] += 0.5
    assert rigor.pbo(signal)["pbo"] < 0.1
    f = rigor.feasibility(20, 2.5)
    assert f["feasible"] is False


# --------------------------------------------------------------- engines
@pytest.fixture(scope="module")
def walk_ctx() -> st.StudyContext:
    return st.context(synthetic_walk(3000, seed=21), store=_store(negative=True))


def test_study_thins_overlapping_events_and_seals_holdout(walk_ctx: st.StudyContext) -> None:
    idx = np.arange(400, 2000)
    out = st.evaluate(walk_ctx, [{"key": "dense", "idx": idx, "dirs": None}], family="t")[0]
    assert out["meta"]["raw_events"] == len(idx)
    assert out["events"] <= len(idx) // walk_ctx.horizon + 1
    assert walk_ctx.holdout_start == int(3000 * (1 - st.HOLDOUT_FRACTION))
    assert len(walk_ctx.research) == walk_ctx.holdout_start


def test_matrix_profile_matches_brute_force() -> None:
    x = np.cumsum(np.random.default_rng(3).normal(size=300))
    mp, _ = motifs.matrix_profile(x, 16)
    i = 50
    brute = motifs.distance_profile(x[i : i + 16], x)
    lo, hi = max(0, i - 4), i + 5
    brute[lo:hi] = np.inf
    assert mp[i] == pytest.approx(brute.min(), abs=1e-6)


def test_engines_run_offline_on_a_random_walk(walk_ctx: st.StudyContext) -> None:
    m = motifs.discover(walk_ctx)
    assert m and all(x["series"] == "synthetic" for x in m)
    assert all(x["shape"]["first_confirmation"] is None or x["shape"]["occurrences"] for x in m)
    g = grammar.discover(walk_ctx)
    assert all({"signed_move", "absolute_move"} <= set(x["outcomes"]) for x in g)
    ge = genome.build(walk_ctx)
    assert ge["regimes"]["available"] and len(ge["genome"]) == len(genome.FEATURES)
    assert "is_new_state" in genome.novelty(walk_ctx, ge) or genome.novelty(walk_ctx, ge)
    a = anomalies.discover(walk_ctx)
    assert a["available"] and set(a["counts"]) <= set(anomalies.CLASSES)
    hyps = hypothesis_lab.run(walk_ctx, walk_ctx.store)
    assert hyps and {"null_hypothesis", "rejection_criteria", "leakage_risks"} <= set(
        hyps[0]["spec"]
    )
    for h in hyps:
        assert not validation.at_least(h["grade"], "out_of_sample_validated"), h["key"]
    assert walk_ctx.store.lifecycle_summary()
    # Nothing on a random walk survives out of sample.
    for x in m + g:
        assert not validation.at_least(x["grade"], "out_of_sample_validated")


def test_causal_ladder_and_markets(walk_ctx: st.StudyContext) -> None:
    other = synthetic_walk(3000, seed=22, instrument="OTHER")
    c = causal_ladder.study(walk_ctx, [other])
    assert c["available"] and c["levels"][-1] == "independently_supported"
    assert all(r["level"] != "independently_supported" for r in c["relations"])
    m = markets.study([walk_ctx.bars, other], end_t=int(walk_ctx.research.t[-1]))
    p = m["pairs"][0]
    assert p["relationship"] == "no_relationship_detected"
    assert "volatility_transmission" in p and "volatility_regime_sync" in p
    f = markets.mtf(walk_ctx, ["H4", "M5"])
    assert f["refused"] and f["refused"][0]["timeframe"] == "M5"
    assert markets.higher_timeframes(walk_ctx.bars)[0] == "H4"


def test_evolution_is_multi_objective_and_never_promotes(walk_ctx: st.StudyContext) -> None:
    rs = walk_ctx.store.negative
    e = evolution.evolve(
        walk_ctx, population=8, generations=1, store=walk_ctx.store, research_store=rs
    )
    assert e["objectives"] == list(evolution.OBJECTIVES)
    assert "profit" not in " ".join(e["objectives"])
    assert all(c["status"] != "candidate" for c in e["candidates"])  # synthetic cap
    for c in e["candidates"]:
        if c["registered_as"]:
            assert c["registered_as"]["status"] == "draft"
    assert e["trials_for_deflation"] >= e["evaluated"]


def test_adversarial_records_every_test(walk_ctx: st.StudyContext) -> None:
    from research.intelligence.challenge import event_detector

    det = event_detector(["breakout_bull", "breakout_bear"])
    idx, d = det(walk_ctx.research)
    r = adversarial.challenge(
        walk_ctx, idx, d, grade="statistically_supported", raw_p=0.2, detector=det
    )
    names = {t["test"] for t in r["tests"]}
    assert {"data_timezone_grid", "data_duplicate_candles", "survivorship"} <= names
    for t in r["tests"]:
        assert set(t) >= {"id", "test", "method", "dataset", "expected", "actual", "status"}
        assert t["status"] in ("passed", "failed", "not_applicable")
    assert r["grade_after"] != "robust_under_adversarial_testing"


def test_adversarial_detects_duplicate_candles(walk_ctx: st.StudyContext) -> None:
    b = walk_ctx.research
    t = b.t.copy()
    t[100] = t[99]
    bad = dataclasses.replace(b, t=t)
    ctx = st.context(bad, holdout=0)
    rec = {r["test"]: r for r in adversarial.data_integrity(ctx)}
    assert rec["data_duplicate_candles"]["status"] == "failed"
    assert rec["data_duplicate_candles"]["critical"]


def test_time_machine_is_leak_free() -> None:
    b = synthetic_walk(1200, seed=5)
    state = time_machine.reconstruct(b, 800)
    assert state["known_at"] == int(b.t[800] + b.step)
    assert state["visible_bars"] == 801 and state["hidden_outcome"]
    assert time_machine.leak_check(b, 800)["leak_free"]
    cf = time_machine.counterfactual(b, 800, direction=1)
    assert set(cf["outcomes_atr"]) == {"no_position", "follow", "opposite"}


def test_synthetic_scenarios_are_labelled() -> None:
    for name in synthetic.SCENARIOS:
        for b in synthetic.scenario(name, 400, seed=1):
            assert b.series == "synthetic" and b.source.startswith("amqi_synthetic")
            assert b.meta["known_truth"]
    with pytest.raises(ValueError):
        synthetic.scenario("nope")


def test_null_calibration_finds_nothing_and_positive_control_is_found() -> None:
    c = synthetic.calibrate(runs=1, n=2500, seed=3)
    assert c["false_out_of_sample_validated"] == 0
    assert c["statistically_supported_share"] <= st.ALPHA
    assert c["passed"] is True
    assert c["positive_control"]["detected"] is True


# ---------------------------------------------------------------- director
def _datasets(tmp_path: Path) -> tuple[DatasetStore, list[dict[str, Any]]]:
    ds = DatasetStore(tmp_path / "ds")
    ds.save("syn_a", synthetic_walk(2500, seed=31, instrument="AAA"))
    ds.save("syn_b", synthetic_walk(2500, seed=32, instrument="BBB"))
    return ds, ds.list()


def test_director_scores_without_profit_and_dedupes(tmp_path: Path) -> None:
    ds, rows = _datasets(tmp_path)
    store = _store(negative=True)
    opps = director.opportunities(store, rows, selected=["AAA"])
    assert opps and all(
        not any(f in k for f in director.FORBIDDEN_FACTORS) for o in opps for k in o["scores"]
    )
    top_aaa = [o for o in opps if o["instrument"] == "AAA"][0]
    top_bbb = [o for o in opps if o["instrument"] == "BBB" and o["study"] == top_aaa["study"]][0]
    assert top_aaa["priority"] > top_bbb["priority"]
    p, created = director.create_program(
        store, rows, name="t", studies=["genome", "motifs"], max_studies=3
    )
    assert created and len(p["plan"]) == 3
    p2, created2 = director.create_program(
        store, rows, name="t", studies=["genome", "motifs"], max_studies=3
    )
    assert not created2 and p2["program_id"] == p["program_id"]
    reasons = {d["decision"] for d in store.decisions(program_id=p["program_id"])}
    assert "planned" in reasons and "deferred" in reasons


def test_director_program_runs_resumes_and_pauses(tmp_path: Path) -> None:
    ds, rows = _datasets(tmp_path)
    store = _store(negative=True)
    p, _ = director.create_program(store, rows, name="run", studies=["genome", "mtf"])
    pid = p["program_id"]
    p = director.step(store, pid, ds.load, max_seconds=0.0)
    assert p["status"] == "running" and p["cursor"] == 1
    store.update_program(pid, pause_requested=1)
    p = director.step(store, pid, ds.load, max_seconds=60)
    assert p["status"] == "paused" and p["cursor"] == 2
    p = store.update_program(pid, status="queued")
    while p["status"] in ("queued", "running"):
        p = director.step(store, pid, ds.load, max_seconds=60)
    assert p["status"] == "completed" and p["cursor"] == len(p["plan"])
    assert all(r["status"] == "done" for r in p["results"].values())
    assert store.records(kind="genome") and store.records(kind="regime")
    before = sum(v for g in store.counts().values() for v in g.values())
    # Re-running a study stores nothing twice.
    director._run_genome(
        st.context(ds.load(rows[0]["dataset_id"], rows[0]["version"]), store=store), store, {}
    )
    assert sum(v for g in store.counts().values() for v in g.values()) == before


# --------------------------------------------------------------------- API
def _app(tmp_path: Path, workflows: bool = True, **kw: Any) -> Any:
    extra = {"workflow_url": f"sqlite:///{tmp_path / 'wf.db'}"} if workflows else {}
    return create_app(Settings(research_data_path=str(tmp_path / "research"), **extra, **kw))


def _drain(app: Any, done: Any) -> None:
    w = Worker(app.state.workflows.engine, None, worker_id="amqi-test", reconcile_every_s=0.2)
    for _ in range(400):
        w.tick(block_ms=0)
        w.drain(10)
        if done():
            return
        time.sleep(0.05)
    raise AssertionError("work did not finish")


def test_api_not_configured_and_offline_narration_refused(tmp_path: Path) -> None:
    client = TestClient(create_app(Settings()), client=LOCAL)
    st_ = client.get("/api/v1/amqi/status").json()
    assert st_["status"] == "not_configured"
    assert st_["policy"]["core_requires_provider"] is False
    assert client.get("/api/v1/amqi/knowledge").status_code == 503
    app = _app(tmp_path)
    c = TestClient(app, client=LOCAL)
    res = c.post("/api/v1/amqi/narrate", json={"record_id": "kr_x"})
    assert res.status_code == 409 and res.json()["error"]["code"] == "amqi_narration_disabled"


def test_api_narration_refuses_a_different_provider(tmp_path: Path) -> None:
    app = _app(
        tmp_path,
        amqi_mode="selected_provider",
        amqi_provider="ollama",
        amqi_model="m1",
        openai_api_key="sk-test",
        openai_models="m1",
    )
    rt = app.state.amqi
    rec = _rec(rt.store)
    c = TestClient(app, client=LOCAL)
    res = c.post("/api/v1/amqi/narrate", json={"record_id": rec["record_id"]})
    assert res.status_code == 409 and res.json()["error"]["code"] == "amqi_provider_mismatch"


def test_api_program_flow_through_worker(tmp_path: Path) -> None:
    app = _app(tmp_path)
    client = TestClient(app, client=LOCAL)
    remote = TestClient(app, client=REMOTE)
    rt = app.state.amqi
    rt.datasets.save("syn_a", synthetic_walk(2500, seed=41, instrument="AAA"))
    rt.batch_seconds = 0.0  # one study per worker call: exercises Pending/poll
    body = {"name": "api", "studies": ["genome", "anomalies"]}
    assert remote.post("/api/v1/amqi/programs", json=body).status_code == 403
    res = client.post("/api/v1/amqi/programs", json=body)
    assert res.status_code == 202, res.text
    prog = res.json()["program"]
    assert prog["workflow_run_id"] and len(prog["plan"]) == 2
    engine = app.state.workflows.engine
    _drain(
        app,
        lambda: (
            engine.execution(prog["workflow_run_id"])["status"]
            in ("completed", "failed", "timed_out", "cancelled")
        ),
    )
    got = client.get(f"/api/v1/amqi/programs/{prog['program_id']}").json()
    assert got["status"] == "completed" and got["decisions"]
    assert engine.execution(prog["workflow_run_id"])["status"] == "completed"
    assert engine.list_events(event_type="amqi.program.finished")
    kn = client.get("/api/v1/amqi/knowledge", params={"kind": "genome"}).json()
    rid = kn["records"][0]["record_id"]
    one = client.get(f"/api/v1/amqi/knowledge/{rid}").json()
    assert one["verified"] is True and one["series"] == "synthetic"
    assert client.get("/api/v1/amqi/genomes/similar", params={"record_id": rid}).status_code == 200
    assert client.get("/api/v1/amqi/knowledge", params={"kind": "nope"}).status_code == 400
    assert client.get("/api/v1/amqi/trials").json()["total"] >= 0
    assert client.get("/api/v1/amqi/opportunities").json()["opportunities"]
    pol = client.get("/api/v1/amqi/policy").json()
    assert pol["priority_never_uses"] and pol["narration_enabled"] is False
    ver = rt.datasets.list()[0]["version"]
    tm = client.post(
        "/api/v1/amqi/time-machine",
        json={"dataset_id": "syn_a", "version": ver, "bar": 1500, "direction": 1},
    ).json()
    assert tm["leak_check"]["leak_free"] and tm["state"]["bar"] == 1500
    assert tm["counterfactual"]["outcomes_atr"]
    syn = client.post("/api/v1/amqi/synthetic", json={"scenario": "gaps", "bars": 500}).json()
    assert syn["series"][0]["series"] == "synthetic" and syn["saved"] == []
    denied = remote.post(
        "/api/v1/amqi/synthetic", json={"scenario": "gaps", "bars": 500, "save": True}
    )
    assert denied.status_code == 403
    # Controls: pausing a finished program is refused.
    assert client.post(f"/api/v1/amqi/programs/{prog['program_id']}/pause").status_code == 409


def test_api_program_needs_workflows(tmp_path: Path) -> None:
    app = _app(tmp_path, workflows=False)
    client = TestClient(app, client=LOCAL)
    res = client.post("/api/v1/amqi/programs", json={"name": "x"})
    assert res.status_code == 503 and res.json()["error"]["code"] == "workflows_not_configured"


def test_registry_task_and_event_type() -> None:
    from ai.workflows.events import EVENT_TYPES

    assert "amqi.program.finished" in EVENT_TYPES
    reg = build_registry(Capabilities())
    spec = reg.get("amqi.research.run")
    assert spec is not None and spec.external_access == ()
    assert spec.permissions == ("research_compute",)


@pytest.mark.skipif(
    not os.environ.get("THANOS_TEST_POSTGRES_URL", "").strip(),
    reason="THANOS_TEST_POSTGRES_URL is not set",
)
def test_postgres_migration_0007(monkeypatch: Any, tmp_path: Path) -> None:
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
    assert {"amqi_records", "amqi_trials", "amqi_programs", "amqi_holdout_access"} <= tables
    store = KnowledgeStore(url, create=False)
    rec = _rec(store)
    assert store.verify(rec["record_id"])
    p, _ = store.create_program("pg", {"a": 1}, [])
    store.update_program(p["program_id"], status="running", pause_requested=1)
    assert store.program(p["program_id"])["pause_requested"] is True
    store.add_trial(
        family="f", config_hash="a", dataset="d", statistic=None, p_value=None, n=0, signature=[]
    )
    assert store.trial_summary()["total"] == 1


# ------------------------------------------- regressions from the real-data run
def _flat_block(bars: Any, a: int, b: int) -> Any:
    """A closed market filled with flat zero-volume candles (Dukascopy weekends)."""
    o, h, low, c, v = (
        np.array(x, dtype=float) for x in (bars.open, bars.high, bars.low, bars.close, bars.volume)
    )
    level = c[a - 1]
    for arr in (o, h, low, c):
        arr[a:b] = level
    v[a:b] = 0.0
    return dataclasses.replace(bars, open=o, high=h, low=low, close=c, volume=v)


def test_flat_bars_do_not_explode_outcomes() -> None:
    bars = _flat_block(synthetic_walk(4000, seed=7), 2000, 2600)
    assert st.inactive(bars)[2000:2600].all() and not st.inactive(bars)[:2000].any()
    ctx = st.context(bars)
    # Wilder's ATR decays to ~0 over 600 flat bars; the ratio must not reach 1e88.
    assert np.nanmax(np.abs(ctx.fwd)) < 100
    assert np.isnan(ctx.fwd[2000:2600]).all()
    mag = st.magnitude_target(bars, 10, 1500)
    assert np.isnan(mag[2000:2600]).all() and np.isfinite(mag[:1500]).mean() > 0.9


def test_backtester_skips_a_zero_stop_distance() -> None:
    from research.discovery.backtest import Simulator

    bars = synthetic_walk(500, seed=3)
    spec = {
        "long_when": [{"feature": "rsi14", "op": "<", "value": 30}],
        "exit": {"stop_atr": 1.5, "target_atr": 2.0, "max_bars": 10},
    }
    sim = Simulator(bars, spec)
    sim.atr = np.full(len(bars), 1e-300)
    with np.errstate(divide="raise", invalid="raise"):
        sim._open(100, 1, 99)
    assert sim.position is None


def test_motifs_profile_long_series_without_failing() -> None:
    bars = synthetic_walk(int(motifs.MAX_WINDOWS * 2.3), seed=12, timeframe="M1")
    out = motifs.discover(st.context(bars), scales=(12,), top=1)
    assert out and out[0]["shape"]["profile_from"] > int(bars.t[0])


def test_grammar_and_motif_findings_are_challenged(
    walk_ctx: st.StudyContext, monkeypatch: Any
) -> None:
    store = _store()
    g = grammar.discover(walk_ctx)[0]
    sm = g["outcomes"]["signed_move"]
    planted = {**sm, "grade": "out_of_sample_validated", "direction": 1}
    g = {**g, "outcomes": {**g["outcomes"], "signed_move": planted}}
    monkeypatch.setattr(grammar, "discover", lambda ctx: [g])
    recs = director._run_grammar(walk_ctx, store, {})
    kinds = [r["kind"] for r in recs]
    assert kinds == ["grammar_sequence", "challenge"]
    ch = recs[1]["payload"]
    assert ch["grade_before"] == "out_of_sample_validated" and ch["tests"]
    # A random walk cannot keep a planted grade: the record stores the outcome after the attack.
    assert (
        recs[0]["payload"]["outcomes"]["signed_move"]["challenge"]["grade_after"]
        == (ch["grade_after"])
    )
    assert store.lineage(recs[0]["record_id"])["children"][0]["relation"] == "challenges"


# ------------------------------------------------- validation and registry
def _planted(n: int = 6000, seed: int = 5, lift: float = 1.0) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    fwd = rng.normal(0, 1, n)
    idx = np.arange(30, n - 30, 25)
    fwd[idx] += lift
    return fwd, idx


def test_purged_cv_refits_inside_each_fold_and_rejects_noise() -> None:
    fwd, idx = _planted()
    n, embargo = len(fwd), 20
    masks: list[np.ndarray] = []

    def refit(mask: np.ndarray) -> np.ndarray:
        masks.append(mask.copy())
        return idx

    good = st.purged_cv(fwd, idx, None, n=n, horizon=5, embargo=embargo, refit=refit)
    assert good["passed"] and "refit per fold" in good["method"]
    assert len(masks) == st.CV_FOLDS
    for mask, f in zip(masks, good["folds"], strict=True):
        a, b = f["fold"]
        # The fold and the embargo on both sides are never in the training mask.
        assert not mask[max(0, a - embargo) : min(n, b + embargo)].any()
    noise = np.random.default_rng(9).normal(0, 1, n)
    bad = st.purged_cv(noise, idx, np.ones(len(idx)), n=n, horizon=5, embargo=embargo)
    assert not bad["passed"] and "rule fixed" in bad["method"]


def test_embargoed_walk_forward_gaps_purges_and_needs_the_sign() -> None:
    fwd, idx = _planted()
    d = np.ones(len(idx))
    kw = dict(start=1000, stop=len(fwd), horizon=5, embargo=40)
    wf = st.embargoed_walk_forward(fwd, idx, d, sign=1.0, **kw)
    assert wf["passed"] and wf["usable"] == st.WF_WINDOWS
    wins = wf["windows"]
    for w0, w1 in zip(wins, wins[1:], strict=False):
        assert w1["start"] - w0["end"] == 40
    for w in wins:
        assert w["n"] == int(((idx >= w["start"]) & (idx < w["end"] - 5)).sum())
    assert not st.embargoed_walk_forward(fwd, idx, d, sign=-1.0, **kw)["passed"]
    noise = np.random.default_rng(9).normal(0, 1, len(fwd))
    assert not st.embargoed_walk_forward(noise, idx, d, sign=1.0, **kw)["passed"]
    short = st.embargoed_walk_forward(
        fwd, idx, d, sign=1.0, start=0, stop=300, horizon=5, embargo=40
    )
    assert short["status"] == "not_applicable" and not short["passed"]


def test_holdout_is_not_read_after_the_budget() -> None:
    store = _store()
    ctx = st.context(synthetic_walk(3000, seed=4), store=store)
    for k in range(st.HOLDOUT_BUDGET):
        store.touch_holdout(ctx.label, ctx.holdout_start, f"cfg{k}", "test")
    idx = np.arange(ctx.holdout_start, 2950, 12)
    d = np.ones(len(idx))
    out = st._holdout_check(ctx, idx, d, ctx.fwd, 1.0, "new-config")
    assert out["status"] == "budget_exhausted" and out["untouched"] is False
    assert store.holdout_uses(ctx.label) == st.HOLDOUT_BUDGET
    assert not store.holdout_seen(ctx.label, "new-config")
    # A configuration that already saw it may look again; nothing new is counted.
    again = st._holdout_check(ctx, idx, d, ctx.fwd, 1.0, "cfg3")
    assert again["status"] != "budget_exhausted"
    assert store.holdout_uses(ctx.label) == st.HOLDOUT_BUDGET


def test_evaluate_reports_cv_walk_forward_and_holdout_gates(walk_ctx: st.StudyContext) -> None:
    rows = st.evaluate(
        walk_ctx, [{"key": "every-40", "idx": np.arange(100, 2900, 40), "dirs": None}], family="t"
    )
    out = rows[0]
    assert {"purged_cv", "walk_forward_embargoed"} <= set(out)
    assert out["walk_forward_embargoed"]["embargo"] >= walk_ctx.horizon
    # A random walk is not graded above statistically_supported.
    assert not validation.at_least(out["grade"], "out_of_sample_validated")


def test_every_study_run_is_registered_and_reproducible(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ds, rows = _datasets(tmp_path)
    store = _store(negative=True)

    def broken(ctx: Any, store_: Any, extra: Any) -> list[dict]:
        raise RuntimeError("planted failure")

    monkeypatch.setitem(director.STUDIES, "motifs", (broken, 1000, 0.2, False))
    p, _ = director.create_program(store, rows[:1], name="reg", studies=["genome", "motifs"])
    while p["status"] in ("queued", "running"):
        p = director.step(store, p["program_id"], ds.load, max_seconds=60)
    by_study = {v["study"]: v for v in p["results"].values()}
    assert by_study["motifs"]["status"] == "failed"
    exps = director.experiments(store)
    assert {e["verdict"] for e in exps} == {"done", "failed"}
    assert all(e["experiment_id"] for e in p["results"].values())
    failed = next(e for e in exps if e["verdict"] == "failed")
    assert "planted failure" in failed["reasons"][0] and failed["dataset_hash"]
    assert all(store.negative.verify_experiment(e["id"]) for e in exps)
    done = by_study["genome"]["experiment_id"]
    rep = director.reproduce(store, done, ds.load)
    assert rep["verdict"] == "reproduced" and rep["replayed"] == rep["original"]
    # A failure reproduces as the same failure.
    assert director.reproduce(store, failed["id"], ds.load)["verdict"] == "reproduced"
    # The replay ran on a snapshot: the original store gained no knowledge.
    before = sum(v for g in store.counts().values() for v in g.values())
    director.reproduce(store, done, ds.load)
    assert sum(v for g in store.counts().values() for v in g.values()) == before
    other = synthetic_walk(2500, seed=77, instrument="AAA")
    assert director.reproduce(store, done, lambda *_: other)["verdict"] == "data_changed"
    monkeypatch.setattr(store.negative, "_code_version", "different")
    assert director.reproduce(store, done, ds.load)["verdict"] == "code_changed"
    assert len(store.negative.experiments(kind=director.REPRODUCTION_KIND)) == 5


def test_api_experiments_and_reproduce_is_trusted_only(tmp_path: Path) -> None:
    app = _app(tmp_path)
    client = TestClient(app, client=LOCAL)
    remote = TestClient(app, client=REMOTE)
    rt = app.state.amqi
    rt.datasets.save("syn_a", synthetic_walk(2500, seed=41, instrument="AAA"))
    rows = rt.datasets.list()
    p, _ = director.create_program(rt.store, rows, name="api-reg", studies=["genome"])
    while p["status"] in ("queued", "running"):
        p = director.step(rt.store, p["program_id"], rt.load, max_seconds=60, others=rt.others)
    listed = client.get("/api/v1/amqi/experiments", params={"study": "genome"}).json()
    eid = listed["experiments"][0]["id"]
    one = client.get(f"/api/v1/amqi/experiments/{eid}").json()
    assert one["integrity"] is True and one["reproductions"] == []
    assert remote.post(f"/api/v1/amqi/experiments/{eid}/reproduce").status_code == 403
    rep = client.post(f"/api/v1/amqi/experiments/{eid}/reproduce")
    assert rep.status_code == 200 and rep.json()["verdict"] == "reproduced"
    assert client.get(f"/api/v1/amqi/experiments/{eid}").json()["reproductions"]
    assert client.get("/api/v1/amqi/experiments/nope").status_code == 404
    assert client.post("/api/v1/amqi/experiments/nope/reproduce").status_code == 409
