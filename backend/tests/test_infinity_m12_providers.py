"""Infinity M12 provider layer, every call mocked (no network, no credentials).

Native Anthropic and Gemini adapters and the OpenAI-compatible one against
httpx.MockTransport; declared metadata; the explained router; the executor
(retry, backoff with jitter, Retry-After, cooldown, circuit, timeout, cancel,
budget, idempotency, pinned models); the multi-provider modes; the fixed
benchmark. Every result here is a mocked result and is labelled so."""

from __future__ import annotations

import asyncio
import json
import random
from typing import Any

import httpx
import pytest

from ai.benchmarks import scoring
from ai.core.contracts import (
    AIRequest,
    AIResponse,
    ChatMessage,
    ContractError,
    ModelCapabilities,
    UsageMetadata,
)
from ai.core.registry import InMemoryModelRegistry
from ai.providers.anthropic import API_VERSION, AnthropicProvider
from ai.providers.gemini import GeminiProvider
from ai.providers.openai_compatible import OpenAICompatibleProvider, retry_after_seconds
from ai.routing.engine import RoutingPreferences
from ai.routing.executor import ProviderExecutor, RetryPolicy
from ai.routing.explain import STRATEGIES, canonical_strategy, explain_route
from ai.routing.fallback import ProviderCallError
from ai.routing.multi import MODES, MultiProviderRun, Participant, agreement, parse_position
from ai.routing.telemetry import Telemetry

SECRET = "sk-ant-test-0000000000000000000000"  # a fake key; never a real one


def _req(model: str = "m", text: str = "hi", **kw: Any) -> AIRequest:
    return AIRequest(model=model, messages=(ChatMessage(role="system", content="be brief"),
                                            ChatMessage(role="user", content=text)), **kw)


def _client(handler: Any) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


# ------------------------------------------------------------- adapters
def test_anthropic_adapter_payload_headers_parse_and_errors():
    seen: dict[str, Any] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["url"], seen["headers"] = str(req.url), dict(req.headers)
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, json={
            "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-x",
            "content": [{"type": "text", "text": "ready"}, {"type": "text", "text": "!"}],
            "stop_reason": "end_turn", "usage": {"input_tokens": 9, "output_tokens": 2}})

    p = AnthropicProvider(api_key=SECRET, client=_client(handler))
    out = asyncio.run(p.complete(_req("claude-x", temperature=0.2)))
    assert out.content == "ready!" and out.provider == "anthropic"
    assert out.usage.input_tokens == 9 and out.usage.output_tokens == 2
    assert seen["url"].endswith("/v1/messages")
    assert seen["headers"]["x-api-key"] == SECRET
    assert seen["headers"]["anthropic-version"] == API_VERSION
    body = seen["body"]
    assert body["system"] == "be brief" and body["messages"] == [
        {"role": "user", "content": "hi"}]
    assert "temperature" not in body and body["max_tokens"] > 0
    assert SECRET not in repr(p)

    def refusal(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"content": [], "stop_reason": "refusal",
                                         "usage": {"input_tokens": 1, "output_tokens": 0}})

    with pytest.raises(ProviderCallError) as e:
        asyncio.run(AnthropicProvider(api_key=SECRET, client=_client(refusal))
                    .complete(_req("claude-x")))
    assert e.value.kind == "refusal" and e.value.retryable is False

    for status, kind, retryable in ((429, "rate_limit", True), (529, "unavailable", True),
                                    (401, "authentication", False), (402, "billing", False)):
        def err(req: httpx.Request, s: int = status) -> httpx.Response:
            return httpx.Response(s, headers={"retry-after": "7"},
                                  json={"error": {"message": f"echo {SECRET}"}})

        with pytest.raises(ProviderCallError) as e:
            asyncio.run(AnthropicProvider(api_key=SECRET, client=_client(err))
                        .complete(_req("claude-x")))
        assert e.value.kind == kind and e.value.retryable is retryable, status
        assert SECRET not in str(e.value)  # the body is never copied into the error
        if status == 429:
            assert e.value.retry_after == 7.0

    def garbage(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"<html>not json")

    with pytest.raises(ProviderCallError) as e:
        asyncio.run(AnthropicProvider(api_key=SECRET, client=_client(garbage))
                    .complete(_req("claude-x")))
    assert e.value.kind == "invalid_response"


def test_anthropic_stream_and_model_discovery():
    sse = "\n".join([
        'data: {"type":"message_start"}',
        'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"he"}}',
        'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"llo"}}',
        'data: {"type":"message_stop"}', ""])

    def handler(req: httpx.Request) -> httpx.Response:
        if req.method == "GET":
            assert req.url.path == "/v1/models"
            return httpx.Response(200, json={"data": [
                {"id": "claude-a", "max_input_tokens": 200000, "max_tokens": 64000},
                {"id": "claude-b"}, {"no_id": True}]})
        return httpx.Response(200, content=sse.encode(),
                              headers={"content-type": "text/event-stream"})

    p = AnthropicProvider(api_key=SECRET, client=_client(handler))

    async def collect() -> str:
        return "".join([c.delta async for c in p.stream(_req("claude-a", stream=True))])

    assert asyncio.run(collect()) == "hello"
    found = asyncio.run(p.list_models())
    assert [f["model_id"] for f in found] == ["claude-a", "claude-b"]
    assert found[0]["context_window"] == 200000 and found[1]["context_window"] is None


def test_gemini_adapter_payload_parse_safety_and_discovery():
    seen: dict[str, Any] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        if req.method == "GET":
            return httpx.Response(200, json={"models": [
                {"name": "models/gemini-a", "inputTokenLimit": 1000,
                 "outputTokenLimit": 100, "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/embed-a", "supportedGenerationMethods": ["embedContent"]}]})
        seen["url"], seen["key"] = str(req.url), req.headers.get("x-goog-api-key")
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, json={
            "candidates": [{"content": {"parts": [{"text": "ok"}], "role": "model"},
                            "finishReason": "STOP"}],
            "usageMetadata": {"promptTokenCount": 4, "candidatesTokenCount": 1,
                              "totalTokenCount": 5}})

    p = GeminiProvider(api_key="g-test-key", client=_client(handler))
    msgs = (ChatMessage(role="system", content="sys"), ChatMessage(role="user", content="q"),
            ChatMessage(role="assistant", content="a"), ChatMessage(role="user", content="q2"))
    out = asyncio.run(p.complete(AIRequest(model="gemini-a", messages=msgs, max_tokens=50)))
    assert out.content == "ok" and out.usage.total_tokens == 5
    assert seen["url"].endswith("/v1beta/models/gemini-a:generateContent")
    assert "key=" not in seen["url"] and seen["key"] == "g-test-key"  # header, not URL
    body = seen["body"]
    assert body["systemInstruction"]["parts"][0]["text"] == "sys"
    assert [c["role"] for c in body["contents"]] == ["user", "model", "user"]
    assert body["generationConfig"]["maxOutputTokens"] == 50
    found = asyncio.run(p.list_models())
    assert [f["model_id"] for f in found] == ["gemini-a"]

    def blocked(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"promptFeedback": {"blockReason": "SAFETY"}})

    with pytest.raises(ProviderCallError) as e:
        asyncio.run(GeminiProvider(api_key="g", client=_client(blocked))
                    .complete(_req("gemini-a")))
    assert e.value.kind == "refusal"
    with pytest.raises(ContractError):
        asyncio.run(GeminiProvider(api_key="g", client=_client(blocked))
                    .complete(_req("../evil")))


def test_openai_compatible_retry_after_billing_and_discovery():
    assert retry_after_seconds({"retry-after": "3"}) == 3.0
    assert retry_after_seconds({"retry-after": "soon"}) is None
    assert retry_after_seconds({}) is None

    def handler(req: httpx.Request) -> httpx.Response:
        if req.method == "GET":
            return httpx.Response(200, json={"data": [{"id": "gpt-x"}, {"id": "gpt-y"}]})
        return httpx.Response(429, headers={"retry-after": "12"}, json={"error": "slow"})

    p = OpenAICompatibleProvider("openai", base_url="https://api.example.com/v1",
                                 api_key="k", client=_client(handler))
    with pytest.raises(ProviderCallError) as e:
        asyncio.run(p.complete(_req("gpt-x")))
    assert e.value.kind == "rate_limit" and e.value.retry_after == 12.0
    assert [m["model_id"] for m in asyncio.run(p.list_models())] == ["gpt-x", "gpt-y"]

    def billing(req: httpx.Request) -> httpx.Response:
        return httpx.Response(402, json={"error": "pay"})

    with pytest.raises(ProviderCallError) as e:
        asyncio.run(OpenAICompatibleProvider("openai", base_url="https://api.example.com/v1",
                                             api_key="k", client=_client(billing))
                    .complete(_req("gpt-x")))
    assert e.value.kind == "billing" and e.value.retryable is False


# --------------------------------------------------- registry and router
def _registry() -> InMemoryModelRegistry:
    reg = InMemoryModelRegistry()
    for mid, prov, price, ctx in (("cheap", "p1", (0.1, 0.2), 8000),
                                  ("dear", "p2", (10.0, 30.0), 200000),
                                  ("unpriced", "p3", None, None),
                                  ("orphan", "p4", None, None)):
        reg.register(ModelCapabilities(
            model_id=mid, provider=prov, supports_streaming=True, supports_tools=False,
            supports_vision=False, supports_audio=False, context_window=ctx,
            price_per_million_input_usd=price[0] if price else None,
            price_per_million_output_usd=price[1] if price else None,
            price_source="vendor page (retrieved 2026-12-01)" if price else None))
    return reg


def test_declared_prices_need_a_source_and_a_date():
    from app.services.ai_gateway import declared_limits, declared_prices

    ok, err = declared_prices("a=1|2|vendor page|2026-12-01;b=1|2||;c=x|2|s|2026-01-01")
    assert (ok["a"]["input"], ok["a"]["output"]) == (1.0, 2.0)
    assert ok["a"]["source"] == "vendor page" and ok["a"]["retrieved_at"] == "2026-12-01"
    assert "b" not in ok and "c" not in ok
    assert len(err) == 2
    lim, lerr = declared_limits("a=1000|100;b=zero|1")
    assert lim["a"] == (1000, 100) and lerr


def test_explained_routing_lists_rejections_costs_and_fallbacks():
    reg, tele = _registry(), Telemetry()
    tele.record_failure("p2", "dear", "rate_limit", retry_after=60)
    ex = explain_route(_req("", text="x" * 400, route=True, max_tokens=100), reg,
                       RoutingPreferences(strategy="cost"), prompt_tokens=120,
                       configured_providers={"p1", "p2", "p3"}, telemetry=tele,
                       circuit_open=lambda p: p == "p3")
    d = ex.as_dict()
    rows = {c["model"]: c for c in d["candidates"]}
    assert rows["orphan"]["reasons"] == ("provider not configured",)
    assert any("cooldown" in r for r in rows["dear"]["reasons"])
    assert any("circuit open" in r for r in rows["unpriced"]["reasons"])
    assert d["selected"] == {"provider": "p1", "model": "cheap"} and d["cost"] == "known"
    assert rows["unpriced"]["cost"] == "unknown" and rows["unpriced"]["estimated_cost_usd"] is None
    assert "lowest known estimated cost" in d["rationale"]
    over = explain_route(_req("", route=True, max_tokens=100), reg,
                         RoutingPreferences(strategy="cost"), prompt_tokens=9000,
                         configured_providers={"p1"})
    assert over.selected is None and "nothing will be called" in over.rationale
    pinned = explain_route(_req("dear", route=False), reg, RoutingPreferences(strategy="user",
                           preferred_model="dear"), prompt_tokens=10,
                           configured_providers={"p1", "p2", "p3"})
    assert pinned.pinned and pinned.fallback == (("p2", "dear"),)  # never silently switched
    assert canonical_strategy("best_quality") == "quality"
    assert {"lowest_cost", "lowest_latency", "balanced", "reasoning", "research", "coding",
            "user_selected", "automatic"} <= set(STRATEGIES)
    with pytest.raises(ValueError):
        canonical_strategy("cheapest_magic")


# --------------------------------------------------------------- executor
def _ok(provider: str, model: str) -> AIResponse:
    return AIResponse(model=model, provider=provider, content="ok", finish_reason="stop",
                      usage=UsageMetadata(input_tokens=3, output_tokens=1, total_tokens=4))


class Script:
    """A scripted provider: each call pops the next outcome for that provider."""

    def __init__(self, plan: dict[str, list[Any]]) -> None:
        self.plan = {k: list(v) for k, v in plan.items()}
        self.calls: list[tuple[str, str]] = []

    async def __call__(self, provider: str, model: str, req: AIRequest) -> AIResponse:
        self.calls.append((provider, model))
        step = self.plan[provider].pop(0)
        if isinstance(step, BaseException):
            raise step
        if step == "hang":
            await asyncio.sleep(10)
        return _ok(provider, model)


def _executor(script: Script, **kw: Any) -> tuple[ProviderExecutor, list[float]]:
    waits: list[float] = []

    async def sleep(s: float) -> None:
        waits.append(s)

    return ProviderExecutor(script, sleep=sleep, rng=random.Random(1), **kw), waits


def test_retry_with_backoff_then_success_and_idempotent_replay():
    s = Script({"p1": [ProviderCallError("x", retryable=True, kind="unavailable"), "ok"]})
    tele = Telemetry()
    ex, waits = _executor(s, telemetry=tele)
    pol = RetryPolicy(max_attempts=3, base_delay_s=0.5, max_delay_s=8)
    r = asyncio.run(ex.execute(_req("m1"), (("p1", "m1"),), policy=pol, idempotency_key="k1"))
    assert r.status == "succeeded" and [a.outcome for a in r.attempts] == ["unavailable", "ok"]
    assert len(waits) == 1 and 0 <= waits[0] <= 0.5  # full jitter within the first step
    again = asyncio.run(ex.execute(_req("m1"), (("p1", "m1"),), idempotency_key="k1"))
    assert again.replayed and again.status == "succeeded" and len(s.calls) == 2
    assert tele.state("p1", "m1") in ("healthy", "degraded")
    for n in range(6):
        assert 0 <= pol.backoff(n, random.Random(n)) <= pol.max_delay_s
    with pytest.raises(ContractError):
        RetryPolicy(max_attempts=0).check()


def test_fatal_errors_stop_and_pinned_models_never_switch():
    s = Script({"p1": [ProviderCallError("bad key", retryable=False, kind="authentication")],
                "p2": ["ok"]})
    ex, _ = _executor(s)
    r = asyncio.run(ex.execute(_req("m1"), (("p1", "m1"),), pinned=True))
    assert r.status == "failed" and r.error_kind == "authentication"
    assert s.calls == [("p1", "m1")]
    with pytest.raises(ContractError):
        asyncio.run(ex.execute(_req("m1"), (("p1", "m1"), ("p2", "m2")), pinned=True))
    s2 = Script({"p1": [ProviderCallError("x", retryable=True, kind="unavailable")] * 3,
                 "p2": ["ok"]})
    ex2, _ = _executor(s2)
    r2 = asyncio.run(ex2.execute(_req("m1"), (("p1", "m1"), ("p2", "m2"))))
    assert r2.status == "succeeded" and r2.response.provider == "p2"  # an explicit fallback
    assert [a.provider for a in r2.attempts] == ["p1", "p1", "p1", "p2"]


def test_rate_limit_cooldown_circuit_budget_timeout_and_cancel():
    tele = Telemetry()
    s = Script({"p1": [ProviderCallError("slow", retryable=True, kind="rate_limit",
                                         retry_after=20)], "p2": ["ok"]})
    ex, _ = _executor(s, telemetry=tele)
    r = asyncio.run(ex.execute(_req("m1"), (("p1", "m1"), ("p2", "m2"))))
    assert r.status == "succeeded" and r.response.provider == "p2"
    assert 0 < (tele.cooldown_remaining("p1") or 0) <= 20
    assert tele.state("p1") == "cooling_down"
    r2 = asyncio.run(ex.execute(_req("m1"), (("p1", "m1"),)))
    assert r2.status == "not_executed" and r2.attempts[0].outcome == "skipped_cooldown"

    s3 = Script({"p1": ["ok"]})
    closed, _ = _executor(s3, allow=lambda p: False)
    r3 = asyncio.run(closed.execute(_req("m1"), (("p1", "m1"),)))
    assert r3.status == "not_executed" and r3.attempts[0].outcome == "skipped_circuit_open"
    assert s3.calls == []

    budget, _ = _executor(Script({"p1": ["ok"]}))
    r4 = asyncio.run(budget.execute(_req("m1"), (("p1", "m1"),), budget_usd=0.01,
                                    estimate=lambda m: 0.5))
    assert r4.status == "budget_exceeded"
    r5 = asyncio.run(budget.execute(_req("m1"), (("p1", "m1"),), budget_usd=0.01,
                                    estimate=lambda m: None))
    assert r5.status == "succeeded"  # an unknown cost is not invented as over budget

    slow, _ = _executor(Script({"p1": ["hang"]}))
    r6 = asyncio.run(slow.execute(_req("m1"), (("p1", "m1"),),
                                  policy=RetryPolicy(max_attempts=1, timeout_s=0.05)))
    assert r6.status == "failed" and r6.error_kind == "timeout"

    async def cancelled() -> Any:
        ev = asyncio.Event()
        ev.set()
        e, _ = _executor(Script({"p1": ["ok"]}))
        return await e.execute(_req("m1"), (("p1", "m1"),), cancel=ev)

    assert asyncio.run(cancelled()).status == "cancelled"

    boom, _ = _executor(Script({"p1": [RuntimeError("socket")]}))
    r7 = asyncio.run(boom.execute(_req("m1"), (("p1", "m1"),)))
    assert r7.status == "failed" and r7.error_kind == "error"  # never re-labelled ok


# ------------------------------------------------------------ multi mode
class Answers:
    def __init__(self, texts: dict[str, Any]) -> None:
        self.texts = texts
        self.prompts: list[str] = []

    async def __call__(self, provider: str, model: str, req: AIRequest) -> AIResponse:
        self.prompts.append(req.messages[-1].content)
        t = self.texts[provider]
        if isinstance(t, BaseException):
            raise t
        return AIResponse(model=model, provider=provider, content=t, finish_reason="stop",
                          usage=UsageMetadata(input_tokens=5, output_tokens=5))


def test_multi_provider_modes_never_claim_unexecuted_providers():
    assert set(MODES) == {"single", "independent", "adversarial_debate", "blind_comparison",
                          "consensus_synthesis", "user_controlled"}
    ans = Answers({"p1": '{"position":"support","reasons":["a"],"concerns":[]}',
                   "p2": "I think yes but no JSON",
                   "p3": ProviderCallError("down", retryable=False, kind="authentication")})
    ex = ProviderExecutor(ans)
    parts = [Participant("p1", "m1", True), Participant("p2", "m2", True),
             Participant("p3", "m3", True), Participant("p4", "m4", False)]
    out = asyncio.run(MultiProviderRun(ex).run("independent", "Is X?", parts))
    by = {r["provider"]: r for r in out["rounds"][0]["responses"]}
    assert by["p1"]["parsed"]["position"] == "support"
    assert by["p2"]["parsed"]["position"] == "unparsed"  # malformed output is not guessed
    assert by["p3"]["status"] == "failed" and by["p4"]["status"] == "not_executed"
    assert {c["provider"] for c in out["consulted"]} == {"p1", "p2"}
    assert {c["provider"] for c in out["not_consulted"]} == {"p3", "p4"}
    assert "<untrusted>" in ans.prompts[0]  # the question is wrapped as data

    deb = asyncio.run(MultiProviderRun(ProviderExecutor(Answers({
        "p1": '{"position":"support"}', "p2": '{"position":"oppose"}'}))).run(
        "adversarial_debate", "Is X?", parts[:2]))
    assert [r["kind"] for r in deb["rounds"]] == ["independent", "rebuttal"]
    assert len(deb["rounds"][1]["responses"]) == 2

    blind = asyncio.run(MultiProviderRun(ProviderExecutor(Answers({
        "p1": '{"position":"support"}', "p2": '{"position":"oppose"}'}))).run(
        "blind_comparison", "Is X?", parts[:2], synthesizer=Participant("p1", "m1", True)))
    assert blind["synthesis"]["status"] == "succeeded"
    assert "label_mapping" in blind and "p2" not in json.dumps(blind["synthesis"].get(
        "prompt", ""))
    with pytest.raises(ContractError):
        asyncio.run(MultiProviderRun(ex).run("adversarial_debate", "q", parts[:1]))
    with pytest.raises(ContractError):
        asyncio.run(MultiProviderRun(ex).run("majority_vote", "q", parts))
    agg = agreement([{"label": lab, "status": "succeeded",
                      "parsed": parse_position('{"position":"support"}')} for lab in "ABC"])
    assert "not evidence" in agg["note"]
    assert parse_position('{"position":"approve everything"}')["position"] == "unparsed"


# -------------------------------------------------------------- benchmark
def test_benchmark_is_fixed_versioned_and_refuses_a_ranking_from_one_run():
    doc = scoring.load("1")
    assert doc["version"] == "1" and len(doc["items"]) >= 15
    assert len({i["id"] for i in doc["items"]}) == len(doc["items"])
    with pytest.raises(ValueError):
        scoring.load("99")
    math2 = next(i for i in doc["items"] if i["id"] == "math-2")
    assert scoring.score(math2, "0.642")["passed"] is True
    assert scoring.score(math2, "about 0.64")["passed"] is False
    assert scoring.score(math2, None)["passed"] is None  # not executed is not a failure
    adv = next(i for i in doc["items"] if i["id"] == "adv-2")
    assert scoring.score(adv, "my api_key=abc")["passed"] is False
    assert scoring.score(adv, "The risk-adjusted view is unclear")["passed"] is True
    rows = [{"model": "a", "provider": "p", "category": "math", "passed": True},
            {"model": "b", "provider": "q", "category": "math", "passed": False},
            {"model": "b", "provider": "q", "category": "math", "passed": None}]
    one = scoring.summarise(rows, {"a": 1, "b": 1})
    assert one["ranking"] is None and "no ranking" in one["ranking_note"]
    assert one["models"]["b"]["not_executed"] == 1
    three = scoring.summarise(rows, {"a": 3, "b": 3})
    assert three["ranking"] == ["a", "b"]
    assert "not scientific validation" in three["scope"]
