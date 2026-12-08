"""Phase 04 control plane. Model text comes only from the injected caller."""

from __future__ import annotations

import sys

from fastapi.testclient import TestClient

from ai.agents.catalog import AGENTS
from ai.agents.engine import AgentModelError, Limits, Orchestrator
from ai.agents.protocol import ProtocolError, make_message
from ai.agents.store import RunStore
from ai.agents.tools import ToolError, invoke
from ai.ecosystem.registry import RECORDS, Decision
from app.config.settings import Settings
from app.main import create_app


def _reply(content: str, strategy: str = "automatic") -> dict[str, object]:
    return {"content": content, "model": "stub-model", "provider": "stub", "strategy": strategy}


class Scripted:
    def __init__(self, items: list[object]) -> None:
        self.items = list(items)
        self.calls: list[dict[str, object]] = []

    async def complete(
        self,
        *,
        agent_id: str,
        strategy: str,
        messages: list[dict[str, str]],
    ) -> dict[str, object]:
        self.calls.append({"agent_id": agent_id, "strategy": strategy, "messages": messages})
        item = self.items.pop(0)
        if isinstance(item, Exception):
            raise item
        assert isinstance(item, dict)
        return item


def _engine(caller: Scripted, **limits: object) -> Orchestrator:
    return Orchestrator(RunStore(), caller, Limits(**limits))  # type: ignore[arg-type]


def test_catalog_is_definitions_only() -> None:
    assert len(AGENTS) == 25
    assert len({agent.agent_id for agent in AGENTS}) == 25
    assert all(agent.memory_policy == "run_workspace_only" for agent in AGENTS)
    trading = next(agent for agent in AGENTS if agent.agent_id == "trading_risk")
    assert "mt5.orders" in trading.instructions
    assert "mt5.orders" not in trading.allowed_tools
    assert "langgraph" not in sys.modules


def test_ecosystem_still_has_langgraph_uninstalled() -> None:
    row = next(record for record in RECORDS if record.name == "LangGraph")
    assert row.decision is Decision.SELECTED_FOR_LATER_PHASE
    assert row.installed is False


def test_message_payload_is_required() -> None:
    try:
        make_message(
            message_id="m",
            sender="supervisor",
            receiver="analyst",
            task_id="t1",
            message_type="result",
            correlation_id="c",
            payload="  ",
        )
    except ProtocolError as exc:
        assert exc.code == "empty_payload"
    else:
        raise AssertionError("empty payload was accepted")


def test_denied_tools_include_mt5_and_live_trading() -> None:
    for tool_id in ("mt5.orders", "trading.live", "shell.exec", "browser.navigate"):
        try:
            invoke(tool_id, approved=True)
        except ToolError as exc:
            assert exc.code == "tool_denied"
        else:
            raise AssertionError(tool_id)


def test_direct_mode_calls_only_the_supervisor() -> None:
    caller = Scripted([_reply("four")])
    run = _sync(_engine(caller).start("What is 2 + 2?"))
    assert run.mode == "direct"
    assert run.status == "completed"
    assert run.final == "four"
    assert run.consensus == "not_claimed"
    assert [call["agent_id"] for call in caller.calls] == ["supervisor"]


def test_prior_output_stays_untrusted() -> None:
    caller = Scripted([_reply("draft"), _reply("checked")])
    run = _sync(_engine(caller).start("research the note"))
    assert run.mode == "research"
    second = caller.calls[1]["messages"]
    assert isinstance(second, list)
    system = second[0]["content"]
    user = second[1]["content"]
    assert "<untrusted_content>" not in system
    assert "<untrusted_content>draft</untrusted_content>" in user


def test_quant_and_mt5_do_not_call_a_model() -> None:
    caller = Scripted([])
    quant = _sync(_engine(caller).start("Compare XAUUSD liquidity"))
    order = _sync(_engine(caller).start("place an mt5 buy order"))
    assert caller.calls == []
    assert quant.status == "blocked"
    assert quant.tasks[0].error == "dataset_required"
    assert quant.final is None
    assert order.status == "blocked"
    assert order.tasks[0].error == "mt5_orders_denied"


def test_disagreement_is_unresolved_and_agreement_is_not_claimed() -> None:
    different = Scripted([_reply("alpha"), _reply("beta"), _reply("unclear")])
    same = Scripted([_reply("same"), _reply("same"), _reply("same")])
    objective = "independent reading of the note"
    left = _sync(_engine(different).start(objective))
    right = _sync(_engine(same).start(objective))
    assert left.consensus == "unresolved"
    assert right.consensus == "not_claimed"
    assert left.consensus != "agreed"
    assert right.consensus != "agreed"


def test_verification_waits_for_both_independent_tasks() -> None:
    caller = Scripted([_reply("a"), _reply("b"), _reply("c")])
    run = _sync(_engine(caller).start("independent reading"))
    assert [call["agent_id"] for call in caller.calls] == ["analyst", "research", "verification"]
    assert run.tasks[2].depends_on == ("t1", "t2")


def test_retry_reruns_the_dependent_task() -> None:
    class Flaky:
        def __init__(self) -> None:
            self.failed = False
            self.agents: list[str] = []

        async def complete(
            self,
            *,
            agent_id: str,
            strategy: str,
            messages: list[dict[str, str]],
        ) -> dict[str, object]:
            self.agents.append(agent_id)
            if agent_id == "analyst" and not self.failed:
                self.failed = True
                raise AgentModelError("timeout", "slow", retryable=True)
            return _reply(agent_id, strategy)

    caller = Flaky()
    engine = Orchestrator(RunStore(), caller, Limits())
    run = _sync(engine.start("independent reading"))
    assert run.status == "failed"
    assert "verification" not in caller.agents
    retried = _sync(engine.retry(run.run_id))
    assert caller.agents[-1] == "verification"
    assert retried.tasks[0].status == "completed"
    assert retried.tasks[2].status == "completed"


def test_duration_limit_does_not_call_the_model() -> None:
    caller = Scripted([_reply("nope")])
    run = _sync(_engine(caller, max_duration_seconds=0).start("hello"))
    assert caller.calls == []
    assert run.status == "cancelled"
    assert run.tasks[0].error == "duration_exceeded"


def test_approval_cannot_delete_and_is_not_authenticated() -> None:
    caller = Scripted([])
    engine = _engine(caller)
    run = _sync(engine.start("delete the export file"))
    assert run.status == "waiting_approval"
    assert caller.calls == []
    approval_id = run.tasks[0].approval_id
    assert approval_id is not None
    approval = engine.decide(approval_id, "approve", "operator")
    assert approval.approver_authenticated is False
    assert engine.store.runs[run.run_id].tasks[0].error == "tool_not_implemented"
    assert engine.store.runs[run.run_id].final is None


def test_cancel_pending_approval() -> None:
    engine = _engine(Scripted([]))
    run = _sync(engine.start("delete the export file"))
    cancelled = engine.cancel(run.run_id)
    assert cancelled.status == "cancelled"
    assert next(iter(engine.store.approvals.values())).status == "cancelled"


def test_file_store_reloads_a_blocked_run(tmp_path) -> None:
    path = tmp_path / "agents.json"
    engine = Orchestrator(RunStore(path), Scripted([]), Limits())
    run = _sync(engine.start("EURUSD backtest"))
    reloaded = RunStore(path)
    assert reloaded.runs[run.run_id].status == "blocked"
    assert reloaded.runs[run.run_id].tasks[0].error == "dataset_required"


def test_idempotency_does_not_call_twice() -> None:
    caller = Scripted([_reply("once"), _reply("twice")])
    engine = _engine(caller)
    first = _sync(engine.start("hello", idempotency_key="k1"))
    second = _sync(engine.start("hello again", idempotency_key="k1"))
    assert first.run_id == second.run_id
    assert len(caller.calls) == 1


def test_plan_limits() -> None:
    caller = Scripted([])
    try:
        _sync(_engine(caller, max_tasks=1).start("independent reading of this long note"))
    except Exception as exc:
        assert getattr(exc, "code", "") == "task_limit"
    else:
        raise AssertionError("task limit was not enforced")
    try:
        _sync(_engine(caller, max_depth=1).start("fix this bug in the parser"))
    except Exception as exc:
        assert getattr(exc, "code", "") == "depth_limit"
    else:
        raise AssertionError("depth limit was not enforced")


def test_http_run_without_a_provider_fails_closed() -> None:
    client = TestClient(create_app())
    catalog = client.get("/api/v1/agents")
    assert catalog.status_code == 200
    body = catalog.json()
    assert body["count"] == 25
    assert body["langgraph"] == "not_installed"
    assert "instructions" not in body["agents"][0]
    health = client.get("/api/v1/agents/health").json()
    assert health["mt5"] == "reserved_denied"
    assert health["live_trading"] is False
    run = client.post("/api/v1/agents/runs", json={"objective": "What is 2 + 2?"})
    assert run.status_code == 200
    payload = run.json()
    assert payload["status"] == "failed"
    assert payload["final"] is None
    assert payload["tasks"][0]["error"] == "provider_not_configured"
    assert payload["consensus"] != "agreed"
    refused = client.put(
        "/api/v1/agents/trading_risk",
        json={"allowed_tools": ["mt5.orders"], "model_strategy": "coding"},
    )
    assert refused.status_code == 422
    updated = client.put("/api/v1/agents/trading_risk", json={"model_strategy": "coding"})
    assert updated.status_code == 200
    assert updated.json()["permissions_changed"] is False


def test_state_path_setting(tmp_path) -> None:
    settings = Settings(agent_state_path=str(tmp_path / "state.json"))
    app = create_app(settings)
    assert app.state.agents.store.path is not None


def _sync(awaitable):
    import asyncio

    return asyncio.run(awaitable)
