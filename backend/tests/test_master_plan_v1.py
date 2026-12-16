"""Master Plan v1 (THANOS Command) backend tests: WP2/WP3/WP5/WP6/WP7/WP8.

The test bench runs on an injected mock transport, so it never marks a
provider live-tested and never reaches the internet. Android compile, Docker
sandbox and PostgreSQL are not available here and are reported as NOT RUN.
"""

from __future__ import annotations

import math
import time
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

from ai.workflows.worker import Worker
from app.config.settings import Settings
from app.main import create_app
from research.amqi_x.knowledge import KnowledgeStore
from research.discovery.backtest import Costs, metrics, run_backtest
from research.discovery.bars import Bars
from research.discovery.datasets import DatasetStore
from research.infinity import graph as kgraph
from research.infinity import improve_loop as il
from research.quant import report as qr
from research.quant import strategy_ref as sr
from research.quant.providers import default_providers
from research.quant.store import QuantStore
from research.quant.testbench import TestBench

T0 = 1704067200  # 2024-01-01 00:00 UTC
LOCAL = ("127.0.0.1", 50000)
STEPS = {"1m": 60, "5m": 300, "1h": 3600}
STRATEGY = {
    "name": "rsi_band",
    "spec": {
        "long_when": [{"feature": "rsi14", "op": "<", "value": 40}],
        "short_when": [{"feature": "rsi14", "op": ">", "value": 60}],
        "exit": {"stop_atr": 1.5, "target_atr": 2.0, "max_bars": 12},
    },
}
WINDOW = {"from": T0, "to": T0 + 2 * 86400}
RULE = STRATEGY["spec"]


def klines(req: httpx.Request) -> bytes:
    import json

    q = dict(req.url.params)
    a, b = int(q["startTime"]) // 1000, (int(q["endTime"]) + 1) // 1000
    step = STEPS[q["interval"]]
    rows = []
    for t in range(a, b, step):
        k = t // step
        rng = np.random.default_rng(k)
        p = 100 * math.exp(0.002 * math.sin(k / 50))
        o, c = p * (1 + rng.normal(0, 0.001)), p * (1 + rng.normal(0, 0.001))
        h = max(o, c) * (1 + abs(rng.normal(0, 0.0008)))
        lo = min(o, c) * (1 - abs(rng.normal(0, 0.0008)))
        rows.append([
            t * 1000, f"{o:.2f}", f"{h:.2f}", f"{lo:.2f}", f"{c:.2f}",
            f"{1 + rng.random():.3f}", t * 1000 + step * 1000 - 1, "1", 3, "0", "0", "0",
        ])
    return json.dumps(rows).encode()


def _app(tmp_path: Path) -> Any:
    app = create_app(
        Settings(
            research_data_path=str(tmp_path / "research"),
            workflow_url=f"sqlite:///{tmp_path / 'wf.db'}",
        )
    )
    rt = app.state.quant
    rt.acquisitions.client_factory = lambda: httpx.Client(transport=httpx.MockTransport(
        lambda req: httpx.Response(200, content=klines(req))))
    rt.acquisitions.live = False
    rt.acquisitions.sleep = lambda s: None
    intel = getattr(getattr(app.state, "discovery", None), "intelligence", None)
    if intel is not None:
        intel.start = lambda: None
    return app


def _drain(app: Any, done: Any, tries: int = 200) -> None:
    w = Worker(app.state.workflows.engine, None, worker_id="mp1-test", reconcile_every_s=0.2)
    for _ in range(tries):
        w.tick(block_ms=0)
        w.drain(10)
        if done():
            return
        time.sleep(0.05)
    raise AssertionError("work did not finish")


def _focus(client: TestClient) -> None:
    res = client.put("/api/v1/quant/focus",
                     json={"targets": [{"instrument": "BTCUSDT", "timeframe": "M5"}]})
    assert res.status_code == 200, res.text


def _create(client: TestClient, **extra: Any) -> dict[str, Any]:
    body = {"instrument": "BTCUSDT", "timeframe": "M5", "window": WINDOW, **extra}
    res = client.post("/api/v1/quant/tests", json=body)
    assert res.status_code == 202, res.text
    return res.json()


def _wait(client: TestClient, test_id: str) -> dict[str, Any]:
    def done() -> bool:
        return client.get(f"/api/v1/quant/tests/{test_id}").json()["status"] in (
            "completed", "data_partial", "failed", "cancelled")

    _drain(client.app, done)
    return client.get(f"/api/v1/quant/tests/{test_id}").json()


# ------------------------------------------------------------- WP2/WP3 API
def test_test_bench_flow_report_hashes_and_reproduce(tmp_path: Path) -> None:
    app = _app(tmp_path)
    client = TestClient(app, client=LOCAL)
    _focus(client)
    created = _create(client, strategy_ref={"spec": RULE}, origin="human")
    test = _wait(client, created["test"]["test_id"])
    assert test["status"] == "completed", test
    assert test["report_id"]
    rep = client.get(f"/api/v1/quant/tests/{test['test_id']}/report").json()
    assert rep["schema"] == "thanos.test_report.v1"
    assert rep["kind"] == "strategy" and rep["origin"] == "human"
    assert rep["not_live"] is True
    assert rep["verdict"]["label"] == "HISTORICAL ONLY"
    assert rep["verdict"]["ladder_state"] in (None, "unknown")
    assert rep["verdict"]["paper_eligible"] is False
    assert rep["outcome"] in ("completed", "rejected")
    assert rep["costs"]["spread_source"] == "unavailable"
    assert "spread: unavailable" in " ".join(rep["costs"]["labels"])
    assert {"gross_pnl", "net_pnl", "total_commission", "spread_cost", "avg_trade",
            "avg_win", "avg_loss", "max_drawdown_duration_bars",
            "time_in_market"} <= set(rep["performance"]["metrics"])
    assert rep["report_hash"] == qr.report_hash(
        {k: v for k, v in rep.items() if k not in ("report_hash", "test_id", "report_id")}
    )
    # Reproduce replays the same rule on the stored dataset and compares hashes.
    again = client.post(f"/api/v1/quant/tests/{test['test_id']}/reproduce").json()
    assert again["same"] is True
    assert again["deterministic_hash"] == rep["deterministic_hash"]
    # Same fixed request twice gives the same deterministic hash.
    second = _create(client, strategy_ref={"spec": RULE}, origin="human")
    t2 = _wait(client, second["test"]["test_id"])
    rep2 = client.get(f"/api/v1/quant/tests/{t2['test_id']}/report").json()
    assert rep2["deterministic_hash"] == rep["deterministic_hash"]
    assert rep2["report_hash"] != rep["report_hash"] or rep2["created_at"] == rep["created_at"]
    # Report rows are immutable: writing a second report for one test is refused.
    from research.quant.store import QuantStoreError

    with pytest.raises(QuantStoreError):
        app.state.quant.store.add_test_report(
            test_id=t2["test_id"], request_hash="x", report_hash="h" * 64,
            deterministic_hash="d" * 64, instrument="BTCUSDT", timeframe="M5",
            kind="strategy", verdict="HISTORICAL ONLY", outcome="completed",
            origin="human", body={},
        )
    # Trades endpoint pages the stored trades.
    trades = client.get(f"/api/v1/quant/tests/{t2['test_id']}/trades?limit=2").json()
    assert trades["total"] == len(rep2["trades"]) and len(trades["trades"]) <= 2
    # Cmd summary reads stored records only.
    summary = client.get("/api/v1/quant/command/summary").json()
    assert summary["status"] == "configured" and summary["not_live"] is True
    assert summary["counts"]["reports"] >= 2
    assert summary["counts"]["robust"] == 0  # no Phase 13 ladder record exists
    assert summary["reports"] and summary["reports"][0]["verdict"] == "HISTORICAL ONLY"
    # The test report wrote an append-only knowledge record; the identical
    # deterministic hash is idempotent (one record, not a duplicate).
    reports = app.state.infinity.store.records(kind="test_report", limit=20)
    assert len(reports) == 1
    assert reports[0]["payload"]["deterministic_hash"] == rep["deterministic_hash"]
    assert reports[0]["payload"]["origin"] == "human"
    assert reports[0]["payload"]["not_live"] is True


def test_data_only_test_has_no_pnl_and_no_strategy_ref_needs_nothing(tmp_path: Path) -> None:
    app = _app(tmp_path)
    client = TestClient(app, client=LOCAL)
    _focus(client)
    created = _create(client)
    test = _wait(client, created["test"]["test_id"])
    assert test["status"] == "completed", test
    rep = client.get(f"/api/v1/quant/tests/{test['test_id']}/report").json()
    assert rep["kind"] == "data" and rep["outcome"] == "data"
    assert rep["verdict"]["label"] == "HISTORICAL ONLY"
    metrics = rep["performance"]["metrics"]
    assert "net_pnl" not in metrics and "sharpe" not in metrics and metrics["rows"] > 0
    assert rep["risk"]["status"] == "not_run" and rep["trades"] == []
    assert rep["stress"]["status"] == "not_run"


def test_tests_obey_focus_and_refuse_bad_requests(tmp_path: Path) -> None:
    app = _app(tmp_path)
    client = TestClient(app, client=LOCAL)
    res = client.post("/api/v1/quant/tests",
                      json={"instrument": "BTCUSDT", "timeframe": "M5", "window": WINDOW})
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "no_research_focus"
    assert res.json()["error"]["details"]["cta"] == "set_focus"
    _focus(client)
    bad = client.post("/api/v1/quant/tests", json={
        "instrument": "BTCUSDT", "timeframe": "M5", "window": WINDOW,
        "strategy_ref": {"spec": {"name": "bad", "spec": {}}},
    })
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "invalid_strategy"
    outside = client.post("/api/v1/quant/tests", json={
        "instrument": "ETHUSDT", "timeframe": "M5", "window": WINDOW,
    })
    assert outside.status_code == 409
    assert outside.json()["error"]["code"] == "outside_research_focus"


# ------------------------------------------------------------ partial stop
class _PartialAcq:
    def __init__(self) -> None:
        self.resumes = 0

    def create(self, **kw: Any) -> tuple[dict[str, Any], bool]:
        return {"acquisition_id": "qa_partial", "status": "partial"}, True

    def get(self, aid: str) -> dict[str, Any]:
        return {"acquisition_id": aid, "status": "partial", "instrument": "BTCUSDT",
                "timeframe": "M5", "dataset_id": None, "dataset_version": None}

    def step(self, aid: str, budget_s: float = 0.0) -> dict[str, Any]:
        return {"done": True, "status": "partial"}

    def resume(self, aid: str) -> dict[str, Any]:
        self.resumes += 1
        return {"acquisition_id": aid, "status": "partial"}

    def cancel(self, aid: str) -> dict[str, Any]:
        return {"acquisition_id": aid, "status": "cancelled"}


def test_partial_acquisition_resumes_three_times_then_data_partial_no_report(
    tmp_path: Path,
) -> None:
    store = QuantStore(f"sqlite:///{tmp_path / 'q.db'}")
    datasets = DatasetStore(tmp_path / "datasets")
    acq = _PartialAcq()
    bench = TestBench(store, datasets, default_providers(None), acq)  # type: ignore[arg-type]
    out = bench.create({"instrument": "BTCUSDT", "timeframe": "M5", "window": WINDOW})
    tid = out["test"]["test_id"]
    results = []
    for _ in range(5):
        out_step = bench.step(tid)
        results.append(out_step)
        if out_step.get("done"):
            break
    last = results[-1]
    assert last["done"] is True and last["status"] == "data_partial"
    assert last["resume_available"] is True
    assert acq.resumes == 3
    t = bench.get(tid)
    assert t["status"] == "data_partial" and t["report_id"] is None
    assert store.test_report_for_test(tid) is None
    assert store.test_reports() == []


# ------------------------------------------------------------- WP3 metrics
def _bars(n: int = 400) -> Bars:
    t = np.arange(T0, T0 + n * 300, 300, dtype=np.int64)
    close = 100 + 5 * np.sin(np.arange(n) / 12.0)
    return Bars("BTCUSDT", "M5", t, close, close + 0.5, close - 0.5, close,
                np.ones(n), source="mock", series="historical")


def test_report_metrics_extended_and_default_annualisation_kept() -> None:
    bars = _bars()
    res = run_backtest(bars, RULE, costs=Costs(spread=None, slippage=0.0,
                                                          commission_rate=0.0005))
    keys = set(res.metrics)
    assert {"gross_pnl", "net_pnl", "total_commission", "spread_cost", "avg_trade", "avg_win",
            "avg_loss", "max_drawdown_duration_bars", "time_in_market"} <= keys
    assert abs(res.metrics["net_pnl"] - (res.metrics["gross_pnl"] -
                                         res.metrics["total_commission"])) < 1e-6
    assert any("spread" in n for n in res.notes)
    base = metrics(res.trades, res.equity, 10000.0, 300)
    explicit = metrics(res.trades, res.equity, 10000.0, 300, periods_per_year=None)
    assert base == explicit
    # An explicit periods_per_year changes annualised metrics only.
    other = metrics(res.trades, res.equity, 10000.0, 300, periods_per_year=252)
    for k in ("total_return", "max_drawdown", "win_rate", "profit_factor", "trades",
              "avg_trade", "gross_pnl", "net_pnl"):
        assert other[k] == base[k]


def test_report_verdict_reads_ladder_only_and_never_promotes() -> None:
    for state, label in ((None, "HISTORICAL ONLY"), ("research_candidate", "HISTORICAL ONLY"),
                         ("backtest_passed", "HISTORICAL ONLY"),
                         ("paper_eligible", "PAPER ELIGIBLE"),
                         ("paper_testing", "PAPER ELIGIBLE")):
        v = qr.verdict_for(state)
        assert v["label"] == label
        assert v["not_live"] is True
        assert v["paper_eligible"] is (label == "PAPER ELIGIBLE")


# ------------------------------------------------------------- WP5 resolver
def _kadd(store: KnowledgeStore, kind: str, payload: dict[str, Any], parents: Any = None,
          config: Any = None) -> str:
    rec = store.add(
        kind=kind, source="test", dataset="d@v1", instrument="BTCUSDT", timeframe="M5",
        series="historical", data_end=T0, code_version="test", config=config or {"k": kind},
        evidence_grade="not_graded", confidence={}, limitations=["test record"], title=kind,
        payload=payload, parents=parents,
    )
    return rec["record_id"]


def test_strategy_ref_resolves_spec_dna_and_formalized_candidate() -> None:
    out = sr.resolve_strategy_ref({"spec": RULE})
    assert out["fingerprint"] and out["origin"] == "human"

    store = KnowledgeStore("sqlite://")
    _kadd(store, "verification_report",
          {"finding_id": "x", "verdict": "robust_under_adversarial_testing",
           "stages": {"holdout": {"passed": True}}})
    finding = _kadd(store, "model_test", {"verdict": "robust_under_adversarial_testing",
                                          "structure_spec": {"kind": "m22_template"}})
    fp = sr.resolve_strategy_ref({"spec": RULE})["fingerprint"]
    dna = _kadd(store, "strategy_dna", {"survivors": [fp], "finding": finding},
                parents=[(finding, "derived_from")])

    class _Research:
        def strategy(self, version: str) -> dict[str, Any]:
            assert version == fp
            return {"genome": RULE}

    got = sr.resolve_strategy_ref({"dna_id": dna}, knowledge=store, research=_Research())
    assert got["dna_id"] == dna and got["ladder_version"] == fp
    assert got["origin"] == "system"

    with pytest.raises(sr.StrategyRefError) as exc:
        sr.resolve_strategy_ref({"dna_id": "kr_missing"}, knowledge=store,
                                research=_Research())
    assert exc.value.code == "strategy_not_found" and exc.value.status_code == 404

    cand = _kadd(store, "hypothesis_candidate", {"idea_id": "idea_1"})
    with pytest.raises(sr.StrategyRefError) as exc2:
        sr.resolve_strategy_ref({"idea_candidate_id": cand}, knowledge=store)
    assert exc2.value.code == "formalize_first" and exc2.value.status_code == 409

    _kadd(store, "hypothesis",
          {"idea_id": "idea_1", "hypothesis": {"phase08_spec": RULE}},
          parents=[(cand, "derived_from")], config={"hypothesis": "h1"})
    got2 = sr.resolve_strategy_ref({"idea_candidate_id": cand}, knowledge=store)
    assert got2["ref"]["idea_candidate_id"] == cand
    assert got2["spec"] == RULE
    assert got2["origin"] == "human"

    with pytest.raises(sr.StrategyRefError) as exc3:
        sr.resolve_strategy_ref({"spec": RULE, "dna_id": dna})
    assert exc3.value.code == "invalid_strategy"


# ------------------------------------------------------------- WP7 graph
def test_graph_export_filters_order_limit_and_contradictions() -> None:
    store = KnowledgeStore("sqlite://")
    human = _kadd(store, "hypothesis_candidate", {"origin": "human", "idea": {"origin": "human"}},
                  config={"n": 1})
    hyp = _kadd(store, "hypothesis", {"origin": "human"}, parents=[(human, "derived_from")],
                config={"n": 2})
    robust = _kadd(store, "test_report",
                   {"outcome": "completed", "origin": "human", "verdict": "PAPER ELIGIBLE",
                    "not_live": True}, parents=[(hyp, "tests")], config={"n": 3})
    rejected = _kadd(store, "test_report",
                     {"outcome": "rejected", "origin": "system", "verdict": "HISTORICAL ONLY",
                      "outcome_reasons": ["net simulated PnL is not positive"]},
                     parents=[(hyp, "tests")], config={"n": 4})
    _kadd(store, "contradiction", {"earlier": {"record_id": robust},
                                   "later": {"record_id": rejected}},
          config={"earlier": robust, "later": rejected})
    full = kgraph.export_graph(store, limit=10)
    assert [n["id"] for n in full["nodes"]][:2] == [human, hyp]  # oldest first, deterministic
    assert all({"id", "kind", "label", "verdict", "origin"} <= set(n) for n in full["nodes"])
    assert full["contradictions"] and full["counts"]["contradictions"] == 1
    assert any(e["relation"] == "contradicts" for e in full["edges"])
    assert all(n["origin"] in ("human", "system") for n in full["nodes"])
    robust_only = kgraph.export_graph(store, filter="robust", limit=10)
    assert any(n["id"] == robust for n in robust_only["nodes"])
    assert all(n["id"] != rejected for n in robust_only["nodes"])
    assert any(n["kind"] == "contradiction" for n in robust_only["nodes"])
    rejected_only = kgraph.export_graph(store, filter="rejected", limit=10)
    assert any(n["id"] == rejected for n in rejected_only["nodes"])
    assert all(n["id"] != robust for n in rejected_only["nodes"])
    assert any(n["kind"] == "contradiction" for n in rejected_only["nodes"])
    system_only = kgraph.export_graph(store, filter="system", limit=10)
    assert {n["id"] for n in system_only["nodes"] if n["kind"] != "contradiction"} == {rejected}
    user_only = kgraph.export_graph(store, filter="user", limit=10)
    assert {human, hyp} <= {n["id"] for n in user_only["nodes"]}
    assert {n["id"] for n in user_only["nodes"] if n["kind"] != "contradiction"} - {
        human, hyp, robust} == set()
    limited = kgraph.export_graph(store, limit=2)
    assert len(limited["nodes"]) == 2
    with pytest.raises(kgraph.GraphError):
        kgraph.export_graph(store, filter="nope")


def test_graph_and_improve_routes(tmp_path: Path) -> None:
    app = _app(tmp_path)
    client = TestClient(app, client=LOCAL)
    store = app.state.infinity.store
    rejected_test = {"test_id": "qt_x", "report_id": "qr_x",
                     "strategy": {"name": "rsi_band", "fingerprint": "f" * 64}}
    report = {"deterministic_hash": "d" * 64, "report_hash": "r" * 64, "kind": "strategy",
              "instrument": "BTCUSDT", "timeframe": "M5", "origin": "human",
              "outcome": "rejected", "outcome_reasons": ["net simulated PnL is not positive"],
              "verdict": {"label": "HISTORICAL ONLY"}, "not_live": True,
              "data": {"datasets": [{"dataset": "ds@v1"}], "end": T0,
                       "single_source": True},
              "costs": {"spread_source": "unavailable"}, "limitations": ["historical only"],
              "performance": {"metrics": {"trades": 3, "net_pnl": -4.0, "max_drawdown": 0.2,
                                           "sharpe": -0.4, "win_rate": 0.3}},
              "request": {"assumptions": {}}}
    rec = il.record_test_report(store, rejected_test, report)
    assert rec is not None and rec["kind"] == "test_report"
    again = il.record_test_report(store, rejected_test, report)
    assert again is not None and again["record_id"] == rec["record_id"]
    assert len(store.records(kind="test_report", limit=50)) == 1
    if store.negative is not None:
        neg = store.negative.search_negative(limit=10)
        assert neg and neg[0]["kind"] == "test_bench"
    summary = client.get("/api/v1/infinity/improve/summary").json()
    assert summary["applies_patches"] is False and summary["not_live"] is True
    assert summary["failures"] and summary["failures"][0]["reasons"]
    assert summary["eligible_parents"] == []
    assert summary["mutation"]["allowed"] is False
    assert "robust_under_stress" in summary["mutation"]["reason"]
    if store.negative is not None:
        assert summary["negative_knowledge"]
    graph = client.get("/api/v1/infinity/graph?filter=rejected").json()
    assert any(n["kind"] == "test_report" for n in graph["nodes"])
    assert client.get("/api/v1/infinity/graph?filter=bogus").status_code == 400
    # Loopback-only by policy: the route policy carries the rule checked in
    # test_phase14_security (auth mode is disabled in this test harness).
    from app.security.route_policy import POLICY

    for key in (("GET", "/infinity/improve/summary"), ("GET", "/infinity/graph"),
                ("GET", "/quant/command/summary")):
        assert key in POLICY and POLICY[key].auth == "authenticated"


# -------------------------------------------------------------- WP6 focus run
def test_programme_requires_focus_and_focus_run_is_idempotent(tmp_path: Path) -> None:
    app = _app(tmp_path)
    client = TestClient(app, client=LOCAL)
    q = app.state.quant
    feed, _ = q.feeds.create(provider_id="binance", instrument="ETHUSDT", timeframe="M5",
                             backfill_days=1.0, poll_s=900.0, snapshot_every_s=86_400.0,
                             requested_by="test")
    no_focus = client.post("/api/v1/infinity/programs", json={"feed_id": feed["feed_id"]})
    assert no_focus.status_code == 409
    assert no_focus.json()["error"]["code"] == "no_research_focus"
    assert no_focus.json()["error"]["details"]["cta"] == "set_focus"
    no_run = client.post("/api/v1/infinity/focus-run", json={})
    assert no_run.status_code == 409 and no_run.json()["error"]["code"] == "no_research_focus"

    _focus(client)
    res = client.post("/api/v1/infinity/focus-run", json={"window": WINDOW})
    assert res.status_code == 202, res.text
    body = res.json()
    assert body["not_live"] is True and body["research_started"] is False
    item = body["targets"][0]
    assert item["target"]["instrument"] == "BTCUSDT"
    assert item["chosen"] and item["acquisitions"]
    assert item["feed"] and item["feed"]["created"] is True
    assert item["programme"] and item["programme"]["created"] is True
    prog = item["programme"]["programme"]
    assert prog["status"] == "active"
    # Second call reuses the acquisitions, feed and programme (idempotent).
    res2 = client.post("/api/v1/infinity/focus-run", json={"window": WINDOW})
    assert res2.status_code == 202, res2.text
    item2 = res2.json()["targets"][0]
    assert all(a["created"] is False for a in item2["acquisitions"])
    assert item2["feed"]["created"] is False
    assert item2["programme"]["created"] is False
    assert item2["programme"]["programme"]["program_id"] == prog["program_id"]
    progs = app.state.infinity.store.records(kind="research_program", limit=50)
    assert len([p for p in progs if p["payload"]["config"]["feed_id"]
                == item["feed"]["feed_id"]]) == 1
