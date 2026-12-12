"""Infinity M17: the Live Cognition Observatory (snapshot, feed, SSE stream)."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest
from test_phase10 import ECHO, MSG, echo, make, pump, spec, wf

from app.services.observatory import (
    LANES,
    SETTLE_S,
    Cursor,
    Observatory,
    ObservatoryError,
    StreamGate,
    event_lane,
    record_lane,
    sse,
)
from research.amqi_x.knowledge import KINDS, KnowledgeStore

SECRET_VALUE = "Bearer abcdefghijklmnop0123456789"
HOLDOUT_VALUE = 987654.321


def _rec(store: KnowledgeStore, kind: str, title: str, n: int = 0, **payload: Any) -> dict:
    return store.add(kind=kind, source="test", dataset="ds", instrument="BTCUSDT",
                     timeframe="H1", series="synthetic", data_end=0, code_version="t",
                     config={"n": n, "kind": kind}, evidence_grade="not_graded",
                     confidence={}, limitations=["test record"], title=title,
                     payload=payload)


class Later:
    """A clock far enough ahead that every row has settled."""

    def __init__(self, ahead: float = SETTLE_S + 5) -> None:
        self.ahead = ahead

    def __call__(self) -> float:
        return time.time() + self.ahead


@pytest.fixture
def stores(tmp_path: Path) -> tuple[Any, KnowledgeStore]:
    engine = make(tmp_path, spec("test.echo", echo))
    knowledge = KnowledgeStore(f"sqlite:///{tmp_path / 'k.db'}")
    return engine, knowledge


def _run_echo(engine: Any, msg: str = "hi") -> str:
    engine.create_workflow(wf([ECHO], input_schema=MSG), "test")
    run, _ = engine.start("demo", {"msg": msg})
    pump(engine)
    return run["execution_id"] if "execution_id" in run else run["id"]


# --------------------------------------------------------------- unit level
def test_cursor_round_trip_and_refusals() -> None:
    c = Cursor((1.5, "evt_a"), (2.0, 7), (3.25, "kr_b"))
    assert Cursor.decode(c.encode()) == c
    assert Cursor.decode(Cursor().encode()) == Cursor()
    for bad in ("", "x" * 600, "!!!", "bm90IGpzb24",  # "not json"
                Cursor().encode()[:-2] + "zz"):
        with pytest.raises(ObservatoryError) as e:
            Cursor.decode(bad)
        assert e.value.code == "bad_cursor"
    import base64

    for data in ({"e": None}, {"e": ["x", "y"], "t": None, "r": None},
                 {"e": None, "t": [1.0, "s"], "r": None},
                 {"e": None, "t": [True, 1], "r": None}, [1, 2]):
        raw = base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")
        with pytest.raises(ObservatoryError):
            Cursor.decode(raw)


def test_every_kind_and_event_has_a_lane() -> None:
    for kind in KINDS:
        assert record_lane(kind) in LANES
    assert record_lane("agent_contribution") == "agents"
    assert record_lane("debate_round") == "agents"
    assert record_lane("improvement_decision") == "decisions"
    assert record_lane("verification_report") == "evidence"
    assert record_lane("holdout_access") == "evidence"
    assert record_lane("method_run") == "experiments"
    from ai.workflows.events import EVENT_TYPES

    for t in EVENT_TYPES:
        assert event_lane(t) in LANES
    assert event_lane("approval.requested") == "decisions"
    assert event_lane("infinity.verification.finished") == "evidence"
    assert event_lane("infinity.cycle.finished") == "experiments"
    assert event_lane("workflow.completed") == "work"
    # M25: feed snapshots and programme rounds have their own lanes.
    assert event_lane("quant.feed.snapshot") == "data"
    assert event_lane("quant.dataset.registered") == "data"
    assert event_lane("infinity.program.round") == "programs"
    assert record_lane("program_event") == "programs"
    assert record_lane("research_program") == "programs"


def test_sse_frame_shape() -> None:
    frame = sse("observation", {"a": "line1\nline2"}, "cur1")
    assert frame.startswith("id: cur1\nevent: observation\ndata: ")
    assert frame.endswith("\n\n") and frame.count("\n") == 4  # no raw newline in data


def test_feed_backfill_then_tail_in_order_without_repeats(stores) -> None:
    engine, knowledge = stores
    obs = Observatory(engine.store, knowledge.engine, clock=Later())
    _rec(knowledge, "agent_contribution", "skeptic says no", 1)
    run_id = _run_echo(engine)
    first = obs.feed(None, include_workflow=True, backfill=200)
    sources = {i["source"] for i in first["items"]}
    assert sources == {"transition", "record", "event"}
    ats = [i["at"] for i in first["items"]]
    assert ats == sorted(ats)
    assert any(i["ref"].get("execution_id") == run_id for i in first["items"])
    # Nothing new: the head cursor returns nothing.
    assert obs.feed(Cursor.decode(first["cursor"]), include_workflow=True)["items"] == []
    # New activity appears once, in order, and each item's cursor resumes after it.
    _rec(knowledge, "verification_report", "verdict rejected", 2)
    engine.publish_system("system.health.degraded", {"component": "x", "reason": "r"}, "test")
    page = obs.feed(Cursor.decode(first["cursor"]), include_workflow=True)
    titles = [i["title"] for i in page["items"]]
    assert titles == ["verdict rejected", "system.health.degraded"] or \
        sorted(titles) == sorted(["verdict rejected", "system.health.degraded"])
    resumed = obs.feed(Cursor.decode(page["items"][0]["cursor"]), include_workflow=True)
    assert [i["id"] for i in resumed["items"]] == [page["items"][1]["id"]]
    again = obs.feed(Cursor.decode(page["cursor"]), include_workflow=True)
    assert again["items"] == []


def test_feed_pages_by_limit_without_losing_items(stores) -> None:
    engine, knowledge = stores
    obs = Observatory(None, knowledge.engine, clock=Later())
    head = obs.feed(None, include_workflow=True, backfill=0)["cursor"]
    for n in range(7):
        _rec(knowledge, "method_run", f"run {n}", n)
    seen: list[str] = []
    cur = head
    for _ in range(10):
        page = obs.feed(Cursor.decode(cur), include_workflow=True, limit=3)
        seen += [i["title"] for i in page["items"]]
        cur = page["cursor"]
        if not page["items"]:
            break
    assert seen == [f"run {n}" for n in range(7)]


def test_rows_newer_than_the_settle_window_wait(stores) -> None:
    engine, knowledge = stores
    now = {"t": time.time()}
    obs = Observatory(None, knowledge.engine, clock=lambda: now["t"])
    head = obs.feed(None, include_workflow=False, backfill=0)["cursor"]
    _rec(knowledge, "method_run", "fresh", 1)
    assert obs.feed(Cursor.decode(head), include_workflow=False)["items"] == []
    now["t"] += SETTLE_S + 1
    assert [i["title"] for i in obs.feed(Cursor.decode(head),
                                          include_workflow=False)["items"]] == ["fresh"]


def test_payloads_never_leave_and_secrets_are_redacted(stores) -> None:
    engine, knowledge = stores
    obs = Observatory(engine.store, knowledge.engine, clock=Later())
    _rec(knowledge, "holdout_access", "holdout access 1 on kr_x (ok)", 1,
         observations=[HOLDOUT_VALUE], result={"statistic": HOLDOUT_VALUE})
    _rec(knowledge, "agent_contribution", f"note {SECRET_VALUE}", 2, text=SECRET_VALUE)
    engine.publish_system("provider.unavailable",
                          {"component": "anthropic", "reason": f"refused: {SECRET_VALUE}"}, "test")
    out = json.dumps(obs.feed(None, include_workflow=True, backfill=50))
    assert str(HOLDOUT_VALUE) not in out
    assert SECRET_VALUE not in out and "abcdefghijklmnop0123456789" not in out
    assert "holdout access 1" in out and "[redacted]" in out


def test_lanes_filter_and_bad_lane(stores) -> None:
    engine, knowledge = stores
    obs = Observatory(engine.store, knowledge.engine, clock=Later())
    _rec(knowledge, "debate_round", "round 1", 1)
    _rec(knowledge, "equation", "y = a x", 2)
    _run_echo(engine)
    agents = obs.feed(None, include_workflow=True, backfill=100, lanes=["agents"])
    assert [i["title"] for i in agents["items"]] == ["round 1"]
    with pytest.raises(ObservatoryError) as e:
        obs.feed(None, include_workflow=True, lanes=["agents", "gossip"])
    assert e.value.code == "bad_lane"


def test_missing_or_withheld_sources_are_named_not_faked(stores) -> None:
    engine, knowledge = stores
    _run_echo(engine)
    _rec(knowledge, "method_run", "only records", 1)
    no_wf = Observatory(None, knowledge.engine, clock=Later())
    out = no_wf.feed(None, include_workflow=True, backfill=50)
    assert out["sources"] == {"workflows": "not_configured", "knowledge": "ok"}
    assert {i["source"] for i in out["items"]} == {"record"}
    hidden = Observatory(engine.store, knowledge.engine, clock=Later())
    out = hidden.feed(None, include_workflow=False, backfill=50)
    assert out["sources"]["workflows"] == "not_permitted"
    assert {i["source"] for i in out["items"]} == {"record"}
    snap = hidden.snapshot(include_workflow=False)
    assert snap["workers"] == [] and snap["active_runs"] == []
    empty = Observatory(None, None).snapshot(include_workflow=True)
    assert empty["sources"] == {"workflows": "not_configured", "knowledge": "not_configured"}
    assert empty["knowledge"] is None and empty["live_trading"] == "disabled"


def test_a_cursor_from_before_a_source_existed_starts_that_source_at_its_head(stores) -> None:
    engine, knowledge = stores
    _run_echo(engine, "old")
    head = Observatory(None, knowledge.engine, clock=Later()).feed(
        None, include_workflow=True, backfill=0)["cursor"]
    assert Cursor.decode(head).event is None
    both = Observatory(engine.store, knowledge.engine, clock=Later())
    # The old run is history, not news.
    assert both.feed(Cursor.decode(head), include_workflow=True)["items"] == []


def test_snapshot_calls_a_worker_alive_only_on_a_fresh_heartbeat(stores) -> None:
    engine, knowledge = stores
    from ai.workflows.storage import WorkerRow

    engine.register_worker("w-fresh", "host", 1, 2, "sql", "t")
    engine.register_worker("w-stale", "host", 2, 2, "sql", "t")
    with engine.store.tx() as s:
        s.get(WorkerRow, "w-stale").heartbeat_at = time.time() - 120
    _rec(knowledge, "agent_session", "council", 1)
    snap = Observatory(engine.store, knowledge.engine).snapshot(include_workflow=True)
    alive = {w["id"]: w["alive"] for w in snap["workers"]}
    assert alive == {"w-fresh": True, "w-stale": False} and snap["alive_workers"] == 1
    assert snap["knowledge"]["by_lane_last_hour"]["agents"] == 1
    assert snap["knowledge"]["latest_record_age_s"] is not None


def test_snapshot_lists_active_runs(tmp_path: Path) -> None:
    engine = make(tmp_path, spec("test.echo", echo))
    engine.create_workflow(wf([ECHO], input_schema=MSG), "test")
    run, _ = engine.start("demo", {"msg": "x"})
    snap = Observatory(engine.store, None).snapshot(include_workflow=True)
    assert [r["workflow_id"] for r in snap["active_runs"]] == ["demo"]
    pump(engine)
    snap = Observatory(engine.store, None).snapshot(include_workflow=True)
    assert snap["active_runs"] == [] and snap["executions_by_status"] == {"completed": 1}


def test_stream_gate_limits_and_reclaims() -> None:
    t = {"now": 0.0}
    gate = StreamGate(total=3, per_principal=2, stale_s=60, clock=lambda: t["now"])
    a1, a2 = gate.acquire("user:a"), gate.acquire("user:a")
    with pytest.raises(ObservatoryError) as e:
        gate.acquire("user:a")
    assert e.value.code == "stream_limit" and e.value.status == 429
    b1 = gate.acquire("user:b")
    with pytest.raises(ObservatoryError):
        gate.acquire("user:c")  # total
    gate.release(b1)
    gate.release(b1)  # idempotent
    gate.acquire("user:c")
    gate.release(a1)
    assert gate.open() == 2  # a2 and c
    t["now"] = 61.0  # a2 and the others were never released: reclaimed
    assert gate.open() == 0
    del a2


# ---------------------------------------------------------------- API level
def _env(tmp_path: Path) -> Any:
    from test_phase14_api import Env

    return Env(tmp_path, workflow_url=f"sqlite:///{tmp_path / 'wf.db'}",
               observatory_stream_seconds=10)


def _frames(text: str) -> list[tuple[str | None, str, dict]]:
    out = []
    for block in text.split("\n\n"):
        fid, name, data = None, None, None
        for line in block.split("\n"):
            if line.startswith("id: "):
                fid = line[4:]
            elif line.startswith("event: "):
                name = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
        if name:
            out.append((fid, name, data))
    return out


def test_policy_has_three_read_routes_and_the_exact_count() -> None:
    from app.security.route_policy import POLICY

    m17 = {k: v for k, v in POLICY.items() if k[1].startswith("/observatory")}
    assert set(m17) == {("GET", "/observatory/snapshot"), ("GET", "/observatory/feed"),
                        ("GET", "/observatory/stream")}
    assert all((p.auth, p.permission, p.mutation) == ("authenticated", "research:read", "read")
               for p in m17.values())
    assert len(POLICY) >= 382  # M19 adds seven; its test holds the exact count


def test_api_needs_authentication_and_reads_for_an_observer(tmp_path: Path) -> None:
    env = _env(tmp_path)
    for path in ("snapshot", "feed", "stream"):
        assert env.call("GET", f"/api/v1/observatory/{path}").status_code == 401
    r = env.call("GET", "/api/v1/observatory/snapshot", env.h("observer"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["sources"]["workflows"] == "ok" and body["live_trading"] == "disabled"
    assert body["streams_open"] == 0
    f = env.call("GET", "/api/v1/observatory/feed", env.h("observer"))
    assert f.status_code == 200 and "cursor" in f.json()
    bad = env.call("GET", "/api/v1/observatory/feed", env.h("observer"),
                   params={"cursor": "nonsense"})
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "bad_cursor"
    lane = env.call("GET", "/api/v1/observatory/feed", env.h("observer"),
                    params={"lanes": "agents,gossip"})
    assert lane.status_code == 400 and lane.json()["error"]["code"] == "bad_lane"


def test_workflow_items_need_workflow_read(tmp_path: Path) -> None:
    env = _env(tmp_path)
    ids = env.sec.identity
    owner = ids.resolve(env.tokens["owner"])
    tok = ids.issue_service_token(owner, "observatory-reader", ["research:read"], 3600)["token"]
    env.app.state.workflows.engine.publish_system(
        "system.health.degraded", {"component": "x", "reason": "r"}, "test")
    h = {"Authorization": f"Bearer {tok}"}
    snap = env.call("GET", "/api/v1/observatory/snapshot", h).json()
    assert snap["sources"]["workflows"] == "not_permitted" and snap["workers"] == []
    feed = env.call("GET", "/api/v1/observatory/feed", h).json()
    assert all(i["source"] == "record" for i in feed["items"])


def test_stream_sends_hello_items_snapshot_and_end_then_resumes(tmp_path: Path) -> None:
    env = _env(tmp_path)
    store = env.app.state.infinity.store
    _rec(store, "debate_round", "round A", 1)
    _rec(store, "equation", "y = b x", 2)
    time.sleep(SETTLE_S + 0.2)
    url = "/api/v1/observatory/stream"
    with env.client.stream("GET", url, headers=env.h("observer"),
                           params={"max_seconds": 2}) as r:
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        assert r.headers["cache-control"] == "no-store"
        text = "".join(r.iter_text())
    frames = _frames(text)
    names = [n for _, n, _ in frames]
    assert names[0] == "hello" and names[-1] == "end" and "snapshot" in names
    obs = [(fid, d) for fid, n, d in frames if n == "observation"]
    assert [d["title"] for _, d in obs] == ["round A", "y = b x"]
    assert all(fid == d["cursor"] for fid, d in obs)
    end = frames[-1][2]
    assert end["reason"] == "max_duration"
    # The slot was released when the stream ended.
    assert env.call("GET", "/api/v1/observatory/snapshot",
                    env.h("observer")).json()["streams_open"] == 0
    # Resume after the first item with Last-Event-ID: only the second comes.
    _rec(store, "idea_decision", "approved idea", 3)
    time.sleep(SETTLE_S + 0.2)
    with env.client.stream("GET", url, headers={**env.h("observer"),
                                                "Last-Event-ID": obs[0][0]},
                           params={"max_seconds": 1}) as r:
        again = _frames("".join(r.iter_text()))
    assert [d["title"] for _, n, d in again if n == "observation"] == \
        ["y = b x", "approved idea"]


def test_stream_limit_is_429_and_bad_resume_is_400(tmp_path: Path) -> None:
    env = _env(tmp_path)
    url = "/api/v1/observatory/stream"
    with env.client.stream("GET", url, headers=env.h("observer"), params={"max_seconds": 1}) as r:
        "".join(r.iter_text())
    gate = env.app.state.observatory_gate
    who = f"user:{env.ids['observer']}"
    held = [gate.acquire(who), gate.acquire(who)]
    r = env.call("GET", url, env.h("observer"), params={"max_seconds": 1})
    assert r.status_code == 429 and r.json()["error"]["code"] == "stream_limit"
    for s in held:
        gate.release(s)
    r = env.call("GET", url, {**env.h("observer"), "Last-Event-ID": "garbage"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "bad_cursor"
    assert gate.open() == 0


def test_every_backfill_item_resumes_exactly_after_itself(stores) -> None:
    engine, knowledge = stores
    obs = Observatory(engine.store, knowledge.engine, clock=Later())
    for n in range(4):
        _rec(knowledge, "method_run", f"r{n}", n)
        _run_echo(engine, f"m{n}") if n == 0 else engine.start("demo", {"msg": f"m{n}"})
    pump(engine)
    window = obs.feed(None, include_workflow=True, backfill=12)["items"]
    assert len(window) == 12
    ids = [i["id"] for i in window]
    for x, item in enumerate(window):
        rest = obs.feed(Cursor.decode(item["cursor"]), include_workflow=True, limit=200)
        assert [i["id"] for i in rest["items"]] == ids[x + 1:], x


PG = __import__("os").environ.get("THANOS_TEST_POSTGRES_URL")


@pytest.mark.skipif(not PG, reason="THANOS_TEST_POSTGRES_URL not set")
def test_feed_and_snapshot_on_postgresql(tmp_path: Path) -> None:
    from sqlalchemy import create_engine, text

    from ai.workflows.adapters import Capabilities, build_registry
    from ai.workflows.engine import WorkflowEngine
    from ai.workflows.storage import Store

    assert PG is not None
    eng = create_engine(PG)
    schema = f"m17_{int(time.time() * 1000) % 10**9}"
    with eng.begin() as c:
        c.execute(text(f"CREATE SCHEMA {schema}"))
    url = PG + ("&" if "?" in PG else "?") + f"options=-csearch_path%3D{schema}"
    try:
        reg = build_registry(Capabilities())
        reg.register(spec("test.echo", echo))
        engine = WorkflowEngine(Store(url), reg, clock=time.time)
        knowledge = KnowledgeStore(url)
        assert knowledge.engine.dialect.name == "postgresql"
        _rec(knowledge, "debate_round", "pg round", 1)
        _run_echo(engine, "pg")
        obs = Observatory(engine.store, knowledge.engine, clock=Later())
        window = obs.feed(None, include_workflow=True, backfill=50)["items"]
        assert {i["source"] for i in window} == {"event", "transition", "record"}
        ids = [i["id"] for i in window]
        for x, item in enumerate(window):
            rest = obs.feed(Cursor.decode(item["cursor"]), include_workflow=True, limit=200)
            assert [i["id"] for i in rest["items"]] == ids[x + 1:]
        snap = obs.snapshot(include_workflow=True)
        assert snap["executions_by_status"] == {"completed": 1}
        assert snap["knowledge"]["by_lane_last_hour"]["agents"] == 1
    finally:
        with eng.begin() as c:
            c.execute(text(f"DROP SCHEMA {schema} CASCADE"))
