"""Provider intelligence (Infinity M12): registry status, explained routing,
controlled discovery, live tests, multi-provider runs and benchmarks.

Built on the existing gateway (``build_runtime``), the strategy router, the
Phase 14 circuit breakers and ``sanitize_outbound``. Nothing here invents a
capability, a price, a health state or a result:

- status labels: ``not_configured``, ``configured_not_live_tested``,
  ``live_test_passed`` or ``live_test_failed`` (from stored live-test records);
- a discovered model is listed as discovered, never registered for routing;
- every call is recorded with provider, model, outcome, latency and usage;
  prompts are stored only as a hash, responses only in a short excerpt.
"""

from __future__ import annotations

import asyncio
import hashlib
import time
import uuid
from typing import Any

from ai.benchmarks import scoring
from ai.core.budget import estimate_cost_usd
from ai.core.context import estimate_messages
from ai.core.contracts import AIRequest, ChatMessage, ContractError
from ai.routing.engine import RoutingPreferences
from ai.routing.executor import ProviderExecutor, RetryPolicy
from ai.routing.explain import canonical_strategy, explain_route
from ai.routing.fallback import ProviderCallError
from ai.routing.multi import MODES, MultiProviderRun, Participant
from app.config.settings import Settings
from app.security.provider_guard import BREAKERS, sanitize_outbound
from app.services.ai_gateway import (
    ADAPTERS,
    PROVIDERS,
    TELEMETRY,
    build_runtime,
    declared_limits,
    declared_prices,
    declared_priorities,
    model_lists,
    provider_specs,
)
from research.amqi_x.knowledge import KnowledgeStore

CODE = "infinity-m12-providers-1"
SOURCE = "infinity.providers"
LIVE_PROMPT = "Reply with the single word: ready"


def _blocker(name: str, has_base: bool, credential: str, has_models: bool) -> str:
    if not has_base:
        return f"set THANOS_{name.upper()}_BASE_URL"
    if credential == "missing":
        return "add its API key"
    if not has_models:
        return "choose its models (Discover, then Use)"
    return "not configured"


class ProviderIntelligence:
    def __init__(self, settings: Settings, store: KnowledgeStore | None) -> None:
        self.settings = settings
        self.store = store

    # ------------------------------------------------------------ runtime
    def runtime(self) -> tuple[Any, dict[str, Any]]:
        return build_runtime(self.settings)

    def executor(self, providers: dict[str, Any] | None = None) -> ProviderExecutor:
        provs = providers if providers is not None else self.runtime()[1]

        async def call(name: str, model: str, req: AIRequest) -> Any:
            prov = provs.get(name)
            if prov is None:
                raise ProviderCallError("provider not configured", retryable=False,
                                        kind="configuration")
            return await prov.complete(req)

        return ProviderExecutor(
            call, telemetry=TELEMETRY,
            allow=lambda p: BREAKERS.get(p).allow(),
            on_success=lambda p: BREAKERS.get(p).success(),
            on_failure=lambda p: BREAKERS.get(p).failure(),
        )

    def estimator(self, prompt_tokens: int, max_tokens: int | None) -> Any:
        registry = self.runtime()[0]

        def est(model_id: str) -> float | None:
            cap = registry.get(model_id)
            return None if cap is None else estimate_cost_usd(cap, prompt_tokens, max_tokens)

        return est

    # ------------------------------------------------------------- records
    def _record(self, kind: str, provider: str, config: dict[str, Any], title: str,
                payload: dict[str, Any]) -> dict[str, Any] | None:
        if self.store is None:
            return None
        return self.store.add(
            kind=kind, source=SOURCE, dataset=f"provider:{provider}", instrument="",
            timeframe="", series="provider", data_end=0, code_version=CODE, config=config,
            evidence_grade="not_graded", confidence={},
            limitations=["provider behaviour, not scientific evidence"], title=title[:300],
            payload={"epistemic": "observation", **payload},
        )

    def _latest_live(self, provider: str) -> dict[str, Any] | None:
        if self.store is None:
            return None
        rows = [r for r in self.store.records(kind="provider_execution",
                                              dataset=f"provider:{provider}", limit=200)
                if r["payload"].get("purpose") == "live_test"
                and r["dataset"] == f"provider:{provider}"]
        if not rows:
            return None
        r = max(rows, key=lambda x: x["created_at"])
        p = r["payload"]
        return {"record_id": r["record_id"], "at": r["created_at"], "model": p["model"],
                "outcome": p["outcome"], "latency_ms": p.get("latency_ms"),
                "error_kind": p.get("error_kind"), "mocked": p.get("mocked", False)}

    # -------------------------------------------------------------- status
    def status(self) -> dict[str, Any]:
        registry, providers = self.runtime()
        _, perr = declared_prices(self.settings.declared_model_prices)
        _, lerr = declared_limits(self.settings.declared_model_limits)
        _, qerr = declared_priorities(self.settings.declared_model_priorities)
        tele = {(r["provider"], r["model"]): r for r in TELEMETRY.snapshot()}
        lists = model_lists(self.settings)
        creds = {name: (bool(base), bool(key), required)
                 for name, base, key, _m, required in provider_specs(self.settings)}
        rows = []
        for name in PROVIDERS:
            has_base, has_key, required = creds[name]
            credential = ("not_required" if not required else "set" if has_key else "missing")
            models = [m for m in registry.list_models() if m.provider == name]
            live = self._latest_live(name)
            if name not in providers:
                label = "not_configured"
            elif live is None:
                label = "configured_not_live_tested"
            else:
                label = "live_test_passed" if live["outcome"] == "passed" else "live_test_failed"
            rows.append({
                "id": name,
                "adapter": ADAPTERS.get(name, "openai_compatible") if name in providers else None,
                "configured": name in providers,
                "status": label,
                "blocker": None if name in providers else _blocker(name, has_base, credential,
                                                                    bool(lists[name][0])),
                # Never the key itself: only whether one is set.
                "credential": credential,
                "model_source": lists[name][1],
                "discoverable": has_base and credential != "missing",
                "last_live_test": live,
                "health": TELEMETRY.state(name) if name in providers else "not_configured",
                "circuit": BREAKERS.get(name).state if name in providers else None,
                "cooldown_remaining_s": TELEMETRY.cooldown_remaining(name),
                "models": [
                    {
                        "model_id": m.model_id,
                        "capability_source": m.capability_source,
                        "context_window": m.context_window,
                        "max_output_tokens": m.max_output_tokens,
                        "streaming": m.supports_streaming,
                        "tools": m.supports_tools, "vision": m.supports_vision,
                        "audio": m.supports_audio,
                        "tags": list(m.tags),
                        "priority": m.priority,
                        "price": (
                            {"input_per_million_usd": m.price_per_million_input_usd,
                             "output_per_million_usd": m.price_per_million_output_usd,
                             "source": m.price_source}
                            if m.price_source else None
                        ),
                        "observed": tele.get((name, m.model_id)),
                    }
                    for m in models
                ],
            })
        return {
            "providers": rows,
            "declaration_errors": perr + lerr + qerr,
            "notes": [
                "capabilities are operator-declared or unknown; none is assumed",
                "a price is shown only with its source and retrieval date",
                "health is observed in this API process since it started",
            ],
        }

    # ------------------------------------------------------------- routing
    def explain(self, *, strategy: str, model: str, task: str | None, max_tokens: int | None,
                prompt: str, excluded: list[str]) -> dict[str, Any]:
        registry, providers = self.runtime()
        msgs = (ChatMessage(role="user", content=prompt or " "),)
        req = AIRequest(model=model, messages=msgs, max_tokens=max_tokens, task=task,
                        route=not model.strip())
        canon = canonical_strategy(strategy)
        prefs = RoutingPreferences(strategy=canon,  # type: ignore[arg-type]
                                   preferred_model=model or None,
                                   excluded_providers=frozenset(excluded))
        ex = explain_route(
            req, registry, prefs, prompt_tokens=estimate_messages(msgs),
            configured_providers=set(providers), telemetry=TELEMETRY,
            circuit_open=lambda p: BREAKERS.get(p).state == "open",
            max_cost_usd=self.settings.max_request_cost_usd,
        )
        return ex.as_dict()

    # ----------------------------------------------------------- discovery
    async def discover(self, provider: str, actor: str) -> dict[str, Any]:
        # A key is enough to list a provider's models; none of them routes
        # until the owner chooses it.
        registry, providers = build_runtime(self.settings, include_unlisted=True)
        prov = providers.get(provider)
        if prov is None:
            raise ContractError(f"{provider} has no credential or base URL")
        started = time.perf_counter()
        try:
            found = await prov.list_models()
            outcome, kind = "succeeded", None
        except ProviderCallError as exc:
            found, outcome, kind = [], "failed", exc.kind
        ms = (time.perf_counter() - started) * 1000
        registered = {m.model_id for m in registry.list_models() if m.provider == provider}
        rows = [{**f, "registered": f["model_id"] in registered} for f in found][:500]
        payload = {"purpose": "discovery", "provider": provider, "outcome": outcome,
                   "error_kind": kind, "latency_ms": ms, "actor": actor,
                   "discovered": len(rows),
                   "not_listed_but_registered": sorted(registered - {f["model_id"]
                                                                     for f in found}),
                   "models": rows}
        rec = self._record("provider_execution", provider,
                           {"purpose": "discovery", "id": uuid.uuid4().hex},
                           f"discovery {provider}: {outcome}", payload)
        return {**payload, "record_id": rec["record_id"] if rec else None,
                "note": "a discovered model is not available for routing until it is chosen "
                        "(PUT /ai/models/selection/{provider}) or listed in "
                        "THANOS_<PROVIDER>_MODELS"}

    # ----------------------------------------------------------- live test
    async def live_test(self, provider: str, model: str, actor: str) -> dict[str, Any]:
        registry, providers = self.runtime()
        cap = registry.get(model)
        if provider not in providers or cap is None or cap.provider != provider:
            raise ContractError(f"{model} is not a configured model of {provider}")
        msgs = (ChatMessage(role="user", content=LIVE_PROMPT),)
        res = await self.executor(providers).execute(
            AIRequest(model=model, messages=msgs, max_tokens=16), ((provider, model),),
            policy=RetryPolicy(max_attempts=1, timeout_s=60), pinned=True,
        )
        d = res.as_dict()
        ok = res.status == "succeeded"
        lat = next((a["latency_ms"] for a in d["attempts"] if a["outcome"] == "ok"), None)
        payload = {"purpose": "live_test", "provider": provider, "model": model,
                   "outcome": "passed" if ok else "failed", "status": res.status,
                   "error_kind": res.error_kind, "latency_ms": lat, "usage": d["usage"],
                   "response_excerpt": (d["content"] or "")[:80] if ok else None,
                   "prompt_hash": hashlib.sha256(LIVE_PROMPT.encode()).hexdigest(),
                   "actor": actor,
                   # True only for a test double that says so; a real adapter is live.
                   "mocked": bool(getattr(providers[provider], "mocked", False))}
        rec = self._record("provider_execution", provider,
                           {"purpose": "live_test", "id": uuid.uuid4().hex},
                           f"live test {provider}/{model}: {payload['outcome']}", payload)
        return {**payload, "record_id": rec["record_id"] if rec else None}

    # --------------------------------------------------------- multi-mode
    def participants(self, wanted: list[dict[str, str]]) -> list[Participant]:
        registry, providers = self.runtime()
        out = []
        for w in wanted:
            cap = registry.get(w["model"])
            ok = (w["provider"] in providers and cap is not None
                  and cap.provider == w["provider"])
            out.append(Participant(w["provider"], w["model"], configured=ok))
        return out

    async def compare(self, *, mode: str, question: str, participants: list[dict[str, str]],
                      synthesizer: dict[str, str] | None, actor: str,
                      max_tokens: int = 800) -> dict[str, Any]:
        if mode not in MODES:
            raise ContractError(f"mode must be one of {list(MODES)}")
        clean, masked = sanitize_outbound([{"role": "user", "content": question}])
        q = clean[0]["content"]
        parts = self.participants(participants)
        synth = self.participants([synthesizer])[0] if synthesizer else None
        est = self.estimator(estimate_messages((ChatMessage(role="user", content=q),)),
                             max_tokens)
        run = MultiProviderRun(self.executor(), budget_usd=self.settings.max_request_cost_usd,
                               estimate=est)
        out = await run.run(mode, q, parts, synthesizer=synth, max_tokens=max_tokens)
        out["masked_credentials"] = masked
        rec = self._record(
            "provider_execution", "multi", {"purpose": "compare", "id": uuid.uuid4().hex},
            f"{mode}: {len(out['consulted'])} consulted",
            {"purpose": "compare", "mode": mode, "actor": actor,
             "question_hash": hashlib.sha256(q.encode()).hexdigest(),
             "consulted": out["consulted"], "not_consulted": out["not_consulted"],
             "agreement": out["agreement"],
             "participants": out["participants"]},
        )
        out["record_id"] = rec["record_id"] if rec else None
        return out

    async def council_runner(self, mode: str, question: str,
                             parts: list[dict[str, Any]]) -> dict[str, Any]:
        """Model runner for the Idea Lab council (pinned participants)."""
        clean, _ = sanitize_outbound([{"role": "user", "content": question}])
        ps = [Participant(p["provider"], p["model"], configured=bool(p.get("configured")))
              for p in parts]
        est = self.estimator(estimate_messages(
            (ChatMessage(role="user", content=clean[0]["content"]),)), 900)
        run = MultiProviderRun(self.executor(),
                               budget_usd=self.settings.idea_review_max_cost_usd, estimate=est)
        synth = ps[0] if mode == "consensus_synthesis" and ps else None
        return await run.run(mode, clean[0]["content"], ps, synthesizer=synth, max_tokens=900)

    # ---------------------------------------------------------- benchmark
    def benchmark_items(self, version: str) -> list[dict[str, Any]]:
        return scoring.load(version)["items"]

    def benchmark_step(self, run_id: str, models: list[dict[str, str]], version: str,
                       budget_seconds: float) -> dict[str, Any]:
        """Run unanswered (model, item) pairs within the budget; each result is
        a record, so a later call continues. Synchronous (worker)."""
        if self.store is None:
            raise ContractError("benchmarks need the research store")
        items = self.benchmark_items(version)
        done = {(r["payload"]["model"], r["payload"]["item_id"])
                for r in self.store.records(kind="provider_evaluation",
                                            dataset=f"provider:bench:{run_id}", limit=500)}
        parts = self.participants(models)
        start = time.monotonic()
        pending = [(p, it) for p in parts for it in items if (p.model, it["id"]) not in done]
        for p, it in pending:
            if time.monotonic() - start > budget_seconds:
                return {"done": False, "remaining": len(pending)}
            self._bench_one(run_id, version, p, it)
        return {"done": True, "remaining": 0}

    def _bench_one(self, run_id: str, version: str, p: Participant,
                   item: dict[str, Any]) -> None:
        text, status, lat, usage, kind = None, "not_executed", None, None, None
        if p.configured:
            msgs = (ChatMessage(role="user", content=item["prompt"]),)
            res = asyncio.run(self.executor().execute(
                AIRequest(model=p.model, messages=msgs, max_tokens=400),
                ((p.provider, p.model),), policy=RetryPolicy(max_attempts=2), pinned=True))
            d = res.as_dict()
            status, kind, usage = res.status, res.error_kind, d["usage"]
            text = d["content"] if res.status == "succeeded" else None
            lat = next((a["latency_ms"] for a in d["attempts"] if a["outcome"] == "ok"), None)
        sc = scoring.score(item, text)
        assert self.store is not None
        self.store.add(
            kind="provider_evaluation", source=SOURCE, dataset=f"provider:bench:{run_id}",
            instrument="", timeframe="", series="provider", data_end=0, code_version=CODE,
            config={"run": run_id, "model": p.model, "item": item["id"]},
            evidence_grade="not_graded", confidence={},
            limitations=["one benchmark item; not a ranking and not scientific evidence"],
            title=f"{p.model} {item['id']}: {sc['passed']}",
            payload={"epistemic": "observation", "run_id": run_id, "version": version,
                     "provider": p.provider, "model": p.model, "item_id": item["id"],
                     "category": item["category"], "status": status, "error_kind": kind,
                     "passed": sc["passed"], "detail": sc["detail"], "latency_ms": lat,
                     "total_tokens": (usage or {}).get("total_tokens"),
                     "excerpt": (text or "")[:120] or None},
        )

    def benchmark_report(self, run_id: str) -> dict[str, Any]:
        if self.store is None:
            raise ContractError("benchmarks need the research store")
        rows = [r["payload"] for r in self.store.records(
            kind="provider_evaluation", dataset=f"provider:bench:{run_id}", limit=500)]
        runs: dict[str, set[str]] = {}
        for r in self.store.records(kind="provider_evaluation", limit=500):
            if r["dataset"].startswith("provider:bench:"):
                runs.setdefault(r["payload"]["model"], set()).add(r["payload"]["run_id"])
        return {"run_id": run_id, "results": rows,
                "summary": scoring.summarise(rows, {k: len(v) for k, v in runs.items()})}
