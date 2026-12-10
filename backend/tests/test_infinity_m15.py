"""Infinity M15: strategy invention with Strategy DNA.

A finding becomes candidate strategies only after M9 judged it
robust_under_stress with a direction (next_ret). The candidates are Phase 08
specs with one new condition kind (the frozen equation), so the existing
backtester, validation, adversarial suite, Phase 13 eligibility and paper
causality check run on them unchanged. These tests check the gate, the
frozen and causal signal, the ladder (nothing above adversarial_survived),
the controls, the Phase 13 hand-off (returned, never submitted; synthetic
data is never paper-eligible) and the routes.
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
from research.discovery.store import LivePromotionRefused, ResearchStore
from research.discovery.strategy import (
    StrategyError,
    complexity,
    fingerprint,
    signals,
    validate,
)
from research.infinity import controls as c
from research.infinity import signal as sg
from research.infinity import strategy_dna as sd
from research.infinity import templates as tp
from research.infinity.engine import CycleConfig, Dataset, run_cycle
from research.infinity.holdout import HoldoutRegistry
from research.infinity.verification import Verifier, VerifyConfig

sys.path.insert(0, str(Path(__file__).parent))

V = "/api/v1/infinity"
LOCAL = ("127.0.0.1", 50000)
FAST = VerifyConfig(permutations=49, cv_permutations=49, max_rows=None)
N = 8000
CUT = int(0.8 * N)


def _sig(center: float = 0.0, **over: Any) -> dict[str, Any]:
    spec = tp.spec_of(tp.get("control.p_feedback"), [-0.08])
    out = {"record": "kr_test", "structure_spec": spec, "window": 20, "center": center,
           "target": "next_ret", "version": sg.VERSION}
    return out | over


def _pipeline(store: KnowledgeStore, data: dict[str, Bars], seed: int = 3,
              template: str = "control.p_feedback") -> dict[str, Any]:
    reg = HoldoutRegistry(store)
    for label, bars in data.items():
        ds, ver = label.split("@")
        reg.register(dataset_id=ds, version=ver, bars=bars, holdout_start=int(bars.t[CUT]))
    run_cycle(store, [Dataset(*k.split("@"), b.slice(0, CUT)) for k, b in data.items()],
              CycleConfig(max_questions=12, kinds=("template",), seed=1, templates=(template,),
                          template_null_runs=49, replication_null_runs=49))
    first = next(iter(data))
    rec = next(r for r in store.records(kind="equation", limit=50)
               if r["dataset"] == first
               and (r["payload"].get("template") or {}).get("template") == template)
    return rec


@pytest.fixture(scope="module")
def planted() -> dict[str, Any]:
    a = c.generate_m14("tpl_feedback", N, 3)
    b = c.generate_m14("tpl_feedback", N, 4)
    data = {"syn_a@v1": a, "syn_b@v1": b}
    store = KnowledgeStore("sqlite://")
    rec = _pipeline(store, data)

    def load(d: str, v: str) -> Bars:
        return data[f"{d}@{v}"]

    research = ResearchStore("sqlite://")
    before = sd.invent(store, research, load, rec["record_id"])
    rep = Verifier(store, load).run(rec["record_id"], FAST)
    out = sd.invent(store, research, load, rec["record_id"])
    return {"store": store, "research": research, "load": load, "rec": rec, "rep": rep,
            "out": out, "before": before, "data": data}


# ------------------------------------------------------------- the signal
def test_finding_condition_is_a_phase08_spec_with_frozen_coefficients():
    bars = c.generate_m14("tpl_feedback", 3000, 1)
    sig = _sig()
    spec = validate({"long_when": [{"finding": sig, "op": ">", "value": 0.001}],
                     "exit": {"stop_atr": 1.5, "target_atr": 2.0, "max_bars": 3}})
    assert complexity(spec) == 1 + 1 + 1 + 3
    long_, short = signals(spec, bars)
    assert long_.any() and not short.any()
    # Frozen: the same function on any data, nothing refitted.
    x = sg.values(sig, bars)
    assert np.array_equal(long_, np.nan_to_num(x > 0.001, nan=False).astype(bool))
    # Causal: the value at bar k does not change when later bars exist.
    for k in (500, 1500, 2998):
        assert np.allclose(sg.values(sig, bars.slice(0, k + 1))[k], x[k], equal_nan=True)
    # The rule shape strips numbers: variants of one finding share it, so a
    # failed Phase 13 holdout cannot be retried by changing the threshold.
    from research.trading.eligibility import structure

    other = validate({"long_when": [{"finding": _sig(center=0.5), "op": ">", "value": 0.2}],
                      "exit": {"stop_atr": 1.0, "target_atr": 1.0, "max_bars": 1}})
    assert structure(spec) == structure(other) and fingerprint(spec) != fingerprint(other)


def test_existing_specs_are_unchanged():
    from test_phase13 import package

    rule = package("x@1", "0" * 64)["rule"]
    assert fingerprint(rule) == "f14d46b7655cf1676c5251ec"
    assert complexity(rule) == 7


def test_signal_refuses_what_it_cannot_evaluate():
    bars = c.generate_m14("tpl_feedback", 2000, 1)
    with pytest.raises(sg.SignalError, match="direction"):
        sg.check(_sig(target="next_range"))
    with pytest.raises(sg.SignalError, match="keys"):
        sg.check(_sig() | {"code": "import os"})
    nested = tp.spec_of(tp.get("control.pi_feedback"), [-0.03, -0.006])
    with pytest.raises(sg.SignalError, match="non-nested"):
        sg.check(_sig(structure_spec=nested))
    # A term that names a target (a label) cannot be built from the causal state.
    leaky = {"kind": "sparse", "terms": ["next_ret"], "coefficients": [1.0]}
    with pytest.raises(sg.SignalError, match="cannot be built"):
        sg.raw(_sig(structure_spec=leaky), bars)
    with pytest.raises(StrategyError):
        validate({"long_when": [{"finding": _sig(window=1), "op": ">", "value": 0.0}],
                  "exit": {"stop_atr": 1, "target_atr": 1, "max_bars": 1}})
    with pytest.raises(StrategyError, match="op"):
        validate({"long_when": [{"finding": _sig(), "op": "cross_above", "value": 0.0}],
                  "exit": {"stop_atr": 1, "target_atr": 1, "max_bars": 1}})


# -------------------------------------------------------------- the gate
def _fake(store: KnowledgeStore, kind: str, payload: dict[str, Any]) -> str:
    return store.add(kind=kind, source="infinity.test", dataset="x@1", instrument="X",
                     timeframe="H1", series="synthetic", data_end=1, code_version="t",
                     config={"k": kind, "p": payload}, evidence_grade="experimental",
                     confidence={}, limitations=["test"], title=kind,
                     payload=payload)["record_id"]


def test_gate_refuses_every_finding_m9_did_not_pass_as_a_direction(planted):
    store = KnowledgeStore("sqlite://")
    rel = _fake(store, "information_relation", {"relation": {"target": "next_ret"}})
    mt = _fake(store, "model_test", {"template": {}})
    mag = _fake(store, "equation", {"equation": {"target": "next_range"},
                                    "structure_spec": {"kind": "sparse"}})
    for rid, why in ((rel, "no sign"), (mt, "not verifiable by M9"), (mag, "magnitude")):
        g = sd.gate(store, rid)
        assert not g["eligible"] and any(why in r for r in g["reasons"]), g
        assert any("no M9 verification report" in r for r in g["reasons"])
    with pytest.raises(sd.InventionError):
        sd.gate(store, "kr_missing")
    # Before M9 the planted finding was refused, and the refusal is a record.
    b = planted["before"]["payload"]
    assert b["outcome"] == "refused" and b["reasons"] == [
        "no M9 verification report: verify the finding first"]
    assert planted["before"]["evidence_grade"] == "not_graded"


def test_controls_meet_their_required_outcomes():
    for name in ("dna_random_walk", "dna_magnitude", "dna_costly_edge"):
        out = c.run_m15_scenario(name, seed=5)
        assert out["passed"], out
    rw = c.run_m15_scenario("dna_random_walk", seed=3)
    assert rw["verdict"] != sd.REQUIRED_VERDICT


# ------------------------------------------------------------- the ladder
def test_planted_edge_climbs_the_phase08_ladder_and_stops_there(planted):
    out, research, store = planted["out"], planted["research"], planted["store"]
    assert planted["rep"]["payload"]["verdict"] == "robust_under_stress"
    p = out["payload"]
    assert p["outcome"] == "survivor" and p["survivors"], p["reasons"]
    assert p["trial_count"] == sd.MAX_TRIALS == 36
    assert p["data"]["research_rows"] == CUT  # the Infinity holdout was not read
    assert p["data"]["holdout_cut"] == int(planted["data"]["syn_a@v1"].t[CUT])
    assert p["signal"]["center"] != 0.0 and p["signal"]["record"] == planted["rec"]["record_id"]
    statuses = {t["fingerprint"]: research.status(t["fingerprint"]) for t in p["trials"]
                if t.get("fingerprint")}
    assert set(statuses.values()) <= {"backtested", "validated", "rejected",
                                      "adversarial_survived", "adversarial_broken"}
    for fp in p["survivors"]:
        assert statuses[fp] == "adversarial_survived"
        with pytest.raises(LivePromotionRefused):
            research.promote(fp, "live", "test")
    # Lineage: every trial joins the first trial's strategy id.
    roots = {research.strategy(fp)["strategy_id"] for fp in statuses}
    assert len(roots) == 1
    # Every trial is counted, and the DNA record links to the finding and report.
    ledger = store.trial_summary(dataset="syn_a@v1", family=sd.TRIAL_FAMILY)
    assert ledger
    assert store.verify(out["record_id"])
    assert out["evidence_grade"] == "experimental"  # synthetic: never market evidence
    # Idempotent: the same finding, report and configuration is the same record.
    again = sd.invent(store, research, planted["load"], planted["rec"]["record_id"])
    assert again["record_id"] == out["record_id"] and again["created"] is False


def test_survivor_rule_is_causal_in_the_paper_engine(planted):
    from research.trading.paper import _not_causal

    p = planted["out"]["payload"]
    rule = planted["research"].strategy(p["survivors"][0])["genome"]
    bars = planted["data"]["syn_a@v1"].slice(0, CUT)
    long_, short = signals(rule, bars)
    assert long_.any() or short.any()
    assert _not_causal(rule, bars, long_, short, 1000) is None


def test_package_is_returned_not_submitted_and_synthetic_is_never_paper_eligible(planted):
    from research.trading import contracts
    from research.trading.contracts import validate_package
    from research.trading.eligibility import Eligibility
    from research.trading.store import TradingStore

    store, research, load = planted["store"], planted["research"], planted["load"]
    p = planted["out"]["payload"]
    dna_id = planted["out"]["record_id"]
    pk = sd.package(store, research, load, dna_id, p["survivors"][0], contracts)
    body = pk["package"]
    validate_package(body)
    assert body["provenance"]["discovery_series"] == "synthetic"
    assert body["provenance"]["datasets"][0]["label"] == "syn_a@v1"
    assert body["provenance"]["source_records"] == [
        planted["rec"]["record_id"], planted["rep"]["record_id"], dna_id]
    broken = [t["fingerprint"] for t in p["trials"]
              if t.get("fingerprint") and t["fingerprint"] not in p["survivors"]]
    with pytest.raises(sd.InventionError) as exc:
        sd.package(store, research, load, dna_id, broken[0], contracts)
    assert exc.value.code == "not_a_survivor"
    # Phase 13, unchanged: registering is allowed; a synthetic discovery is
    # rejected for data before any holdout is read.
    trading = TradingStore("sqlite://", create=True)

    def tload(label: str) -> tuple[Bars, list[str] | None]:
        return load(*label.split("@")), None

    elig = Eligibility(trading, research, load=tload, spec_for=lambda s: None,
                       end_of=lambda label: int(load(*label.split("@")).t[-1]),
                       code_version=lambda: "t")
    pkg, created = elig.register(body, "human:test")
    assert created
    res = elig.evaluate(pkg["version"], ["syn_b@v1"], actor="human:test")
    assert res["verdict"] == "data_rejected", res
    assert "synthetic" in " ".join(res["reasons"])
    assert trading.reservations(10) == []


# -------------------------------------------------------------------- API
def _app(tmp_path: Path, **kw: Any) -> Any:
    from app.config.settings import Settings
    from app.main import create_app

    return create_app(Settings(research_data_path=str(tmp_path / "research"),
                               workflow_url=f"sqlite:///{tmp_path / 'wf.db'}",
                               infinity_cycle_seconds=30, **kw))


def test_strategy_routes_are_authenticated_and_policy_counted(tmp_path):
    from test_phase14_api import Env

    from app.security.route_policy import POLICY

    m15 = {k: v for k, v in POLICY.items() if k[1].startswith("/infinity/strategies")}
    assert set(m15) == {("POST", "/infinity/strategies"), ("GET", "/infinity/strategies"),
                        ("GET", "/infinity/strategies/{dna_id}"),
                        ("GET", "/infinity/strategies/{dna_id}/package")}
    post = m15[("POST", "/infinity/strategies")]
    assert (post.auth, post.permission, post.mutation) == ("authenticated", "research:write",
                                                           "compute")
    for k, pol in m15.items():
        if k[0] == "GET":
            assert (pol.auth, pol.permission, pol.mutation) == ("authenticated",
                                                                "research:read", "read")
    assert len(POLICY) >= 373  # M16 adds six; its test holds the exact count
    env = Env(tmp_path, workflow_url=f"sqlite:///{tmp_path / 'wf.db'}")
    for method, path in (("GET", f"{V}/strategies"), ("GET", f"{V}/strategies/kr_x"),
                         ("GET", f"{V}/strategies/kr_x/package?version=abcdef12"),
                         ("POST", f"{V}/strategies")):
        assert env.call(method, path).status_code == 401, path
    r = env.call("POST", f"{V}/strategies", env.h("observer", idem="m15-obs"),
                 json={"record_id": "kr_x"})
    assert r.status_code == 403
    r = env.call("GET", f"{V}/strategies", env.h("observer"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["strategies"] == [] and body["required_verdict"] == "robust_under_stress"
    assert "live trading" in body["never"]


def test_invention_api_refuses_records_and_runs_in_the_worker(tmp_path):
    from fastapi.testclient import TestClient

    from ai.workflows.worker import Worker

    app = _app(tmp_path)
    rt = app.state.infinity
    assert rt.research is not None
    a = c.generate_m14("tpl_feedback", N, 3)
    b = c.generate_m14("tpl_feedback", N, 4)
    va = rt.datasets.save("syn_a", a).version
    vb = rt.datasets.save("syn_b", b).version
    rec = _pipeline(rt.store, {f"syn_a@{va}": a, f"syn_b@{vb}": b})
    client = TestClient(app, client=LOCAL)
    url = f"{V}/strategies"
    assert client.post(url, json={"record_id": rec["record_id"],
                                  "config": {"cost_bps": 500}}).status_code == 422
    assert client.post(url, json={"record_id": "kr_missing"}).status_code == 404
    r = client.post(url, json={"record_id": rec["record_id"]})
    assert r.status_code == 400 and r.json()["error"]["code"] == "invention_refused"
    refused = r.json()["error"]["details"]["dna_id"]
    assert rt.store.get(refused)["payload"]["outcome"] == "refused"
    g = client.get(url, params={"record_id": rec["record_id"]}).json()
    assert g["gate"]["eligible"] is False and g["strategies"][0]["dna_id"] == refused
    Verifier(rt.store, rt.load).run(rec["record_id"], FAST)
    r = client.post(url, json={"record_id": rec["record_id"], "config": {"max_trials": 12}})
    assert r.status_code == 202, r.text
    assert r.json()["gate"]["eligible"] is True
    run_id = r.json()["workflow_run_id"]
    engine = app.state.workflows.engine
    w = Worker(engine, None, worker_id="m15-test", reconcile_every_s=0.2)
    for _ in range(1200):
        w.tick(block_ms=0)
        w.drain(10)
        if engine.execution(run_id)["status"] in ("completed", "failed", "timed_out"):
            break
        time.sleep(0.05)
    ex = engine.execution(run_id)
    assert ex["status"] == "completed", ex
    res = ex["outputs"]["result"]
    assert res["trials"] == 12 and res["outcome"] in ("survivor", "no_survivor")
    d = client.get(f"{url}/{res['dna_id']}").json()
    assert d["verified"] is True and d["summary"]["outcome"] == res["outcome"]
    assert set(d["phase08_status"].values()) <= {
        "backtested", "validated", "rejected", "adversarial_survived", "adversarial_broken"}
    if res["survivors"]:
        pk = client.get(f"{url}/{res['dna_id']}/package",
                        params={"version": res["survivors"][0]})
        assert pk.status_code == 200, pk.text
        assert pk.json()["package"]["schema"] == "thanos.strategy_package/1"
        assert rt.research is not None and app.state.trading.store.packages() == []
    bad = client.get(f"{url}/{res['dna_id']}/package", params={"version": "abcdef1234"})
    assert bad.status_code == 409
    assert client.get(f"{url}/kr_missing").status_code == 404
