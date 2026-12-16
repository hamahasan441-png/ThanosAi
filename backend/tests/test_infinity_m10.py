"""Infinity M10: cross-asset, regime and anomaly question kinds.

Derived features (alignment, no forward fill, causality), the new cycle
kinds and their placebos, the verifier on derived findings (partner loading,
joint holdout access, the beyond-own and regime-specific gates), the M10
calibration scenarios, the HTTP surface and PostgreSQL persistence.

Synthetic series only: they are calibration material, never market data.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from research.amqi_x.knowledge import KnowledgeStore
from research.discovery.bars import Bars, resample
from research.infinity import features as fx
from research.infinity import temporal
from research.infinity.calibration import Calibration, CalibrationConfig
from research.infinity.controls import M10_SCENARIOS, generate_m10
from research.infinity.engine import CycleConfig, Dataset, run_cycle
from research.infinity.finding import from_record
from research.infinity.holdout import HoldoutRegistry
from research.infinity.verification import STAGES, Verifier, VerifyConfig

FAST = VerifyConfig(permutations=49, cv_permutations=49, max_rows=None)
LOCAL = ("127.0.0.1", 50000)
V = "/api/v1/infinity"


class Data:
    def __init__(self, **bars: Bars) -> None:
        self.bars = {f"{k}@v1": b for k, b in bars.items()}

    def load(self, dataset_id: str, version: str) -> Bars:
        return self.bars[f"{dataset_id}@{version}"]


def _derived(store: KnowledgeStore, b: Bars, label: str, source: str, target: str, *,
             spec: dict[str, Any] | None = None, condition: dict[str, Any] | None = None,
             measure: str = "mi", lag: int = 0) -> str:
    cond = f"|{condition['feature']}={condition['level']}" if condition else ""
    subject = f"info:{measure}:{source}->{target}{cond}:lag{lag}"
    rel: dict[str, Any] = {"source": source, "target": target, "measure": measure, "lag": lag}
    if spec:
        rel["feature_spec"] = spec
    if condition:
        rel["condition"] = condition
    rec = store.add(
        kind="information_relation", source="infinity.engine", dataset=label,
        instrument=b.instrument, timeframe=b.timeframe, series=b.series,
        data_end=int(b.t[-1]), code_version="test", config={"subject": subject},
        evidence_grade="experimental", confidence={"p": 0.01}, limitations=["test record"],
        title=subject,
        payload={"epistemic": "hypothesis", "subject": subject, "relation": rel,
                 "method": {"bins": 6}},
    )
    return rec["record_id"]


# ------------------------------------------------------------- features
def test_cross_asset_alignment_refuses_what_it_cannot_align_and_never_fills_forward():
    a, b = generate_m10("xa_planted_lead", 3000, 1)
    with pytest.raises(fx.FeatureError):
        fx.cross_values(a, resample(b, "H4"), "logret")  # coarser partner: refused
    with pytest.raises(fx.FeatureError):
        fx.cross_values(a, b.slice(0, 250), "logret")  # overlap below 300 bars
    keep = np.ones(len(b), dtype=bool)
    keep[1000:1010] = False  # ten missing partner bars
    gap = Bars(b.instrument, b.timeframe, b.t[keep], b.open[keep], b.high[keep], b.low[keep],
               b.close[keep], b.volume[keep], source=b.source, series=b.series)
    vals, rep = fx.cross_values(a, gap, "logret")
    assert np.isnan(vals[1000:1010]).all()
    assert np.isnan(vals[1010])  # the return across the gap is not a one-bar return
    assert np.isfinite(vals[1011]) and np.isfinite(vals[999])
    full, _ = fx.cross_values(a, b, "logret")
    assert np.isclose(full[999], vals[999])


def test_every_derived_feature_passes_the_truncation_audit_and_models_start_late():
    a, b = generate_m10("xa_planted_lead", 3000, 2)
    specs = [fx.cross_spec("b@v1", b.instrument, v) for v in fx.CROSS_VARIABLES]
    specs += [fx.regime_spec(r) for r in ("vol", "trend", "hmm")]
    specs += [fx.anomaly_spec(x) for x in ("abs_ret_z", "range_z", "iforest")]
    build = fx.Builder(specs, {"b@v1": b})
    st = build(a)
    for s in specs:
        assert fx.name_of(s) in st["info_features"] and fx.name_of(s) in st["derived"]
    # Fitted models give no value before their first causal fit.
    assert np.isnan(st["info_features"]["regime.hmm"][: fx.FIRST_FIT]).all()
    assert np.isnan(st["info_features"]["anomaly.iforest"][: fx.FIRST_FIT]).all()
    aud = temporal.audit_state(a, build=build, probes=4)
    assert aud["passed"], aud["leaks"]


def test_a_partner_with_shifted_timestamps_is_flagged_by_the_clock_check():
    a, b = generate_m10("xa_timestamp_leak", 4000, 3)
    assert fx.clock_check(a, b)["flagged"] is True
    a, b = generate_m10("xa_planted_lead", 4000, 3)
    clock = fx.clock_check(a, b)
    assert clock["flagged"] is False and clock["strongest_lag"] == 0


# ---------------------------------------------------------------- cycle
def test_cross_asset_cycle_finds_the_planted_lead_and_rejects_its_placebo():
    store = KnowledgeStore("sqlite://")
    a, b = generate_m10("xa_planted_lead", 5000, 4)
    cfg = CycleConfig(kinds=("cross_asset",), max_questions=6, permutations=99)
    out = run_cycle(store, [Dataset("a", "v1", a)], cfg, cross=[Dataset("b", "v1", b)])
    assert out["derived_features"]["cross_sources"] == ["b@v1"]
    recs = store.records(kind="information_relation", limit=500)
    assert recs and all(r["payload"]["relation"].get("feature_spec") for r in recs)
    subj = {r["payload"]["subject"]: r for r in recs}
    lead = subj["info:mi:xa.SYN_B.logret->next_ret:lag0"]
    assert lead["evidence_grade"] not in ("rejected", "inconclusive")
    assert from_record(lead).feature_spec["dataset"] == "b@v1"
    placebos = [r for r in recs if "placebo" in r["payload"]["subject"]]
    assert all(r["evidence_grade"] == "rejected" for r in placebos)


def test_null_pairs_and_the_default_kinds_add_no_derived_findings():
    store = KnowledgeStore("sqlite://")
    a, b = generate_m10("xa_independent", 4000, 5)
    run_cycle(store, [Dataset("a", "v1", a)],
              CycleConfig(kinds=("cross_asset",), max_questions=6, permutations=99),
              cross=[Dataset("b", "v1", b)])
    good = [r for r in store.records(kind="information_relation", limit=500)
            if r["evidence_grade"] not in ("rejected", "inconclusive")]
    assert not good, [r["payload"]["subject"] for r in good]
    store2 = KnowledgeStore("sqlite://")
    out = run_cycle(store2, [Dataset("a", "v1", a)], CycleConfig(max_questions=2),
                    cross=[Dataset("b", "v1", b)])
    assert not (out.get("derived_features") or {}).get("built")
    assert not any(r["payload"].get("relation", {}).get("feature_spec")
                   for r in store2.records(kind="information_relation", limit=500))
    with pytest.raises(ValueError):
        run_cycle(store2, [Dataset("a", "v1", a)], CycleConfig(kinds=("astrology",)))


def test_regime_and_anomaly_cycles_record_conditions_and_magnitude_only():
    store = KnowledgeStore("sqlite://")
    a, _ = generate_m10("regime_planted", 5000, 6)
    run_cycle(store, [Dataset("a", "v1", a)],
              CycleConfig(kinds=("regime", "anomaly"), max_questions=12, permutations=99))
    recs = store.records(kind="information_relation", limit=1000)
    cond = [r for r in recs if r["payload"]["relation"].get("condition")]
    assert cond
    c = from_record(cond[0])
    assert c.condition["feature"].startswith("regime.") and c.condition["level"]
    # Each conditional finding is linked to the hypothesis that states its own
    # level (M11: the specification carries the condition, so "high" and "low"
    # no longer share a hypothesis id).
    for r in cond:
        parents = [store.get(p["id"]) for p in store.lineage(r["record_id"])["parents"]]
        hyp = [p for p in parents if p and p["kind"] == "hypothesis"]
        assert hyp, r["record_id"]
        spec = hyp[0]["payload"]["hypothesis"]["specification"]
        assert spec["condition"] == r["payload"]["relation"]["condition"]
    assert any(r["payload"]["subject"].startswith("info:mi:anomaly.") for r in recs)
    assert all(r["evidence_grade"] == "rejected" for r in recs
               if "placebo" in r["payload"]["subject"])


# ------------------------------------------------------------- verifier
def test_cross_asset_verification_loads_the_partner_and_logs_both_holdouts():
    store = KnowledgeStore("sqlite://")
    a, b = generate_m10("xa_planted_lead", 8000, 3)
    data = Data(a=a, b=b)
    reg = HoldoutRegistry(store)
    ha = reg.register(dataset_id="a", version="v1", bars=a, holdout_start=int(a.t[6500]))
    hb = reg.register(dataset_id="b", version="v1", bars=b, holdout_start=int(b.t[6500]))
    spec = fx.cross_spec("b@v1", b.instrument, "logret")
    rid = _derived(store, a.slice(0, 6500), "a@v1", fx.name_of(spec), "next_ret", spec=spec)
    v = Verifier(store, data.load)
    rep = v.run(rid, FAST)
    p = rep["payload"]
    assert set(p["stages"]) == set(STAGES)
    assert p["verdict"] == "robust_under_stress", p["reasons"]
    ev = p["evidence"]
    partner = ev["dataset_lineage"]["cross_asset_partner"]
    assert partner["dataset"] == "b@v1" and partner["rows_research_region"] == 6500
    assert ev["holdout"]["status"] == "evaluated"
    assert ev["holdout"]["partner_holdout"] == hb["record_id"]
    assert reg.get(ha["record_id"])["distinct_configurations"] == 1
    assert reg.get(hb["record_id"])["distinct_configurations"] == 1
    assert ev["adversarial"]["beyond_own"]["passed"] is True
    assert v.reproduce(rep["record_id"])["verdict"] == "reproduced"
    # The repeat reads nothing new on either holdout.
    assert reg.get(hb["record_id"])["distinct_configurations"] == 1


def test_a_common_shock_fails_the_beyond_own_gate():
    store = KnowledgeStore("sqlite://")
    a, b = generate_m10("xa_common_shock", 6000, 7)
    spec = fx.cross_spec("b@v1", b.instrument, "absret")
    rid = _derived(store, a, "a@v1", fx.name_of(spec), "next_absret", spec=spec)
    rep = Verifier(store, Data(a=a, b=b).load).run(rid, FAST)
    p = rep["payload"]
    assert p["evidence"]["adversarial"]["beyond_own"]["passed"] is False
    assert p["verdict"] != "robust_under_stress"
    assert any("cross_asset_beyond_own" in r for r in p["reasons"]) or p["verdict"] in (
        "rejected", "rejected_directional", "fragile", "inconclusive")


def test_regime_conditional_findings_run_every_stage_with_a_regime_method_variant():
    store = KnowledgeStore("sqlite://")
    a, _ = generate_m10("regime_planted", 6000, 6)
    cond = {"feature": "regime.hmm", "level": "turbulent", "spec": fx.regime_spec("hmm")}
    rid = _derived(store, a, "a@v1", "logret", "next_ret", condition=cond)
    v = Verifier(store, Data(a=a).load)
    rep = v.run(rid, FAST)
    p = rep["payload"]
    assert set(p["stages"]) == set(STAGES)
    assert "regime_specific" in p["evidence"]["adversarial"]
    sens = v.stage_records(p["run_id"])["sensitivity"]["payload"]["result"]
    assert any(x["dimension"] == "regime_method" for x in sens["variants"])
    assert p["evidence"]["feature_definitions"]
    assert v.reproduce(rep["record_id"])["verdict"] == "reproduced"


def test_a_partner_holdout_on_another_version_is_not_read():
    store = KnowledgeStore("sqlite://")
    a, b = generate_m10("xa_planted_lead", 8000, 8)
    data = Data(a=a, b=b)
    data.bars["b@v2"] = b
    reg = HoldoutRegistry(store)
    reg.register(dataset_id="a", version="v1", bars=a, holdout_start=int(a.t[6500]))
    hb = reg.register(dataset_id="b", version="v2", bars=b, holdout_start=int(b.t[6500]))
    spec = fx.cross_spec("b@v1", b.instrument, "logret")
    rid = _derived(store, a.slice(0, 6500), "a@v1", fx.name_of(spec), "next_ret", spec=spec)
    rep = Verifier(store, data.load).run(rid, FAST)
    ho = rep["payload"]["evidence"]["holdout"]
    assert ho["status"] == "not_run_partner_holdout_unmatched"
    assert reg.get(hb["record_id"])["distinct_configurations"] == 0


# ---------------------------------------------------------- calibration
def test_m10_calibration_scenarios_run_as_a_calibration_battery():
    cfg = CalibrationConfig(scenarios=("xa_planted_lead", "xa_timestamp_leak", "anomaly_null"),
                            seeds=3, n=3000)
    cfg.check()
    store = KnowledgeStore("sqlite://")
    out = Calibration(store).step("cal_m10", cfg)
    assert out["done"] is True
    rows = {s["scenario"]: s for s in out["report"]["payload"]["scenarios"]}
    assert set(rows) == set(cfg.scenarios)
    assert set(M10_SCENARIOS) >= set(rows)
    leak = rows["xa_timestamp_leak"]
    assert leak["passed"] is True, leak


# ------------------------------------------------------------------ API
def _app(tmp_path: Path) -> Any:
    from app.config.settings import Settings
    from app.main import create_app

    return create_app(Settings(research_data_path=str(tmp_path / "research"),
                               workflow_url=f"sqlite:///{tmp_path / 'wf.db'}",
                               infinity_cycle_seconds=30))


def test_cycle_api_takes_kinds_and_cross_sources_and_runs_in_the_worker(tmp_path):
    from fastapi.testclient import TestClient

    from ai.workflows.worker import Worker

    app = _app(tmp_path)
    rt = app.state.infinity
    a, b = generate_m10("xa_planted_lead", 3000, 9)
    rt.datasets.save("syn_a", a)
    rt.datasets.save("syn_b", b)
    labels = {d["dataset_id"]: f"{d['dataset_id']}@{d['version']}" for d in rt.datasets.list()}
    client = TestClient(app, client=LOCAL)
    url = f"{V}/cycles"
    base = {"datasets": [labels["syn_a"]], "max_questions": 2}
    assert client.post(url, json={**base, "kinds": ["astrology"]}).status_code == 422
    assert client.post(url, json={**base, "kinds": ["cross_asset"],
                                  "cross_sources": ["nope@1"]}).status_code == 400
    assert client.post(url, json={**base, "cross_sources": [labels["syn_b"]]}).status_code == 400
    assert client.post(url, json={**base, "kinds": ["cross_asset"]}).status_code == 400
    assert client.post(url, json={**base, "kinds": ["cross_asset"],
                                  "cross_sources": [labels["syn_a"]]}).status_code == 400
    assert client.post(url, json={**base, "cross_sources": ["x@1"] * 5}).status_code == 422
    res = client.post(url, json={**base, "kinds": ["cross_asset"],
                                 "cross_sources": [labels["syn_b"]]})
    assert res.status_code == 202, res.text
    run_id = res.json()["workflow_run_id"]
    engine = app.state.workflows.engine
    w = Worker(engine, None, worker_id="m10-test", reconcile_every_s=0.2)
    for _ in range(900):
        w.tick(block_ms=0)
        w.drain(10)
        if engine.execution(run_id)["status"] in ("completed", "failed", "timed_out"):
            break
        time.sleep(0.05)
    assert engine.execution(run_id)["status"] == "completed", engine.execution(run_id)
    recs = rt.store.records(kind="information_relation", limit=500)
    assert recs and all("xa.SYN_B" in r["payload"]["subject"] for r in recs)


def test_m10_adds_no_route_and_keeps_the_cycle_policy(tmp_path):
    from test_phase14_api import Env

    from app.security.route_policy import POLICY

    # M10 added no route; M12's Idea Lab and provider routes and M13's
    # compute route came later, and so did M20's catalogue, resolver and retirement
    # and M21's physics profile, M23's timeline and microstructure routes,
    # and M24's replay and costs routes, and M27's focus and cross-check routes.
    m12 = [k for k in POLICY if k[1].startswith(("/infinity/ideas", "/infinity/proposals",
                                                "/infinity/suggestions", "/infinity/agents",
                                                "/ai/intelligence", "/infinity/compute",
                                                "/infinity/templates",
                                                "/infinity/strategies",
                                                "/infinity/improvements",
                                                "/observatory", "/quant/feeds",
                                                "/quant/catalogue", "/quant/resolve",
                                                "/infinity/holdouts/{holdout_id}/retire",
                                                "/infinity/physics",
                                                "/intelligence/regimes/timeline",
                                                "/quant/microstructure",
                                                "/quant/replays", "/quant/costs",
                                                "/ai/models/selection",
                                                "/infinity/programs",
                                                "/quant/focus", "/quant/crosscheck",
                                                "/knowledge", "/reasoning"))]
    assert len(POLICY) - len(m12) == 354  # 342 + WP1 (2) + Master Plan v1 (10)
    pol = POLICY[("POST", "/infinity/cycles")]
    assert (pol.auth, pol.permission, pol.mutation) == ("authenticated", "research:write",
                                                        "write")
    env = Env(tmp_path)
    body = {"datasets": ["x@1"], "kinds": ["regime"]}
    assert env.call("POST", f"{V}/cycles", json=body).status_code == 401
    r = env.call("POST", f"{V}/cycles", env.h("observer", idem="obs-m10"), json=body)
    assert r.status_code == 403
    r = env.call("POST", f"{V}/cycles", env.h("researcher", idem="res-m10"),
                 json={**body, "kinds": ["astrology"]})
    assert r.status_code == 422


# ----------------------------------------------------------- PostgreSQL
PG = os.environ.get("THANOS_TEST_POSTGRES_URL")


@pytest.mark.skipif(not PG, reason="THANOS_TEST_POSTGRES_URL not set")
def test_cross_asset_cycle_and_verification_on_postgresql():
    from sqlalchemy import create_engine, text

    assert PG is not None
    eng = create_engine(PG)
    schema = f"m10_{int(time.time() * 1000) % 10**9}"
    with eng.begin() as c:
        c.execute(text(f"CREATE SCHEMA {schema}"))
    url = PG + ("&" if "?" in PG else "?") + f"options=-csearch_path%3D{schema}"
    try:
        store = KnowledgeStore(url)
        assert store.engine.dialect.name == "postgresql"
        a, b = generate_m10("xa_planted_lead", 4000, 10)
        run_cycle(store, [Dataset("a", "v1", a)],
                  CycleConfig(kinds=("cross_asset",), max_questions=3, permutations=99),
                  cross=[Dataset("b", "v1", b)])
        rec = next(r for r in store.records(kind="information_relation", limit=500)
                   if r["payload"]["subject"] == "info:mi:xa.SYN_B.logret->next_ret:lag0")
        assert rec["payload"]["relation"]["feature_spec"]["dataset"] == "b@v1"
        v = Verifier(store, Data(a=a, b=b).load)
        rep = v.run(rec["record_id"], FAST)
        assert store.verify(rep["record_id"])
        assert v.reproduce(rep["record_id"])["verdict"] == "reproduced"
    finally:
        with eng.begin() as c:
            c.execute(text(f"DROP SCHEMA {schema} CASCADE"))
        eng.dispose()


def test_the_reverse_cross_asset_question_is_not_skipped_as_already_tested():
    store = KnowledgeStore("sqlite://")
    a, b = generate_m10("xa_planted_lead", 3000, 11)
    cfg = CycleConfig(kinds=("cross_asset",), max_questions=4, permutations=99)
    run_cycle(store, [Dataset("a", "v1", a)], cfg, cross=[Dataset("b", "v1", b)])
    out = run_cycle(store, [Dataset("b", "v1", b)], cfg, cross=[Dataset("a", "v1", a)])
    assert out["questions_run"] == 4
    assert not [s for s in out["skipped_by_selection"] if s["reason"] == "already tested"]
    again = run_cycle(store, [Dataset("b", "v1", b)], cfg, cross=[Dataset("a", "v1", a)])
    assert again["questions_run"] == 0  # the same direction is not asked twice
