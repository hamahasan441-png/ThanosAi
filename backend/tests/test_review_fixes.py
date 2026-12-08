"""Regression tests for defects found in the post-Phase-06 review."""

from __future__ import annotations

import asyncio
from pathlib import Path

import httpcore
import httpx
from fastapi.testclient import TestClient

from ai.agents.engine import AgentModelError, Limits, Orchestrator
from ai.agents.store import RunStore
from ai.core.contracts import AIRequest, ChatMessage
from ai.memory.engine import MemoryEngine, MemoryError
from ai.memory.rag import prepare_rag
from ai.providers.openai_compatible import OpenAICompatibleProvider
from ai.routing.engine import RoutingPreferences, StrategyRouter
from ai.routing.fallback import ProviderCallError
from ai.web.errors import WebError
from ai.web.fetch import _PinnedBackend, fetch_page
from ai.web.github_lookup import lookup_repo
from ai.web.search import BraveSearch, SearchRouter
from app.config.settings import Settings
from app.main import create_app
from app.services.agent_runtime import _RETRYABLE
from app.services.ai_gateway import build_runtime

ROOT = Path(__file__).resolve().parents[2]
PUBLIC = ["93.184.216.34"]


def _public(host: str) -> list[str]:
    return PUBLIC


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)


def _expect(code: str, call) -> WebError | MemoryError:
    try:
        call()
    except (WebError, MemoryError) as exc:
        assert exc.code == code, exc.code
        return exc
    raise AssertionError(f"expected {code}")


# --- deployment -------------------------------------------------------------


def test_docker_image_ships_the_packages_the_api_imports() -> None:
    dockerfile = (ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")
    assert "COPY ai /app/ai" in dockerfile
    assert "COPY research /app/research" in dockerfile


# --- streaming --------------------------------------------------------------


def test_stream_without_provider_is_a_json_error_not_an_empty_200() -> None:
    client = TestClient(create_app(Settings()))
    response = client.post(
        "/api/v1/ai/chat/stream", json={"messages": [{"role": "user", "content": "hi"}]}
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "provider_not_configured"


def test_stream_transport_error_becomes_a_provider_error() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    async def run() -> None:
        client = httpx.AsyncClient(transport=httpx.MockTransport(refuse))
        provider = OpenAICompatibleProvider("x", base_url="https://api.example.com", client=client)
        request = AIRequest(
            model="m", messages=(ChatMessage(role="user", content="hi"),), stream=True
        )
        try:
            async for _chunk in provider.stream(request):
                pass
        except ProviderCallError as exc:
            assert exc.kind == "connection"
        else:
            raise AssertionError("transport error was swallowed")
        await client.aclose()

    asyncio.run(run())


def test_declared_tags_make_reasoning_routing_possible() -> None:
    settings = Settings(
        openai_base_url="https://api.example.com/v1",
        openai_api_key="test-key",
        openai_models="plain,thinker",
        declared_model_tags="thinker=reasoning|coding",
    )
    registry, _providers = build_runtime(settings)
    request = AIRequest(model="", messages=(ChatMessage(role="user", content="q"),), route=True)
    decision = StrategyRouter().select(
        request, registry, RoutingPreferences(strategy="reasoning")
    )
    assert decision.model == "thinker"
    assert dict(decision.rejected)["plain"] == "reasoning tag not declared"


def test_agent_retryable_codes_match_provider_error_kinds() -> None:
    assert {"timeout", "connection", "unavailable", "rate_limit"} <= _RETRYABLE


# --- web --------------------------------------------------------------------


def test_malformed_url_is_a_400_not_a_crash() -> None:
    client = TestClient(create_app(Settings()))
    for url in ("http://[::1", "http://example.com:99999/"):
        response = client.post("/api/v1/web/fetch", json={"url": url})
        assert response.status_code == 400, url
        assert response.json()["error"]["code"] == "bad_url"


def test_robots_request_keeps_the_port_and_errors_are_mapped() -> None:
    seen: list[str] = []

    def pages(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(200, text="<p>ok</p>", headers={"content-type": "text/html"})

    fetch_page("https://example.com:8443/a", client=_client(pages), resolver=_public)
    assert seen[0] == "https://example.com:8443/robots.txt"

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    _expect(
        "fetch_failed",
        lambda: fetch_page("https://example.com/a", client=_client(refuse), resolver=_public),
    )

    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    _expect(
        "fetch_timeout",
        lambda: fetch_page("https://example.com/a", client=_client(slow), resolver=_public),
    )


def test_page_body_is_capped_and_plain_text_is_not_parsed_as_html() -> None:
    def pages(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        if request.url.path == "/big":
            return httpx.Response(
                200, content=b"a" * 1_000_000, headers={"content-type": "text/plain"}
            )
        return httpx.Response(
            200, text="<script>kept</script> text", headers={"content-type": "text/plain"}
        )

    page = fetch_page("https://example.com/plain", client=_client(pages), resolver=_public)
    assert "<script>kept</script>" in str(page["text"])
    big = fetch_page("https://example.com/big", client=_client(pages), resolver=_public)
    assert len(str(big["text"])) <= 8000


def test_pinned_backend_connects_only_to_the_vetted_address() -> None:
    backend = _PinnedBackend({"example.com": "93.184.216.34"})
    calls: list[tuple[str, int]] = []

    class Inner:
        def connect_tcp(self, host, port, **_kwargs):
            calls.append((host, port))
            return "stream"

    backend._inner = Inner()  # type: ignore[assignment]
    assert backend.connect_tcp("example.com", 443) == "stream"
    assert calls == [("93.184.216.34", 443)]
    try:
        backend.connect_tcp("attacker.example", 443)
    except httpcore.ConnectError:
        pass
    else:
        raise AssertionError("unvetted host was connected")


def test_ipv4_mapped_ipv6_private_address_is_refused() -> None:
    _expect(
        "ssrf_blocked",
        lambda: fetch_page("https://example.com/", resolver=lambda h: ["::ffff:127.0.0.1"]),
    )


def test_github_names_cannot_walk_the_api_path() -> None:
    def explode(request: httpx.Request) -> httpx.Response:
        raise AssertionError(request.url)

    for owner, repo in ((".", "."), ("..", ".."), ("a?x=1", "b"), ("a", "b#c"), ("", "b")):
        _expect("bad_repo", lambda o=owner, r=repo: lookup_repo(o, r, _client(explode)))

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    _expect("github_unavailable", lambda: lookup_repo("octo", ".github", _client(refuse)))


def test_search_rate_limit_is_a_window_not_a_lifetime_ban() -> None:
    now = [0.0]

    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"web": {"results": []}})

    router = SearchRouter([BraveSearch("k", _client(answer))], clock=lambda: now[0])
    for index in range(10):
        router.search(f"q{index}", owner_id="ada")
    _expect("rate_limited", lambda: router.search("q-next", owner_id="ada"))
    assert router.search("q1", owner_id="ada")["cached"] is True
    now[0] = 3601.0
    assert router.search("q-next", owner_id="ada")["cached"] is False


def test_search_transport_error_is_a_search_failure() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    router = SearchRouter([BraveSearch("k", _client(refuse))])
    _expect("search_failed", lambda: router.search("gold", owner_id="ada"))


# --- market -----------------------------------------------------------------


def test_unknown_symbol_is_a_400_not_a_500() -> None:
    client = TestClient(create_app(Settings()))
    response = client.get(
        "/api/v1/market/candles", params={"symbol": "BTCUSD", "day": "2024-01-03"}
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "unsupported_symbol"


# --- agents -----------------------------------------------------------------


class _Caller:
    def __init__(self, behaviour: str = "ok") -> None:
        self.behaviour = behaviour

    async def complete(self, *, agent_id: str, strategy: str, messages: list[dict[str, str]]):
        if self.behaviour == "hang":
            await asyncio.sleep(5)
        if self.behaviour == "fail":
            raise AgentModelError("provider_not_configured", "none", retryable=False)
        return {"content": "answer", "model": "m", "provider": "p", "strategy": strategy}


def test_run_store_evicts_finished_runs_instead_of_locking_forever() -> None:
    engine = Orchestrator(RunStore(), _Caller("fail"), Limits())  # type: ignore[arg-type]

    async def run() -> None:
        for index in range(35):
            await engine.start(f"explain item {index}", idempotency_key=f"k{index}")

    asyncio.run(run())
    assert len(engine.store.runs) == 30
    assert "k0" not in engine.store.idempotency
    assert "k34" in engine.store.idempotency


def test_model_timeout_marks_the_task_failed() -> None:
    engine = Orchestrator(RunStore(), _Caller("hang"), Limits())  # type: ignore[arg-type]

    async def run():
        run_ = await engine.start("explain the timeout path")
        return run_

    from ai.agents import planner

    original = planner._task

    def quick(*args, **kwargs):
        task = original(*args, **kwargs)
        task.timeout_seconds = 0.01
        return task

    planner._task = quick
    try:
        run_ = asyncio.run(run())
    finally:
        planner._task = original
    errors = {task.error for task in run_.tasks}
    assert "timeout" in errors
    assert run_.status == "failed"


def test_agent_store_write_is_atomic(tmp_path) -> None:
    path = tmp_path / "agents.json"
    engine = Orchestrator(RunStore(path), _Caller("fail"), Limits())  # type: ignore[arg-type]
    asyncio.run(engine.start("explain persistence"))
    assert path.is_file()
    assert not list(tmp_path.glob("*.tmp"))
    reopened = RunStore(path)
    assert len(reopened.runs) == 1


# --- memory -----------------------------------------------------------------


def _memory(tmp_path) -> MemoryEngine:
    return MemoryEngine(f"sqlite:///{tmp_path / 'memory.db'}")


def test_parent_can_be_deleted_after_its_chunks(tmp_path) -> None:
    engine = _memory(tmp_path)
    created = engine.add(owner_id="ada", kind="episodic", text="sqlite " + ("memory " * 300))
    _expect("source_retained", lambda: engine.delete("ada", created["id"]))
    chunks = [
        row
        for row in engine.list_memories("ada", limit=50)["memories"]
        if row["parent_id"] == created["id"]
    ]
    assert chunks
    for chunk in chunks:
        engine.delete("ada", str(chunk["id"]))
    assert engine.delete("ada", created["id"])["status"] == "deleted"


def test_owner_cap_does_not_count_deleted_rows(tmp_path, monkeypatch) -> None:
    from ai.memory import engine as module

    monkeypatch.setattr(module, "_CAP", 2)
    engine = _memory(tmp_path)
    first = engine.add(owner_id="ada", kind="user", text="first note")
    engine.add(owner_id="ada", kind="user", text="second note")
    _expect("memory_limit", lambda: engine.add(owner_id="ada", kind="user", text="third note"))
    engine.delete("ada", str(first["id"]))
    assert engine.add(owner_id="ada", kind="user", text="third note")["duplicate"] is False


def test_vector_search_respects_project_scope_and_model_spaces(tmp_path) -> None:
    engine = _memory(tmp_path)
    alpha = engine.add(owner_id="ada", kind="project", text="alpha plan", project_id="a")
    beta = engine.add(owner_id="ada", kind="project", text="beta plan", project_id="b")
    engine.add_vector("ada", str(alpha["id"]), model_id="m1", vector=[1.0, 0.0])
    engine.add_vector("ada", str(beta["id"]), model_id="m2", vector=[1.0, 0.0, 0.0])
    found = engine.search(
        owner_id="ada",
        query="zzz",
        project_id="b",
        query_vector=[1.0, 0.0, 0.0],
        vector_model="m2",
    )
    ids = [hit["id"] for hit in found["hits"]]
    assert ids == [beta["id"]]
    found = engine.search(
        owner_id="ada", query="zzz", project_id="b", query_vector=[1.0, 0.0], vector_model="m1"
    )
    assert found["hits"] == []


def test_vectors_go_with_a_deleted_memory(tmp_path) -> None:
    engine = _memory(tmp_path)
    row = engine.add(owner_id="ada", kind="user", text="vector owner")
    engine.add_vector("ada", str(row["id"]), model_id="m1", vector=[1.0, 0.0])
    engine.delete("ada", str(row["id"]))
    found = engine.search(owner_id="ada", query="zzz", query_vector=[1.0, 0.0], vector_model="m1")
    assert found["vector"] == "no_vectors_stored"


def test_expiry_must_be_a_timestamp_and_is_normalized(tmp_path) -> None:
    engine = _memory(tmp_path)
    _expect(
        "bad_expiry",
        lambda: engine.add(owner_id="ada", kind="working", text="scratch", expires_at="tomorrow"),
    )
    row = engine.add(
        owner_id="ada", kind="working", text="scratch", expires_at="2999-01-01T05:00:00+05:00"
    )
    assert row["expires_at"] == "2999-01-01T00:00:00+00:00"


def test_import_reports_rejected_rows_and_keeps_the_rest(tmp_path) -> None:
    engine = _memory(tmp_path)
    result = engine.import_owner(
        "ada",
        [{"text": "kept note"}, {"text": "token sk-" + "ab" * 10}, {"text": ""}],
    )
    assert len(result["ids"]) == 1
    assert [item["code"] for item in result["rejected"]] == ["secret_rejected", "empty_memory"]


def test_rag_honours_trusted_only_and_skips_an_oversized_hit(tmp_path) -> None:
    engine = _memory(tmp_path)
    engine.add(owner_id="ada", kind="semantic", text="gold " + "x" * 300, trust="inferred")
    engine.add(owner_id="ada", kind="semantic", text="gold short", trust="explicit")
    trusted = prepare_rag(engine, owner_id="ada", query="gold", trusted_only=True)
    assert len(trusted["sources"]) == 1
    assert trusted["sources"][0]["trust"] == "explicit"
    small = prepare_rag(engine, owner_id="ada", query="gold", budget_chars=100)
    assert [source["trust"] for source in small["sources"]] == ["explicit"]
