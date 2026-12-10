"""Infinity M9: holdout protocol, the verification orchestrator, evidence
packages, reproduction, contradiction preservation, calibration runs,
resource behaviour and PostgreSQL persistence.

Synthetic series only: they are calibration material, never market data.
"""

from __future__ import annotations

import os
import time
import tracemalloc

import numpy as np
import pytest

from research.amqi_x.knowledge import KnowledgeStore
from research.discovery.bars import Bars
from research.infinity.calibration import Calibration, CalibrationConfig, CalibrationError
from research.infinity.controls import generate
from research.infinity.engine import CycleConfig, Dataset, run_cycle
from research.infinity.graph import KnowledgeGraph
from research.infinity.holdout import HoldoutError, HoldoutRegistry
from research.infinity.meta import MetaResearch
from research.infinity.verification import STAGES, VerificationError, Verifier, VerifyConfig

FAST = VerifyConfig(permutations=49, cv_permutations=49, max_rows=None)


def _store(url: str = "sqlite://") -> KnowledgeStore:
    return KnowledgeStore(url)


def _relation(store: KnowledgeStore, b: Bars, label: str, source: str, target: str = "next_ret",
              measure: str = "mi", lag: int = 0, replications: list[str] | None = None) -> str:
    subject = f"info:{measure}:{source}->{target}:lag{lag}"
    rec = store.add(
        kind="information_relation",
        source="infinity.engine",
        dataset=label,
        instrument=b.instrument,
        timeframe=b.timeframe,
        series=b.series,
        data_end=int(b.t[-1]),
        code_version="test",
        config={"subject": subject, "label": label},
        evidence_grade="experimental",
        confidence={"p": 0.01},
        limitations=["test record"],
        title=subject,
        payload={
            "epistemic": "hypothesis",
            "subject": subject,
            "relation": {"source": source, "target": target, "measure": measure, "lag": lag},
            "method": {"bins": 6},
            "replications": [{"dataset": d} for d in (replications or [])],
        },
    )
    return rec["record_id"]


class Data:
    def __init__(self) -> None:
        self.bars: dict[str, Bars] = {}

    def put(self, label: str, b: Bars) -> Bars:
        self.bars[label] = b
        return b

    def load(self, dataset_id: str, version: str) -> Bars:
        return self.bars[f"{dataset_id}@{version}"]


def _instrument(b: Bars, name: str) -> Bars:
    b.instrument = name
    return b


# ------------------------------------------------------------- holdout
def test_holdout_registration_access_budget_repeat_and_version_binding():
    store = _store()
    b = generate("random_walk", 3000, 1)
    reg = HoldoutRegistry(store)
    start = int(b.t[2500])
    with pytest.raises(HoldoutError, match="at least"):
        reg.register(dataset_id="rw", version="v1", bars=b, holdout_start=int(b.t[2900]))
    h = reg.register(dataset_id="rw", version="v1", bars=b, holdout_start=start, budget=2)
    assert h["status"] == "active" and h["payload"]["content_hash"] == b.content_hash()
    with pytest.raises(HoldoutError) as e:
        reg.register(dataset_id="rw", version="v1", bars=b, holdout_start=start)
    assert e.value.code == "holdout_exists"
    calls = []

    def fn(bars, i):
        calls.append(i)
        return {"rows": len(bars) - i}

    first = reg.evaluate(h["record_id"], config={"q": 1}, bars=b, fn=fn)
    again = reg.evaluate(h["record_id"], config={"q": 1}, bars=b, fn=fn)
    assert first["repeated"] is False and again["repeated"] is True
    assert again["result"] == first["result"] and len(calls) == 1  # served from the record
    reg.evaluate(h["record_id"], config={"q": 2}, bars=b, fn=fn)
    with pytest.raises(HoldoutError) as e:
        reg.evaluate(h["record_id"], config={"q": 3}, bars=b, fn=fn)
    assert e.value.code == "holdout_budget"
    other = generate("random_walk", 3000, 2)
    with pytest.raises(HoldoutError) as e:
        reg.evaluate(h["record_id"], config={"q": 1}, bars=other, fn=fn)
    assert e.value.code == "holdout_version_mismatch"
    got = reg.get(h["record_id"])
    outcomes = [a["outcome"] for a in got["accesses"]]
    assert outcomes.count("evaluated") == 2 and "repeat_served_from_record" in outcomes
    assert "refused_budget" in outcomes and "refused_version_mismatch" in outcomes
    assert got["budget_left"] == 0
    assert store.holdout_uses(f"infinity_holdout:{h['record_id']}") == 2


def test_holdout_contamination_and_adaptive_reuse_invalidate():
    store = _store()
    b = generate("random_walk", 3000, 1)
    reg = HoldoutRegistry(store)
    # A record that already read the whole series contaminates any later start.
    _relation(store, b, "rw@v1", "logret")
    with pytest.raises(HoldoutError) as e:
        reg.register(dataset_id="rw", version="v1", bars=b, holdout_start=int(b.t[2500]))
    assert e.value.code == "holdout_contaminated"

    store2 = _store()
    reg2 = HoldoutRegistry(store2)
    h = reg2.register(dataset_id="rw", version="v1", bars=b, holdout_start=int(b.t[2500]))
    reg2.evaluate(h["record_id"], config={"cfg": 1}, bars=b, fn=lambda bb, i: {"ok": 1},
                  parent="kr_x")
    with pytest.raises(HoldoutError) as e:
        reg2.evaluate(h["record_id"], config={"cfg": 2}, bars=b, fn=lambda bb, i: {"ok": 2},
                      parent="kr_x")
    assert e.value.code == "holdout_invalidated"
    assert reg2.get(h["record_id"])["status"] == "invalidated"
    with pytest.raises(HoldoutError):
        reg2.evaluate(h["record_id"], config={"cfg": 9}, bars=b, fn=lambda bb, i: {})
    # A reader that reaches into an active holdout later is detected by scan.
    h2 = HoldoutRegistry(_store())
    st3 = h2.store
    hh = h2.register(dataset_id="rw", version="v1", bars=b, holdout_start=int(b.t[2500]))
    _relation(st3, b, "rw@v1", "absret")
    assert h2.scan(hh["record_id"])["status"] == "invalidated"


def test_a_cycle_respects_a_registered_holdout():
    store = _store()
    g1 = generate("garch", 4000, 1)
    reg = HoldoutRegistry(store)
    start = int(g1.t[3500])
    reg.register(dataset_id="g1", version="v1", bars=g1, holdout_start=start)
    s = run_cycle(store, [Dataset("g1", "v1", g1)],
                  CycleConfig(max_questions=1, gp_seconds=0.2, gp_null_runs=9,
                              sparse_null_runs=19, permutations=29))
    assert s["holdout_cuts"]["g1@v1"] == start
    for r in store.records(limit=500):
        if r["source"].startswith("infinity.") and r["source"] != "infinity.holdout":
            assert r["data_end"] < start, r["kind"]
    assert reg.list()[0]["status"] == "active"


# -------------------------------------------------------- verification
def _ar_setup(store: KnowledgeStore) -> tuple[Data, str]:
    data = Data()
    a = data.put("ar@v1", _instrument(generate("colored_noise_pos", 6000, 21), "SYN_AR"))
    data.put("ar2@v1", _instrument(generate("colored_noise_pos", 6000, 22), "SYN_AR2"))
    rid = _relation(store, a, "ar@v1", "logret", replications=["ar2@v1"])
    return data, rid


def test_verification_of_a_real_directional_effect_writes_a_complete_evidence_package():
    store = _store()
    data, rid = _ar_setup(store)
    v = Verifier(store, data.load)
    rep = v.run(rid, FAST)
    p = rep["payload"]
    assert set(p["stages"]) == set(STAGES)
    assert p["stages"]["sign"]["passed"] is True
    assert p["verdict"] in ("robust_under_stress", "supported_not_robust"), p["reasons"]
    ev = p["evidence"]
    for key in ("finding", "dataset_lineage", "feature_definitions", "feature_availability",
                "configuration", "configuration_hash", "code", "intervals", "statistics",
                "sensitivity", "adversarial", "sign", "replication", "holdout", "stage_records"):
        assert key in ev, key
    assert ev["dataset_lineage"]["content_hash_full_version"]
    assert ev["intervals"]["fit"][1] < ev["intervals"]["test"][0]
    assert any("not causation" in lim for lim in rep["limitations"])
    assert "economically_relevant" in p["never_assigned"]
    assert "economically_relevant" not in p["classifications"]
    assert store.verify(rep["record_id"])
    for rid_ in ev["stage_records"].values():
        assert store.verify(rid_)
    # The evidence ladder is reused: the report is graded, synthetic stays experimental.
    assert rep["evidence_grade"] in ("experimental", "inconclusive", "rejected")
    # Meta-research sees the verification, separate from discovery runs.
    perf = MetaResearch(store).performance()
    assert perf["verification"]


def test_a_magnitude_only_finding_is_rejected_directionally_and_contradictions_are_kept():
    store = _store()
    data = Data()
    g = data.put("g@v1", _instrument(generate("garch", 6000, 5), "SYN_G"))
    rid = _relation(store, g, "g@v1", "absret")
    v = Verifier(store, data.load)
    rep = v.run(rid, FAST)
    assert rep["payload"]["verdict"] in ("rejected_directional", "rejected", "inconclusive",
                                         "fragile")
    assert rep["payload"]["verdict"] != "robust_under_stress"
    # The candidate record itself is untouched: verification adds records only.
    assert store.verify(rid) and store.get(rid)["evidence_grade"] == "experimental"
    graph = KnowledgeGraph(store)
    claims = graph.claims("info:mi:absret->next_ret:lag0")
    assert claims  # the verification claim is stored next to the original


def test_cross_asset_sign_disagreement_is_recorded_with_both_sides():
    store = _store()
    data = Data()
    a = data.put("pos@v1", _instrument(generate("colored_noise_pos", 6000, 31), "SYN_P"))
    data.put("neg@v1", _instrument(generate("colored_noise_neg", 6000, 32), "SYN_N"))
    rid = _relation(store, a, "pos@v1", "logret", replications=["neg@v1"])
    rep = Verifier(store, data.load).run(rid, FAST)
    sign = Verifier(store, data.load).stage_records(rep["payload"]["run_id"])["sign"]
    res = sign["payload"]["result"]
    assert res["consistency"]["status"] == "contradictory"
    assert any(r["verdict"] == "direction_reversed" for r in res["replications"])
    contra = KnowledgeGraph(store).contradictions(limit=50)
    assert contra, "the reversed direction must be a contradiction record"
    dirs = [r for r in store.records(kind="validation_evidence", limit=100)
            if r["payload"].get("direction")]
    assert {r["payload"]["direction"] for r in dirs} == {"positive", "negative"}


def test_verification_resumes_stage_by_stage_and_reproduces():
    store = _store()
    data, rid = _ar_setup(store)
    v = Verifier(store, data.load)
    run_id = "vr_resume_test"
    out = v.step(run_id, rid, FAST, budget_seconds=0.0)  # one stage per call
    assert out["done"] is False and out["stages_done"] == ["integrity"]
    out = v.step(run_id, rid, FAST, budget_seconds=0.0, stop=lambda: True)
    assert out["stages_done"] == ["integrity"]  # a stop request runs nothing more
    calls = 1
    while not out["done"]:
        out = v.step(run_id, rid, FAST, budget_seconds=0.0)
        calls += 1
    assert calls == len(STAGES)
    rep = out["report"]
    assert v.progress(run_id)["done"] is True
    # Calling again after completion returns the same report: nothing is rerun.
    assert v.step(run_id, rid, FAST)["report"]["record_id"] == rep["record_id"]
    rr = v.reproduce(rep["record_id"])
    assert rr["verdict"] == "reproduced", rr
    assert store.verify(rr["record_id"])


def test_reproduction_detects_changed_data():
    store = _store()
    data, rid = _ar_setup(store)
    v = Verifier(store, data.load)
    rep = v.run(rid, FAST)
    data.put("ar@v1", _instrument(generate("colored_noise_pos", 6000, 99), "SYN_AR"))
    rr = v.reproduce(rep["record_id"])
    assert rr["verdict"] in ("data_changed", "code_changed")
    if rr["verdict"] == "code_changed":  # only when the git commit is unavailable/changed
        pytest.skip("git commit changed during the test run")


def test_verification_uses_the_holdout_once_and_repeats_from_the_record():
    store = _store()
    data = Data()
    a = data.put("ar@v1", _instrument(generate("colored_noise_pos", 8000, 41), "SYN_AR"))
    h = HoldoutRegistry(store).register(dataset_id="ar", version="v1", bars=a,
                                        holdout_start=int(a.t[6500]))
    b_research = a.slice(0, 6500)
    rid = _relation(store, b_research, "ar@v1", "logret")
    v = Verifier(store, data.load)
    rep = v.run(rid, FAST)
    ho = rep["payload"]["evidence"]["holdout"]
    assert ho["status"] == "evaluated" and ho["holdout"] == h["record_id"]
    assert ho["result"]["holdout_rows"] == 1500
    # Every non-holdout stage saw only research bars.
    assert rep["data_end"] < int(a.t[6500])
    rr = v.reproduce(rep["record_id"])
    assert rr["verdict"] == "reproduced"
    got = HoldoutRegistry(store).get(h["record_id"])
    assert got["distinct_configurations"] == 1 and got["status"] == "active"


def test_unverifiable_inputs_are_refused():
    store = _store()
    v = Verifier(store, Data().load)
    with pytest.raises(VerificationError):
        v.run("kr_missing", FAST)
    with pytest.raises(VerificationError):
        VerifyConfig(permutations=5).check()
    with pytest.raises(VerificationError):
        VerifyConfig(cv_permutations=29).check()


# ---------------------------------------------------------- calibration
def test_calibration_runs_resume_and_report():
    store = _store()
    cal = Calibration(store)
    cfg = CalibrationConfig(scenarios=("random_walk", "colored_noise_pos"), seeds=3, n=3000)
    out = cal.step("cal_t", cfg, budget_seconds=0.0)
    assert out["done"] is False and out["scenarios_done"] == ["random_walk"]
    out = cal.step("cal_t", cfg, budget_seconds=0.0)
    assert out["done"] is True
    rep = out["report"]
    assert [s["scenario"] for s in rep["payload"]["scenarios"]] == ["random_walk",
                                                                    "colored_noise_pos"]
    assert rep["series"] == "synthetic" and store.verify(rep["record_id"])
    assert cal.step("cal_t", cfg)["report"]["record_id"] == rep["record_id"]
    with pytest.raises(CalibrationError):
        CalibrationConfig(scenarios=("nope",)).check()


# ---------------------------------------------------------- performance
def test_large_series_are_bounded_in_time_memory_and_deterministic():
    store = _store()
    data = Data()
    n = 200_000
    big = data.put("big@v1", _instrument(generate("colored_noise_pos", n, 3), "SYN_BIG"))
    rid = _relation(store, big, "big@v1", "logret")
    v = Verifier(store, data.load)
    cfg = VerifyConfig(permutations=49, cv_permutations=49, max_rows=20_000)
    tracemalloc.start()
    t0 = time.monotonic()
    out = v.step("vr_big", rid, cfg, budget_seconds=0.0)
    first = time.monotonic() - t0
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert out["stages_done"] == ["integrity"]
    assert first < 60, first
    assert peak < 400 * 2**20, peak  # max_rows bounds the working set
    stage = v.stage_records("vr_big")["integrity"]["payload"]["result"]
    assert stage["lineage"]["rows_research_region"] == 20_000
    # Same seed, same configuration: identical stage results.
    v.step("vr_big2", rid, cfg, budget_seconds=0.0)
    a = v.stage_records("vr_big")["integrity"]["payload"]["result_hash"]
    b = v.stage_records("vr_big2")["integrity"]["payload"]["result_hash"]
    assert a == b


# ------------------------------------------------------------ postgres
PG = os.environ.get("THANOS_TEST_POSTGRES_URL")


@pytest.mark.skipif(not PG, reason="THANOS_TEST_POSTGRES_URL not set")
def test_verification_and_holdout_records_on_postgresql():
    from sqlalchemy import create_engine, text

    eng = create_engine(PG)
    schema = f"m9_{int(time.time() * 1000) % 10**9}"
    with eng.begin() as c:
        c.execute(text(f"CREATE SCHEMA {schema}"))
    url = PG + ("&" if "?" in PG else "?") + f"options=-csearch_path%3D{schema}"
    try:
        store = KnowledgeStore(url)
        data = Data()
        a = data.put("ar@v1", _instrument(generate("colored_noise_pos", 7000, 51), "SYN_PG"))
        h = HoldoutRegistry(store).register(dataset_id="ar", version="v1", bars=a,
                                            holdout_start=int(a.t[6000]))
        rid = _relation(store, a.slice(0, 6000), "ar@v1", "logret")
        v = Verifier(store, data.load)
        rep = v.run(rid, FAST)
        assert store.verify(rep["record_id"])
        assert v.report(rep["payload"]["run_id"])["record_id"] == rep["record_id"]
        assert HoldoutRegistry(store).get(h["record_id"])["distinct_configurations"] == 1
        assert v.reproduce(rep["record_id"])["verdict"] == "reproduced"
        dialect = store.engine.dialect.name
        assert dialect == "postgresql"
    finally:
        with eng.begin() as c:
            c.execute(text(f"DROP SCHEMA {schema} CASCADE"))
        eng.dispose()


def test_series_helper_is_not_market_data():
    b = generate("random_walk", 100, 1)
    assert b.series == "synthetic"
    assert np.all(np.diff(b.t) > 0)
