"""Infinity M25: research programmes over a live feed.

The protocol runs on generated calibration series served as feed
snapshots; cycles are injected so a test controls what is found. Nothing
here is market data, and no verdict here is a finding.
"""

from __future__ import annotations

from typing import Any

import pytest
from test_infinity_m9_verification import FAST, Data, _instrument, _relation

from research.amqi_x.knowledge import KnowledgeStore
from research.discovery.bars import Bars
from research.infinity.controls import generate
from research.infinity.holdout import HoldoutRegistry
from research.infinity.program import Hooks, ProgramConfig, ProgramError, Programs
from research.infinity.verification import VerificationError, Verifier, VerifyConfig


class AdmissionRefused(Exception):  # same name as the runtime's quota refusal
    code = "cpu_budget_exhausted"


class Feed:
    """A feed whose snapshots are prefixes of one generated series."""

    def __init__(self, store: KnowledgeStore, n: int = 9000, seed: int = 41,
                 name: str = "SYN_PG") -> None:
        self.store = store
        self.data = Data()
        self.full = _instrument(generate("colored_noise_pos", n, seed), name)
        self.snaps: list[dict[str, Any]] = []
        self.cycles: list[str] = []
        self.find = True
        self.refuse_quota = False
        self.verifier_error: str | None = None

    def snapshot(self, rows: int) -> str:
        version = f"v{len(self.snaps) + 1}"
        self.data.put(f"pg@{version}", self.full.slice(0, rows))
        self.snaps.insert(0, {"dataset_id": "pg", "version": version, "rows": rows})
        return f"pg@{version}"

    def bars(self, label: str) -> Bars:
        return self.data.bars[label]

    def cycle(self, label: str, *, max_questions: int, seed: int,
              kinds: list[str] | None, templates: list[str] | None) -> dict[str, Any]:
        self.cycles.append(label)
        if not self.find:
            return {"cycle_id": f"c{len(self.cycles)}", "results": []}
        b = self.bars(label)
        rid = _relation(self.store, b, label, "logret", lag=len(self.cycles) - 1)
        return {"cycle_id": f"c{len(self.cycles)}",
                "results": [{"record_id": rid, "subject": "info", "method": "mi",
                             "evidence_grade": "experimental"}]}

    def admit(self, principal: str, charge: float) -> None:
        if self.refuse_quota:
            raise AdmissionRefused("24 h CPU budget exhausted")

    def verifier_for(self, record_id: str) -> Any:
        if self.verifier_error:
            raise VerificationError(self.verifier_error)
        return Verifier(self.store, self.data.load)

    def hooks(self) -> Hooks:
        return Hooks(
            feed=lambda fid: {"instrument": self.full.instrument, "timeframe": "H1"},
            snapshots=lambda fid: list(self.snaps),
            load=self.data.load,
            cycle=self.cycle,
            verifier_for=self.verifier_for,
            verify_config=lambda raw: VerifyConfig(**{**FAST.as_dict(), **(raw or {})}),
            admit=self.admit,
            charge_cpu_s=30.0,
        )


def _program(store: KnowledgeStore, feed: Feed, **cfg: Any) -> dict[str, Any]:
    return Programs(store).create(
        ProgramConfig(feed_id="fd_test", **cfg),
        {"instrument": feed.full.instrument, "timeframe": "H1"}, "user:owner")


def _drive(progs: Programs, pid: str, hooks: Hooks, limit: int = 40) -> dict[str, Any]:
    for _ in range(limit):
        out = progs.step(pid, hooks, budget_s=30.0)
        if out["done"]:
            return out
    raise AssertionError("the step never finished")


def test_a_round_preregisters_waits_registers_a_forward_holdout_and_verifies() -> None:
    store = KnowledgeStore("sqlite://")
    feed = Feed(store)
    progs = Programs(store)
    pid = _program(store, feed, holdout_rows=500)["program_id"]
    hooks = feed.hooks()

    assert progs.step(pid, hooks)["action"] == "no_snapshot"
    first = feed.snapshot(6000)
    out = progs.step(pid, hooks)
    assert out["action"] == "preregistered" and out["candidates"] == 1
    prog = out["program"]
    rnd = prog["rounds"][0]
    t = feed.full.t
    assert prog["phase"] == "waiting" and rnd["snapshot"] == first
    assert rnd["research_end"] == int(t[5999]) and rnd["holdout_start"] == int(t[6000])
    cand = rnd["candidates"][0]["record_id"]

    # 300 later bars are not enough; nothing is registered and no cycle runs.
    feed.snapshot(6300)
    out = progs.step(pid, hooks)
    assert out["action"] == "waiting" and (out["bars_after"], out["needed"]) == (300, 500)
    assert HoldoutRegistry(store).list(instrument=feed.full.instrument) == []

    later = feed.snapshot(7000)
    out = _drive(progs, pid, hooks)
    assert out["action"] == "verified"
    rnd = out["program"]["rounds"][0]
    assert rnd["holdout_dataset"] == later and rnd["outcome"] == "verified"
    (v,) = rnd["verdicts"]
    assert v["record_id"] == cand and v["report_id"] and v["holdout"] == "evaluated"
    h = HoldoutRegistry(store).get(rnd["holdout_id"])
    assert h["payload"]["holdout_start"] == int(t[6000]) and h["payload"]["holdout_rows"] == 1000
    assert h["payload"]["budget"] == 1 and h["distinct_configurations"] == 1
    assert h["payload"]["registered_by"] == f"program:{pid}"
    rep = store.get(v["report_id"])
    # The verifier's research stages stayed before the forward holdout.
    assert rep["data_end"] < int(t[6000])
    assert feed.cycles == [first]

    # Until a person retires the holdout, the programme only waits.
    feed.snapshot(7500)
    assert progs.step(pid, hooks)["action"] == "awaiting_retirement"
    assert feed.cycles == [first]
    HoldoutRegistry(store).retire(rnd["holdout_id"], "round reviewed", actor="user:owner")
    out = progs.step(pid, hooks)
    assert out["action"] == "preregistered"
    assert [r["round"] for r in out["program"]["rounds"]] == [1, 2]
    assert out["program"]["rounds"][1]["research_end"] == int(t[7499])
    assert len(feed.cycles) == 2


def test_a_round_without_candidates_closes_and_waits_for_new_bars() -> None:
    store = KnowledgeStore("sqlite://")
    feed = Feed(store)
    feed.find = False
    progs = Programs(store)
    pid = _program(store, feed, max_rounds=2)["program_id"]
    hooks = feed.hooks()
    feed.snapshot(3000)
    out = progs.step(pid, hooks)
    assert out["action"] == "no_candidates"
    assert out["program"]["rounds"][0]["outcome"] == "no_candidates"
    assert out["program"]["phase"] == "research"
    assert progs.step(pid, hooks)["action"] == "waiting_for_new_snapshot"
    assert len(feed.cycles) == 1
    feed.snapshot(3100)
    assert progs.step(pid, hooks)["action"] == "no_candidates"
    # max_rounds reached: the programme stops itself and says why.
    feed.snapshot(3200)
    out = progs.step(pid, hooks)
    assert out["action"] == "max_rounds_reached" and out["program"]["status"] == "stopped"
    assert progs.step(pid, hooks)["action"] == "program_stopped"
    assert len(feed.cycles) == 2


def test_bars_read_by_someone_else_refuse_the_forward_holdout() -> None:
    store = KnowledgeStore("sqlite://")
    feed = Feed(store)
    progs = Programs(store)
    pid = _program(store, feed)["program_id"]
    hooks = feed.hooks()
    feed.snapshot(6000)
    assert progs.step(pid, hooks)["action"] == "preregistered"
    later = feed.snapshot(7000)
    # Another Infinity record reads into the bars the round is waiting for.
    _relation(store, feed.bars(later), later, "range")
    out = progs.step(pid, hooks)
    assert out["action"] == "holdout_refused" and out["code"] == "holdout_contaminated"
    rnd = out["program"]["rounds"][0]
    assert rnd["outcome"] == "holdout_refused" and "contaminated" in rnd["reason"]
    assert HoldoutRegistry(store).list(instrument=feed.full.instrument) == []
    # The round is closed; the next one researches the newest snapshot.
    assert out["program"]["phase"] == "research"


def test_another_active_holdout_or_the_quota_stops_a_round_without_records() -> None:
    store = KnowledgeStore("sqlite://")
    feed = Feed(store)
    progs = Programs(store)
    pid = _program(store, feed)["program_id"]
    hooks = feed.hooks()
    label = feed.snapshot(6000)
    b = feed.bars(label)
    person = HoldoutRegistry(store).register(dataset_id="pg", version="v1", bars=b,
                                             holdout_start=int(b.t[5000]), actor="user:x")
    out = progs.step(pid, hooks)
    assert out["action"] == "blocked_by_holdout" and out["holdouts"] == [person["record_id"]]
    assert progs.events(pid) == [] and feed.cycles == []
    HoldoutRegistry(store).retire(person["record_id"], "replaced in this test", actor="user:x")
    feed.refuse_quota = True
    out = progs.step(pid, hooks)
    assert out["action"] == "quota_refused" and out["code"] == "cpu_budget_exhausted"
    assert progs.events(pid) == [] and feed.cycles == []


def test_pause_resume_stop_and_a_busy_programme() -> None:
    store = KnowledgeStore("sqlite://")
    feed = Feed(store)
    progs = Programs(store)
    pid = _program(store, feed)["program_id"]
    hooks = feed.hooks()
    feed.snapshot(3000)
    assert progs.set_status(pid, "paused", "user:owner")["status"] == "paused"
    assert progs.step(pid, hooks)["action"] == "program_paused"
    assert progs.set_status(pid, "resumed", "user:owner")["status"] == "active"
    from research.infinity import program as pg

    lock = pg._lock(pid)
    lock.acquire()
    try:
        assert progs.step(pid, hooks)["action"] == "busy"
    finally:
        lock.release()
    assert feed.cycles == []
    assert progs.set_status(pid, "stopped", "user:owner", "done")["status"] == "stopped"
    with pytest.raises(ProgramError) as exc:
        progs.set_status(pid, "resumed", "user:owner")
    assert exc.value.code == "program_stopped" and exc.value.status == 409
    events = [e["payload"]["event"] for e in progs.events(pid)]
    assert events == ["paused", "resumed", "stopped"]


def test_round_events_are_written_once_and_the_ledger_charges_each_cycle() -> None:
    store = KnowledgeStore("sqlite://")
    feed = Feed(store)
    progs = Programs(store)
    pid = _program(store, feed)["program_id"]
    hooks = feed.hooks()
    feed.snapshot(6000)
    progs.step(pid, hooks)
    pre = progs.get(pid)["rounds"][0]
    # A second pre-registration of the same round (a concurrent step) is the
    # first record: the candidates cannot be changed after the fact.
    again = progs._event(pid, "preregistered", {"round": 1, "snapshot": "other@v9",
                                                "candidates": []}, key={"round": 1})
    assert again["created"] is False and again["record_id"] == pre["preregistration_id"]
    assert progs.get(pid)["rounds"][0]["candidates"] == pre["candidates"]
    ledger = progs.ledger()
    assert [(e["principal"], e["charge_cpu_s"], e["status"]) for e in ledger] == [
        ("user:owner", 30.0, "completed")]
    # Every programme record stays before the bars a round waits for.
    for e in progs.events(pid):
        assert e["data_end"] <= pre["research_end"]


def test_a_candidate_the_verifier_refuses_is_recorded_as_refused() -> None:
    store = KnowledgeStore("sqlite://")
    feed = Feed(store)
    progs = Programs(store)
    pid = _program(store, feed)["program_id"]
    hooks = feed.hooks()
    feed.snapshot(6000)
    progs.step(pid, hooks)
    feed.snapshot(7000)
    feed.verifier_error = "linear templates are not verified by M22"
    out = _drive(progs, pid, hooks)
    (v,) = out["program"]["rounds"][0]["verdicts"]
    assert v["verdict"] == "refused" and "linear templates" in v["reason"]


@pytest.mark.parametrize("bad, match", [
    ({"kinds": ["cross_asset"]}, "other datasets"),
    ({"candidates": 0}, "candidates"),
    ({"candidates": 6}, "candidates"),
    ({"holdout_rows": 100}, "holdout_rows"),
    ({"max_rounds": 0}, "max_rounds"),
    ({"max_questions": 13}, "max_questions"),
    ({"kinds": ["information", "information"]}, "at most once"),
])
def test_programme_configuration_is_checked(bad: dict[str, Any], match: str) -> None:
    with pytest.raises(ProgramError, match=match):
        ProgramConfig(feed_id="fd_x", **bad).check()
