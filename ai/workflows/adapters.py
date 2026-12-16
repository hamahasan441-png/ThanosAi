"""Tasks backed by the existing THANOS engines.

Each adapter calls a capability that already exists (agents, web, memory,
engineering, discovery, chart intelligence) instead of re-implementing it.
Long jobs return ``Pending`` with the engine's own job id and are polled.
Failures are raised as ``TaskError`` with a category; nothing here returns
a success it did not observe.

Boundaries:
- No task places orders, changes broker settings, runs shell commands,
  executes code, writes source files, commits, pushes or edits security
  policy. The registry refuses those permissions outright.
- Engineering tasks are read-only (debug analysis and review previews).
- ``memory.add`` requires an approval for every run.
- Cancelling a workflow does not cancel a Phase 08/09 job a step already
  started; its id stays on the step so an operator can cancel it there.
- Phase 11 quant tasks do their work inside the step call in bounded
  batches (``Pending`` between batches). Cancelling the workflow stops the
  batches; the acquisition or run record stays ``running`` until it is
  cancelled through the quant API, which the next batch (or the API itself,
  for a record not yet started) turns into ``cancelled``.
"""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from ai.workflows.context import ExecutionContext
from ai.workflows.contracts import FieldSpec
from ai.workflows.registry import Completed, Pending, TaskError, TaskRegistry, TaskSpec

_TEXT = 8_000


def _f(kind: str, required: bool = True, **kw: Any) -> FieldSpec:
    return FieldSpec(type=kind, required=required, **kw)  # type: ignore[arg-type]


def _clip(text: Any, limit: int = _TEXT) -> str | None:
    if text is None:
        return None
    text = str(text)
    return text if len(text) <= limit else text[:limit] + " [truncated]"


def _code_category(code: str) -> str:
    code = code.lower()
    if "not_configured" in code or "no_provider" in code:
        return "not_configured"
    if "rate" in code:
        return "rate_limit"
    if "timeout" in code:
        return "timeout"
    if "connect" in code or "unavailable" in code or "upstream" in code:
        return "unavailable"
    return "rejected"


@dataclass
class Capabilities:
    """What this process can reach. ``None`` means not configured."""

    agents: Any | None = None  # ai.agents.engine.Orchestrator (in-memory store)
    web: Any | None = None  # ai.web.research.ResearchStore (in-memory)
    fetch: Callable[[str], dict[str, Any]] | None = None  # ai.web.fetch.fetch_page
    memory: Any | None = None  # ai.memory.engine.MemoryEngine
    engineering: Callable[[], Any] | None = None  # fresh read-only EngineeringEngine
    discovery: Any | None = None  # app DiscoveryRuntime (engine, store, intelligence)
    quant: Any | None = None  # app QuantRuntime (acquisitions, experiments)
    amqi: Any | None = None  # app AmqiRuntime (knowledge store, programs)
    trading: Any | None = None  # app TradingRuntime (paper accounts; no broker access)
    infinity: Any | None = None  # app InfinityRuntime (discovery cycles; no provider)


# ----------------------------------------------------------------- core
def _map(ctx: ExecutionContext, inputs: dict[str, Any]) -> Completed:
    return Completed(dict(inputs["fields"]))


# --------------------------------------------------------------- agents
def _agents_run(caps: Capabilities) -> Callable[..., Completed]:
    def run(ctx: ExecutionContext, inputs: dict[str, Any]) -> Completed:
        assert caps.agents is not None
        from ai.agents.engine import OrchestratorError

        try:
            run = asyncio.run(
                caps.agents.start(inputs["objective"], idempotency_key=f"wf:{ctx.idempotency_key}")
            )
        except OrchestratorError as exc:
            category = "rate_limit" if exc.status_code == 429 else "rejected"
            raise TaskError(category, str(exc), code=exc.code) from exc
        failed = [t for t in run.tasks if t.status == "failed"]
        if run.status == "waiting_approval":
            raise TaskError(
                "rejected",
                "the agent run asked for its own approval; agent approvals are decided in the "
                "agents API, not inside a workflow",
                code="agent_approval_required",
            )
        events: list[tuple[str, dict[str, Any]]] = [
            ("agent.task.completed", {"run_id": run.run_id, "status": run.status})
        ]
        providers = {str(t.error) for t in failed if t.error}
        if any("not_configured" in p or "unavailable" in p for p in providers):
            events.append(
                (
                    "provider.unavailable",
                    {"component": "ai_gateway", "reason": sorted(providers)[0][:200]},
                )
            )
        if run.status != "completed":
            raise TaskError(
                "agent_failed",
                f"agent run {run.run_id} ended {run.status}"
                + (f": {sorted(providers)[0][:300]}" if providers else ""),
                details={"run_id": run.run_id},
            )
        return Completed(
            {
                "run_id": run.run_id,
                "status": run.status,
                "mode": run.mode,
                "final": _clip(run.final),
                "consensus": run.consensus,
                "tasks": len(run.tasks),
            },
            tuple(events),
        )

    return run


# ------------------------------------------------------------------ web
def _web_search(caps: Capabilities) -> Callable[..., Completed]:
    def run(ctx: ExecutionContext, inputs: dict[str, Any]) -> Completed:
        assert caps.web is not None
        from ai.web.errors import WebError

        try:
            record = caps.web.start("workflows", inputs["objective"], inputs.get("mode", "quick"))
        except WebError as exc:
            raise TaskError(_code_category(exc.code), str(exc), code=exc.code) from exc
        if record["status"] == "blocked":
            gaps = [str(g) for g in record.get("gaps", [])]
            code = gaps[0] if gaps else "blocked"
            raise TaskError(_code_category(code), f"web search blocked: {code}", code=code)
        hits = [
            {k: _clip(h.get(k), 500) for k in ("title", "url", "snippet")}
            for h in record.get("hits", [])[:10]
            if isinstance(h, dict)
        ]
        return Completed(
            {
                "research_id": record["id"],
                "status": record["status"],
                "queries": record.get("queries", []),
                "hits": hits,
                "gaps": record.get("gaps", []),
            }
        )

    return run


def _web_fetch(caps: Capabilities) -> Callable[..., Completed]:
    def run(ctx: ExecutionContext, inputs: dict[str, Any]) -> Completed:
        assert caps.fetch is not None
        from ai.web.errors import WebError

        try:
            page = caps.fetch(inputs["url"])
        except WebError as exc:
            raise TaskError(_code_category(exc.code), str(exc), code=exc.code) from exc
        text = str(page.get("text") or "")
        return Completed(
            {
                "url": page.get("url"),
                "host": page.get("host"),
                "title": _clip(page.get("title"), 300),
                "text": _clip(text, 20_000),
                "sha256": hashlib.sha256(text.encode()).hexdigest(),
                "trust": page.get("trust", "external"),
                "verification": page.get("verification", "untested"),
            }
        )

    return run


# --------------------------------------------------------------- memory
def _memory_error(exc: Exception) -> TaskError:
    code = getattr(exc, "code", "memory_error")
    return TaskError("rejected", str(exc), code=code)


def _memory_search(caps: Capabilities) -> Callable[..., Completed]:
    def run(ctx: ExecutionContext, inputs: dict[str, Any]) -> Completed:
        assert caps.memory is not None
        from ai.memory.engine import MemoryError

        try:
            found = caps.memory.search(
                owner_id=inputs["owner_id"],
                query=inputs["query"],
                project_id=inputs.get("project_id"),
                limit=inputs.get("limit", 5),
            )
        except MemoryError as exc:
            raise _memory_error(exc) from exc
        hits = []
        for h in found.get("hits", found.get("results", []))[:20]:
            if isinstance(h, dict):
                hits.append(
                    {
                        "id": h.get("id"),
                        "kind": h.get("kind"),
                        "text": _clip(h.get("text"), 1000),
                        "score": h.get("score"),
                        "trust": h.get("trust"),
                    }
                )
        return Completed({"count": len(hits), "hits": hits})

    return run


def _memory_add(caps: Capabilities) -> Callable[..., Completed]:
    def run(ctx: ExecutionContext, inputs: dict[str, Any]) -> Completed:
        assert caps.memory is not None
        from ai.memory.engine import MemoryError

        try:
            item = caps.memory.add(
                owner_id=inputs["owner_id"],
                kind=inputs.get("kind", "semantic"),
                text=inputs["text"],
                trust="agent",
                project_id=inputs.get("project_id"),
                tags=f"workflow:{ctx.workflow_id}",
            )
        except MemoryError as exc:
            raise _memory_error(exc) from exc
        return Completed({"memory_id": item.get("id"), "status": "stored"})

    return run


# ---------------------------------------------------------- engineering
def _eng_error(exc: Exception) -> TaskError:
    code = getattr(exc, "code", "engineering_error")
    return TaskError("rejected", str(exc), code=code)


def _eng_debug(caps: Capabilities) -> Callable[..., Completed]:
    def run(ctx: ExecutionContext, inputs: dict[str, Any]) -> Completed:
        assert caps.engineering is not None
        from ai.engineering.engine import EngineeringError

        try:
            out = caps.engineering().debug(inputs.get("project_id"), inputs["text"])
        except EngineeringError as exc:
            raise _eng_error(exc) from exc
        return Completed(
            {
                "failure": out["failure"],
                "hypotheses": list(out["hypotheses"])[:10],
                "note": out["note"],
            }
        )

    return run


def _eng_review(caps: Capabilities) -> Callable[..., Completed]:
    def run(ctx: ExecutionContext, inputs: dict[str, Any]) -> Completed:
        assert caps.engineering is not None
        from ai.engineering.engine import EngineeringError

        project = inputs["project_id"]
        try:
            out = caps.engineering().preview_review(project, inputs["operations"])
        except EngineeringError as exc:
            raise _eng_error(exc) from exc
        verdict = "blocked" if int(out.get("blocking", 0)) else "no_blocking_findings"
        return Completed(
            {
                "project_id": project,
                "verdict": verdict,
                "counts": out.get("counts", {}),
                "findings": list(out.get("findings", []))[:50],
                "changes": list(out.get("changes", []))[:100],
                "diff": _clip(out.get("diff"), 60_000),
                "method": out.get("method"),
                "note": "preview only: nothing was written, committed or pushed",
            },
            (("engineering.review.completed", {"project_id": project, "verdict": verdict}),),
        )

    return run


# ------------------------------------------------------------- research
def _cycle_id(ctx: ExecutionContext) -> str:
    # Deterministic per step attempt, so a repeated run finds the same cycle.
    return "cyc_wf" + hashlib.sha256(ctx.idempotency_key.encode()).hexdigest()[:16]


def _discovery_run(caps: Capabilities) -> Callable[..., Pending]:
    def run(ctx: ExecutionContext, inputs: dict[str, Any]) -> Pending:
        rt = caps.discovery
        assert rt is not None
        from research.discovery.engine import CycleConfig

        try:
            rt.datasets.get(inputs["dataset_id"], inputs["version"])
        except (KeyError, FileNotFoundError, ValueError) as exc:
            raise TaskError(
                "rejected", f"dataset not found: {exc}", code="dataset_not_found"
            ) from exc
        cycle_id = _cycle_id(ctx)
        if rt.store.load_cycle(cycle_id) is None:
            kwargs: dict[str, Any] = {
                "dataset_id": inputs["dataset_id"],
                "version": inputs["version"],
                "seed": inputs.get("seed", 0),
                "horizon": inputs.get("horizon", 10),
            }
            if inputs.get("generators"):
                kwargs["generators"] = list(inputs["generators"])
            rt.engine.start(CycleConfig(**kwargs), cycle_id)
        return Pending({"cycle_id": cycle_id}, 15.0)

    return run


def _discovery_poll(caps: Capabilities) -> Callable[..., Completed | Pending]:
    def poll(ctx: ExecutionContext, inputs: dict[str, Any], ref: dict[str, Any]) -> Any:
        rt = caps.discovery
        assert rt is not None
        cycle_id = str(ref["cycle_id"])
        cyc = rt.store.load_cycle(cycle_id)
        if cyc is None:
            raise TaskError("rejected", f"cycle {cycle_id} is gone", code="cycle_missing")
        status = cyc["status"]
        if status == "completed":
            results = cyc["state"].get("results", {})
            return Completed(
                {
                    "cycle_id": cycle_id,
                    "status": status,
                    "step": cyc["step"],
                    "result_keys": sorted(results)[:50],
                    "errors": cyc["state"].get("errors", [])[:20],
                },
                (("research.job.completed", {"job_id": cycle_id, "kind": "discovery_cycle"}),),
            )
        if status in ("failed", "cancelled"):
            raise TaskError(
                "research_failed",
                f"discovery cycle {cycle_id} ended {status}",
                details={"cycle_id": cycle_id},
            )
        # A cycle whose thread died with a previous worker resumes from its
        # checkpoint; resume is a no-op while the thread is alive.
        rt.engine.resume(cycle_id)
        return Pending({"cycle_id": cycle_id}, 15.0)

    return poll


def _job_poll(kind: str) -> Callable[[Capabilities], Callable[..., Any]]:
    def factory(caps: Capabilities) -> Callable[..., Any]:
        def poll(ctx: ExecutionContext, inputs: dict[str, Any], ref: dict[str, Any]) -> Any:
            rt = caps.discovery
            assert rt is not None
            job_id = str(ref["job_id"])
            job = rt.store.job(job_id)
            if job is None:
                raise TaskError("rejected", f"job {job_id} is gone", code="job_missing")
            if job["status"] == "completed":
                result = job.get("result") or {}
                return Completed(
                    {
                        "job_id": job_id,
                        "kind": job["kind"],
                        "status": "completed",
                        "stage": job.get("stage"),
                        "result_keys": sorted(result)[:50] if isinstance(result, dict) else [],
                        "report_id": result.get("report_id") if isinstance(result, dict) else None,
                    },
                    (("research.job.completed", {"job_id": job_id, "kind": job["kind"]}),),
                )
            if job["status"] in ("failed", "cancelled"):
                raise TaskError(
                    "research_failed",
                    f"{kind} job {job_id} ended {job['status']}: {_clip(job.get('error'), 300)}",
                    details={"job_id": job_id},
                )
            rt.intelligence.start()
            return Pending({"job_id": job_id}, 30.0)

        return poll

    return factory


def _research_submit(kind: str) -> Callable[[Capabilities], Callable[..., Pending]]:
    def factory(caps: Capabilities) -> Callable[..., Pending]:
        def run(ctx: ExecutionContext, inputs: dict[str, Any]) -> Pending:
            rt = caps.discovery
            assert rt is not None
            from research.intelligence.orchestrator import manual_config

            try:
                if kind == "manual":
                    cfg = manual_config(
                        dataset_id=inputs["dataset_id"],
                        version=inputs["version"],
                        timeframe=inputs.get("timeframe"),
                        depth=inputs.get("depth", "standard"),
                        objectives=inputs.get("objectives"),
                        horizon=inputs.get("horizon", 10),
                        seed=inputs.get("seed", 0),
                    )
                else:
                    cfg = {
                        "include": list(inputs.get("include") or []),
                        "exclude": list(inputs.get("exclude") or []),
                        "timeframes": [t.upper() for t in inputs.get("timeframes") or []],
                        "depth": inputs.get("depth", "quick"),
                        "max_instruments": inputs.get("max_instruments", 10),
                        "horizon": inputs.get("horizon", 10),
                        "seed": inputs.get("seed", 0),
                        "child_priority": 0,
                    }
                # Unfinished jobs with the same config are reused, so a
                # repeated submit does not start a second job.
                job, _ = rt.intelligence.submit(
                    kind, cfg, requested_by=f"workflow:{ctx.execution_id}"
                )
            except (KeyError, ValueError, FileNotFoundError) as exc:
                raise TaskError("rejected", str(exc), code="invalid_research_request") from exc
            rt.intelligence.start()
            return Pending({"job_id": job["job_id"]}, 30.0)

        return run

    return factory


# ---------------------------------------------------------------- quant
def _quant_acquire(caps: Capabilities) -> Callable[..., Any]:
    def step(ctx: ExecutionContext, inputs: dict[str, Any], ref: Any = None) -> Any:
        rt = caps.quant
        assert rt is not None
        from research.quant.acquisition import AcquisitionError

        aid = str(inputs["acquisition_id"])
        try:
            out = rt.acquisitions.step(aid, rt.batch_seconds)
        except AcquisitionError as exc:
            raise TaskError("rejected", str(exc), code=exc.code) from exc
        if not out["done"]:
            return Pending({"acquisition_id": aid, "chunks_done": out["chunks_done"]}, 1.0)
        summary = {
            "acquisition_id": aid,
            "status": out["status"],
            "dataset_id": out.get("dataset_id"),
            "dataset_version": out.get("dataset_version"),
            "rows": out["rows"],
            "chunks_done": out["chunks_done"],
            "chunks_total": out["chunks_total"],
            "quality_state": (out.get("report") or {}).get("quality_state"),
        }
        if out["status"] != "completed":
            # Partial, failed, empty or cancelled data is never a success.
            reason = (out.get("report") or {}).get("stop_reason") or out.get("error") or ""
            category = "rate_limit_exhausted" if reason == "rate_limited" else "data_incomplete"
            raise TaskError(
                category,
                f"acquisition {aid} ended {out['status']}" + (f": {reason}" if reason else ""),
                code=f"acquisition_{out['status']}",
                details=summary,
            )
        return Completed(
            summary,
            (
                (
                    "quant.dataset.registered",
                    {k: summary[k] for k in ("acquisition_id", "dataset_id", "dataset_version")},
                ),
            ),
        )

    return step


def _quant_follow(caps: Capabilities) -> Callable[..., Any]:
    def step(ctx: ExecutionContext, inputs: dict[str, Any], ref: Any = None) -> Any:
        rt = caps.quant
        assert rt is not None
        from research.quant.feeds import FeedError

        feed_id = str(inputs["feed_id"])
        try:
            out = rt.feeds.follow(feed_id, f"wf:{ctx.execution_id}", rt.batch_seconds)
        except FeedError as exc:
            raise TaskError("rejected", str(exc), code=exc.code) from exc
        feed = out["feed"]
        summary = {
            "feed_id": feed_id,
            "status": feed["status"],
            "actions": out["actions"],
            "cursor": feed["cursor"],
            "segments": feed["segments"],
            "rows": feed["rows"],
            "gaps": feed["gaps"],
            "last_snapshot": feed["last_snapshot"],
        }
        if not out["done"]:
            return Pending(summary, 1.0)
        events: tuple[tuple[str, dict[str, Any]], ...] = ()
        if "snapshot" in out["actions"]:
            events = (("quant.feed.snapshot", {"feed_id": feed_id,
                                               "dataset": feed["last_snapshot"]}),)
        return Completed(summary, events)

    return step


def _quant_validate(caps: Capabilities) -> Callable[..., Completed]:
    def run(ctx: ExecutionContext, inputs: dict[str, Any]) -> Completed:
        rt = caps.quant
        assert rt is not None
        from research.discovery.datasets import DatasetError

        try:
            record = rt.experiments._assess_existing(inputs["dataset_id"], inputs["version"])
        except DatasetError as exc:
            raise TaskError("rejected", str(exc), code="unknown_dataset") from exc
        return Completed(
            {
                "dataset_id": inputs["dataset_id"],
                "version": inputs["version"],
                "assessment_id": record["assessment_id"],
                "state": record["state"],
                "aggregate_score": record["aggregate_score"],
                "critical_failures": record["critical_failures"][:20],
                "eligibility": {k: v["eligible"] for k, v in record["eligibility"].items()},
            }
        )

    return run


def _quant_experiment(caps: Capabilities) -> Callable[..., Any]:
    def step(ctx: ExecutionContext, inputs: dict[str, Any], ref: Any = None) -> Any:
        rt = caps.quant
        assert rt is not None
        from research.quant.experiments import ExperimentError

        run_id = str(inputs["run_id"])
        try:
            out = rt.experiments.step(run_id, rt.batch_seconds)
        except ExperimentError as exc:
            raise TaskError("rejected", str(exc), code=exc.code) from exc
        if not out["done"]:
            return Pending({"run_id": run_id, "units_done": out["units_done"]}, 1.0)
        summary = {
            "run_id": run_id,
            "experiment_id": out["experiment_id"],
            "status": out["status"],
            "units_done": out["units_done"],
            "units_total": out["units_total"],
            "result_hash": out.get("result_hash"),
        }
        if out["status"] != "completed":
            raise TaskError(
                "research_failed",
                f"experiment run {run_id} ended {out['status']}: {_clip(out.get('error'), 300)}",
                code=f"run_{out['status']}",
                details=summary,
            )
        return Completed(summary, (("quant.experiment.completed", summary),))

    return step


def _quant_test(caps: Capabilities) -> Callable[..., Any]:
    def step(ctx: ExecutionContext, inputs: dict[str, Any], ref: Any = None) -> Any:
        rt = caps.quant
        assert rt is not None
        from research.quant.testbench import TestBenchError

        test_id = str(inputs["test_id"])
        try:
            out = rt.tests.step(test_id, budget_s=rt.batch_seconds)
        except TestBenchError as exc:
            raise TaskError("rejected", str(exc), code=exc.code) from exc
        if not out.get("done"):
            return Pending({"test_id": test_id, "stage": out.get("stage"),
                            "progress": out.get("progress")}, 1.0)
        summary = {
            "test_id": test_id,
            "status": out.get("status"),
            "stage": out.get("stage"),
            "report_id": out.get("report_id"),
            "report_hash": out.get("report_hash"),
        }
        if out.get("status") == "failed":
            raise TaskError(
                "research_failed",
                f"test {test_id} failed: {_clip(out.get('error'), 300)}",
                code="test_failed",
                details=summary,
            )
        if out.get("status") == "data_partial":
            # Not a failure of the worker: the test stops with a Resume CTA.
            return Completed({**summary, "resume_available": True},
                             (("quant.test.data_partial", summary),))
        return Completed(summary, (("quant.test.completed", summary),))

    return step


# ----------------------------------------------------------------- amqi
def _amqi_program(caps: Capabilities) -> Callable[..., Any]:
    def step(ctx: ExecutionContext, inputs: dict[str, Any], ref: Any = None) -> Any:
        rt = caps.amqi
        assert rt is not None
        from research.amqi_x import director
        from research.amqi_x.knowledge import KnowledgeError

        pid = str(inputs["program_id"])
        try:
            prog = director.step(
                rt.store, pid, rt.load, max_seconds=rt.batch_seconds, others=rt.others
            )
        except KnowledgeError as exc:
            raise TaskError("rejected", str(exc), code="amqi_program") from exc
        if prog["status"] in ("queued", "running"):
            return Pending({"program_id": pid, "cursor": prog["cursor"]}, 1.0)
        results = list(prog["results"].values())
        summary = {
            "program_id": pid,
            "status": prog["status"],
            "studies": len(prog["plan"]),
            "done": sum(1 for r in results if r.get("status") == "done"),
            "failed": sum(1 for r in results if r.get("status") == "failed"),
        }
        if prog["status"] in ("failed", "cancelled"):
            raise TaskError(
                "research_failed",
                f"AMQI X program {pid} ended {prog['status']}",
                code=f"program_{prog['status']}",
                details=summary,
            )
        # A paused program ends this workflow; resuming starts a new one.
        return Completed(summary, (("amqi.program.finished", summary),))

    return step


# ------------------------------------------------------------- infinity
def _infinity_cycle(caps: Capabilities) -> Callable[..., Completed]:
    def step(ctx: ExecutionContext, inputs: dict[str, Any]) -> Completed:
        rt = caps.infinity
        assert rt is not None
        from research.amqi_x.knowledge import KnowledgeError

        try:
            out = rt.cycle(
                [str(d) for d in inputs["datasets"]],
                max_questions=int(inputs.get("max_questions") or 4),
                seed=int(inputs.get("seed") or 0),
                kinds=[str(k) for k in inputs["kinds"]] if inputs.get("kinds") else None,
                cross_sources=[str(c) for c in inputs.get("cross_sources") or []],
                parallelism=int(inputs.get("parallelism") or 1),
                isolation=str(inputs.get("isolation") or "none"),
                templates=[str(t) for t in inputs.get("templates") or []] or None,
            )
        except (KnowledgeError, ValueError) as exc:
            raise TaskError("rejected", str(exc), code="infinity_cycle") from exc
        except Exception as exc:  # M13: compute errors (isolation unavailable, budget)
            if type(exc).__name__ in ("ComputeError", "AdmissionRefused"):
                raise TaskError("rejected", str(exc), code=getattr(exc, "code", "compute")
                                ) from exc
            raise
        comp = out.get("compute") or {}
        summary = {
            "cycle_id": out["cycle_id"],
            "questions_run": out["questions_run"],
            "candidates": out["candidates"],
            "by_classification": out["by_classification"],
            "seconds": out["seconds"],
            # M14: templates offered and refused (with reasons), or None.
            "templates": out.get("templates"),
            # M13: how the experiments ran; failed jobs are never hidden.
            "compute": {k: comp.get(k) for k in (
                "mode", "parallelism", "jobs", "succeeded", "failed", "skipped",
                "cpu_s_reported", "cpu_s_unreported_jobs", "max_rss_mb", "wall_s",
                "incomplete") if k in comp},
        }
        return Completed(summary, (("infinity.cycle.finished", summary),))

    return step


def _infinity_resumable(caps: Capabilities, kind: str) -> Callable[..., Any]:
    """One worker call runs verification or calibration stages within the
    runtime's stage budget; finished stages are records, so the next poll
    (or a retry after a lost worker) continues where this call stopped."""

    def step(ctx: ExecutionContext, inputs: dict[str, Any], ref: Any = None) -> Any:
        rt = caps.infinity
        assert rt is not None
        from research.amqi_x.knowledge import KnowledgeError

        run_id = str(inputs["run_id"])
        try:
            if kind == "verify":
                out = rt.verify_step(run_id, str(inputs["record_id"]),
                                     dict(inputs.get("config") or {}))
            else:
                out = rt.calibration_step(run_id, dict(inputs.get("config") or {}))
        except (KnowledgeError, ValueError) as exc:
            raise TaskError("rejected", str(exc), code=f"infinity_{kind}") from exc
        if not out["done"]:
            nxt = out.get("next_stage") or out.get("next_scenario")
            return Pending({"run_id": run_id, "next": nxt}, 1.0)
        rep = out["report"]
        p = rep["payload"]
        if kind == "verify":
            summary = {"run_id": run_id, "report_id": rep["record_id"],
                       "record_id": p["record_id"], "verdict": p["verdict"],
                       "classifications": p.get("classifications")}
            return Completed(summary, (("infinity.verification.finished", summary),))
        # "outcome", not "passed": event keys resembling credentials are refused.
        summary = {"run_id": run_id, "report_id": rep["record_id"],
                   "outcome": "all_scenarios_met" if p["passed"] else "some_scenarios_failed",
                   "scenarios": len(p["scenarios"])}
        return Completed(summary, (("infinity.calibration.finished", summary),))

    return step


# Round actions that change a programme's record (the others are reads:
# waiting, blocked, busy, paused, awaiting retirement).
_PROGRAM_EVENTS = frozenset({"preregistered", "no_candidates", "holdout_refused", "verified",
                             "max_rounds_reached"})


def _infinity_program(caps: Capabilities) -> Callable[..., Any]:
    """M25: one step of a research programme. A verification in progress
    returns Pending; its finished stages are records, so the next poll (or a
    retry after a lost worker) continues where this call stopped."""

    def step(ctx: ExecutionContext, inputs: dict[str, Any], ref: Any = None) -> Any:
        rt = caps.infinity
        assert rt is not None
        from research.amqi_x.knowledge import KnowledgeError
        from research.infinity.program import ProgramError

        pid = str(inputs["program_id"])
        try:
            out = rt.program_step(pid, actor=f"wf:{ctx.execution_id}")
        except ProgramError as exc:
            raise TaskError("rejected", str(exc), code=exc.code) from exc
        except (KnowledgeError, ValueError) as exc:
            raise TaskError("rejected", str(exc), code="infinity_program") from exc
        prog = out["program"]
        cur = prog["rounds"][-1] if prog["rounds"] else {}
        summary = {"program_id": pid, "action": out["action"], "status": prog["status"],
                   "phase": prog["phase"], "round": cur.get("round", 0),
                   "rounds_closed": prog["rounds_closed"], "dataset": inputs.get("dataset")}
        for k in ("bars_after", "needed", "reason", "holdouts", "holdout_id"):
            if k in out:
                summary[k] = out[k]
        if not out["done"]:
            return Pending(summary, 1.0)
        events: tuple[tuple[str, dict[str, Any]], ...] = ()
        if out["action"] in _PROGRAM_EVENTS:
            events = (("infinity.program.round", {"program_id": pid,
                                                  "round": cur.get("round", 0),
                                                  "action": out["action"]}),)
        return Completed(summary, events)

    return step


def _infinity_invent(caps: Capabilities) -> Callable[..., Completed]:
    """M15: one bounded invention from one M9-verified finding."""

    def step(ctx: ExecutionContext, inputs: dict[str, Any]) -> Completed:
        rt = caps.infinity
        assert rt is not None
        from research.amqi_x.knowledge import KnowledgeError

        try:
            out = rt.invent(str(inputs["record_id"]), dict(inputs.get("config") or {}),
                            actor=f"workflow:{ctx.execution_id}"[:64])
        except (KnowledgeError, ValueError) as exc:
            raise TaskError("rejected", str(exc), code="infinity_strategy") from exc
        p = out["payload"]
        summary = {
            "run_id": str(inputs.get("run_id") or ""),
            "dna_id": out["record_id"],
            "record_id": p["gate"]["record_id"],
            "outcome": p["outcome"],
            "survivors": list(p.get("survivors") or []),
            "trials": int(p.get("trial_count") or 0),
        }
        return Completed(summary, (("infinity.strategy.finished", summary),))

    return step


def _infinity_improvement(caps: Capabilities) -> Callable[..., Completed]:
    """M16: the sandbox regression gate of one self-improvement proposal."""

    def step(ctx: ExecutionContext, inputs: dict[str, Any]) -> Completed:
        rt = caps.infinity
        assert rt is not None
        from research.amqi_x.knowledge import KnowledgeError
        from research.infinity.improve import ImprovementError

        try:
            out = rt.improvement_gate(str(inputs["proposal_id"]),
                                      actor=f"workflow:{ctx.execution_id}"[:64])
        except (KnowledgeError, ImprovementError) as exc:
            raise TaskError("rejected", str(exc), code="infinity_improvement") from exc
        p = out["payload"]
        summary = {"proposal_id": str(inputs["proposal_id"]), "evaluation_id": out["record_id"],
                   "status": p["status"], "gate": p["gate"], "attempt": int(p["attempt"])}
        return Completed(summary, (("infinity.improvement.finished", summary),))

    return step


def _infinity_ideas(caps: Capabilities, kind: str) -> Callable[..., Any]:
    """M12: one call runs council roles (or benchmark items) within the stage
    budget; each finished role or item is a record, so the next poll, a retry
    or a recovered execution continues with the next one."""

    def step(ctx: ExecutionContext, inputs: dict[str, Any], ref: Any = None) -> Any:
        rt = caps.infinity
        assert rt is not None
        from research.amqi_x.knowledge import KnowledgeError

        try:
            if kind == "review":
                out = rt.idea_review_step(str(inputs["session_id"]), str(inputs["idea_id"]))
                key = {"session_id": inputs["session_id"]}
            else:
                out = rt.benchmark_step(str(inputs["run_id"]), list(inputs["models"]),
                                        str(inputs.get("version") or "1"))
                key = {"run_id": inputs["run_id"]}
        except (KnowledgeError, ValueError) as exc:
            raise TaskError("rejected", str(exc), code=f"infinity_{kind}") from exc
        if not out["done"]:
            return Pending({**key, "next": out.get("next") or out.get("remaining")}, 1.0)
        event = ("infinity.idea_review.finished" if kind == "review"
                 else "infinity.provider_benchmark.finished")
        return Completed(key, ((event, key),))

    return step


# -------------------------------------------------------------- trading
def _trading_paper(caps: Capabilities) -> Callable[..., Any]:
    def step(ctx: ExecutionContext, inputs: dict[str, Any], ref: Any = None) -> Any:
        rt = caps.trading
        assert rt is not None
        from research.trading.store import TradingError

        aid = str(inputs["account_id"])
        try:
            acct = rt.run_batch(aid)
        except TradingError as exc:
            raise TaskError("rejected", str(exc), code="paper_account") from exc
        st = acct["state"]
        if acct["status"] == "running":
            caught_up = acct["feed"].get("type") == "mt5"
            return Pending({"account_id": aid, "cursor": st["cursor"]}, 30.0 if caught_up else 1.0)
        summary = {
            "account_id": aid,
            "status": acct["status"],
            "cursor": st["cursor"],
            "closed_trades": st["closed"],
            "equity": st["equity"],
            "halted_reason": st.get("halted_reason"),
            "mode": "paper",
        }
        # Paused, stopped, halted or completed ends this workflow; resuming starts a new one.
        return Completed(summary, (("trading.paper.finished", summary),))

    return step


def build_registry(caps: Capabilities) -> TaskRegistry:
    reg = TaskRegistry()

    def add(spec: TaskSpec, configured: bool) -> None:
        reg.register(spec, configured=configured)

    add(
        TaskSpec(
            id="data.map",
            name="Map data",
            description="Reshape values from inputs and earlier steps into a new object.",
            version="1",
            capability="core",
            input_schema={"fields": _f("object")},
            output_schema={},
            permissions=("none",),
            timeout_s=5,
            retryable=False,
            idempotent=True,
            approval_required=False,
            external_access=(),
            run=_map,
        ),
        True,
    )
    add(
        TaskSpec(
            id="agents.run",
            name="Agent run",
            description="Run the multi-agent orchestrator on an objective through the AI gateway.",
            version="1",
            capability="agents",
            input_schema={"objective": _f("string", max_length=4000)},
            output_schema={"run_id": _f("string"), "status": _f("string")},
            permissions=("model_call",),
            timeout_s=300,
            retryable=True,
            idempotent=True,
            approval_required=False,
            external_access=("model_provider",),
            run=_agents_run(caps),
        ),
        caps.agents is not None,
    )
    add(
        TaskSpec(
            id="web.search",
            name="Web search",
            description="Plan queries and list sources through the configured search provider.",
            version="1",
            capability="web",
            input_schema={
                "objective": _f("string", max_length=1000),
                "mode": _f(
                    "string",
                    False,
                    default="quick",
                    enum=["quick", "standard", "deep", "technical"],
                ),
            },
            output_schema={"status": _f("string"), "hits": _f("array")},
            permissions=("network_read",),
            timeout_s=60,
            retryable=True,
            idempotent=True,
            approval_required=False,
            external_access=("search_provider",),
            run=_web_search(caps),
        ),
        caps.web is not None,
    )
    add(
        TaskSpec(
            id="web.fetch",
            name="Fetch page",
            description="Fetch one public page with the SSRF-checked fetcher.",
            version="1",
            capability="web",
            input_schema={"url": _f("string", max_length=2000)},
            output_schema={"url": _f("string"), "text": _f("string")},
            permissions=("network_read",),
            timeout_s=45,
            retryable=True,
            idempotent=True,
            approval_required=False,
            external_access=("public_web",),
            run=_web_fetch(caps),
        ),
        caps.fetch is not None,
    )
    add(
        TaskSpec(
            id="memory.search",
            name="Memory search",
            description="Search stored memory for one owner.",
            version="1",
            capability="memory",
            input_schema={
                "owner_id": _f("string", max_length=64),
                "query": _f("string", max_length=1000),
                "project_id": _f("string", False, max_length=64),
                "limit": _f("integer", False, default=5),
            },
            output_schema={"count": _f("integer"), "hits": _f("array")},
            permissions=("memory_read",),
            timeout_s=30,
            retryable=True,
            idempotent=True,
            approval_required=False,
            external_access=(),
            run=_memory_search(caps),
        ),
        caps.memory is not None,
    )
    add(
        TaskSpec(
            id="memory.add",
            name="Memory add",
            description="Store one memory item labelled trust=agent. Every run needs approval.",
            version="1",
            capability="memory",
            input_schema={
                "owner_id": _f("string", max_length=64),
                "text": _f("string", max_length=4000),
                "kind": _f("string", False, default="semantic"),
                "project_id": _f("string", False, max_length=64),
            },
            output_schema={"memory_id": _f("string")},
            permissions=("memory_write",),
            timeout_s=30,
            retryable=False,
            idempotent=False,
            approval_required=True,
            external_access=(),
            run=_memory_add(caps),
        ),
        caps.memory is not None,
    )
    add(
        TaskSpec(
            id="engineering.debug",
            name="Failure analysis",
            description="Parse a failure log and list hypotheses. Reads the index only.",
            version="1",
            capability="engineering",
            input_schema={
                "text": _f("string", max_length=50_000),
                "project_id": _f("string", False, max_length=64),
            },
            output_schema={"failure": _f("object"), "hypotheses": _f("array")},
            permissions=("engineering_read",),
            timeout_s=120,
            retryable=False,
            idempotent=True,
            approval_required=False,
            external_access=(),
            run=_eng_debug(caps),
        ),
        caps.engineering is not None,
    )
    add(
        TaskSpec(
            id="engineering.review",
            name="Review preview",
            description="Static review of proposed operations against a project. Writes nothing.",
            version="1",
            capability="engineering",
            input_schema={
                "project_id": _f("string", max_length=64),
                "operations": _f("array", max_length=200),
            },
            output_schema={"verdict": _f("string"), "findings": _f("array")},
            permissions=("engineering_read",),
            timeout_s=120,
            retryable=False,
            idempotent=True,
            approval_required=False,
            external_access=(),
            run=_eng_review(caps),
        ),
        caps.engineering is not None,
    )
    research = caps.discovery is not None
    add(
        TaskSpec(
            id="discovery.cycle",
            name="Discovery cycle",
            description="Run one Phase 08 offline discovery cycle on a local dataset version.",
            version="1",
            capability="discovery",
            input_schema={
                "dataset_id": _f("string", max_length=160),
                "version": _f("string", max_length=64),
                "seed": _f("integer", False, default=0),
                "horizon": _f("integer", False, default=10),
                "generators": _f("array", False, max_length=8),
            },
            output_schema={"cycle_id": _f("string"), "status": _f("string")},
            permissions=("research_compute",),
            timeout_s=6 * 3600,
            retryable=True,
            idempotent=True,
            approval_required=False,
            external_access=(),
            run=_discovery_run(caps),
            poll=_discovery_poll(caps),
        ),
        research,
    )
    add(
        TaskSpec(
            id="intelligence.research",
            name="Chart research job",
            description="Submit a Phase 09 manual research job and wait for its report.",
            version="1",
            capability="discovery",
            input_schema={
                "dataset_id": _f("string", max_length=160),
                "version": _f("string", max_length=64),
                "timeframe": _f("string", False, max_length=8),
                "depth": _f(
                    "string", False, default="standard", enum=["quick", "standard", "deep"]
                ),
                "objectives": _f("array", False, max_length=8),
                "horizon": _f("integer", False, default=10),
                "seed": _f("integer", False, default=0),
            },
            output_schema={"job_id": _f("string"), "status": _f("string")},
            permissions=("research_compute",),
            timeout_s=6 * 3600,
            retryable=True,
            idempotent=True,
            approval_required=False,
            external_access=(),
            run=_research_submit("manual")(caps),
            poll=_job_poll("manual")(caps),
        ),
        research,
    )
    add(
        TaskSpec(
            id="intelligence.scan",
            name="Autonomous scan",
            description="Submit a Phase 09 autonomous scan over local datasets and wait for it.",
            version="1",
            capability="discovery",
            input_schema={
                "include": _f("array", False, max_length=50),
                "exclude": _f("array", False, max_length=50),
                "timeframes": _f("array", False, max_length=8),
                "depth": _f("string", False, default="quick", enum=["quick", "standard", "deep"]),
                "max_instruments": _f("integer", False, default=10),
                "horizon": _f("integer", False, default=10),
                "seed": _f("integer", False, default=0),
            },
            output_schema={"job_id": _f("string"), "status": _f("string")},
            permissions=("research_compute",),
            timeout_s=12 * 3600,
            retryable=True,
            idempotent=True,
            approval_required=False,
            external_access=(),
            run=_research_submit("autonomous_scan")(caps),
            poll=_job_poll("autonomous_scan")(caps),
        ),
        research,
    )
    quant = caps.quant is not None
    acquire = _quant_acquire(caps)
    add(
        TaskSpec(
            id="market_data.acquire",
            name="Acquire market data",
            description=(
                "Advance a Phase 11 acquisition in bounded batches with checkpoints; "
                "completes only when every chunk was fetched and the dataset was registered."
            ),
            version="1",
            capability="quant",
            input_schema={"acquisition_id": _f("string", max_length=40)},
            output_schema={"acquisition_id": _f("string"), "status": _f("string")},
            permissions=("network_read", "research_compute"),
            timeout_s=6 * 3600,
            retryable=True,
            idempotent=True,
            approval_required=False,
            external_access=("data-api.binance.vision", "datafeed.dukascopy.com", "api.kraken.com"),
            run=acquire,
            poll=acquire,
        ),
        quant,
    )
    follow = _quant_follow(caps)
    add(
        TaskSpec(
            id="market_data.follow",
            name="Follow a live feed",
            description=(
                "Record a feed's newest closed bars as a checkpointed acquisition segment, "
                "write what was not received to its gap ledger, and register a snapshot "
                "dataset version when one is due. Never places orders."
            ),
            version="1",
            capability="quant",
            input_schema={"feed_id": _f("string", max_length=40)},
            output_schema={"feed_id": _f("string"), "status": _f("string")},
            permissions=("network_read", "research_compute"),
            timeout_s=6 * 3600,
            retryable=True,
            idempotent=True,
            approval_required=False,
            external_access=("data-api.binance.vision", "datafeed.dukascopy.com", "api.kraken.com"),
            run=follow,
            poll=follow,
        ),
        quant,
    )
    add(
        TaskSpec(
            id="market_data.validate",
            name="Validate dataset",
            description="Run the Phase 11 quality and research-eligibility assessment on a "
            "registered dataset version and store it.",
            version="1",
            capability="quant",
            input_schema={
                "dataset_id": _f("string", max_length=80),
                "version": _f("string", max_length=40),
            },
            output_schema={"state": _f("string"), "assessment_id": _f("string")},
            permissions=("research_compute",),
            timeout_s=600,
            retryable=True,
            idempotent=True,
            approval_required=False,
            external_access=(),
            run=_quant_validate(caps),
        ),
        quant,
    )
    test_step = _quant_test(caps)
    add(
        TaskSpec(
            id="quant.test.run",
            name="Run quant test bench",
            description="Advance a Master Plan v1 test-bench request (acquire, quality, "
            "Phase 08 backtest) and write one immutable, hashed report.",
            version="1",
            capability="quant",
            input_schema={"test_id": _f("string", max_length=40)},
            output_schema={"test_id": _f("string"), "status": _f("string")},
            permissions=("network_read", "research_compute"),
            timeout_s=12 * 3600,
            retryable=True,
            idempotent=True,
            approval_required=False,
            external_access=("data-api.binance.vision", "datafeed.dukascopy.com", "api.kraken.com"),
            run=test_step,
            poll=test_step,
        ),
        quant,
    )
    experiment = _quant_experiment(caps)
    add(
        TaskSpec(
            id="quant.experiment.run",
            name="Run quant experiment",
            description="Advance a Phase 11 experiment run unit by unit through the Phase 08 "
            "backtester and adversarial suite, then evaluate and store the result.",
            version="1",
            capability="quant",
            input_schema={"run_id": _f("string", max_length=40)},
            output_schema={"run_id": _f("string"), "status": _f("string")},
            permissions=("research_compute",),
            timeout_s=12 * 3600,
            retryable=True,
            idempotent=True,
            approval_required=False,
            external_access=(),
            run=experiment,
            poll=experiment,
        ),
        quant,
    )
    program = _amqi_program(caps)
    add(
        TaskSpec(
            id="amqi.research.run",
            name="Run AMQI X research program",
            description="Advance an AMQI X research program study by study (offline, no model "
            "provider), saving the cursor after each study.",
            version="1",
            capability="amqi",
            input_schema={"program_id": _f("string", max_length=40)},
            output_schema={"program_id": _f("string"), "status": _f("string")},
            permissions=("research_compute",),
            timeout_s=24 * 3600,
            retryable=True,
            idempotent=True,
            approval_required=False,
            external_access=(),
            run=program,
            poll=program,
        ),
        caps.amqi is not None,
    )
    add(
        TaskSpec(
            id="infinity.cycle.run",
            name="Run a THANOS Infinity discovery cycle",
            description="One bounded discovery cycle over stored datasets (offline, no model "
            "provider): questions, experiments, replication, knowledge-graph records.",
            version="1",
            capability="infinity",
            input_schema={
                "datasets": _f("array"),
                "max_questions": _f("integer", required=False),
                "seed": _f("integer", required=False),
                "kinds": _f("array", required=False),
                "cross_sources": _f("array", required=False),
                "templates": _f("array", required=False),
                "parallelism": _f("integer", required=False),
                "isolation": _f("string", required=False),
            },
            output_schema={"cycle_id": _f("string"), "questions_run": _f("integer")},
            permissions=("research_compute",),
            timeout_s=120,
            retryable=True,
            idempotent=True,
            approval_required=False,
            external_access=(),
            run=_infinity_cycle(caps),
        ),
        caps.infinity is not None,
    )
    for kind, tid, name, desc, schema in (
        (
            "verify",
            "infinity.verify.run",
            "Verify a THANOS Infinity finding",
            "M9 verification of one stored finding: integrity, leakage, sign, sensitivity, "
            "purged CV, reliability, adversarial checks and the registered holdout. Offline; "
            "each finished stage is an immutable record.",
            {"run_id": _f("string", max_length=64), "record_id": _f("string", max_length=40),
             "config": _f("object", required=False)},
        ),
        (
            "calibrate",
            "infinity.calibration.run",
            "Calibrate the THANOS Infinity verification battery",
            "M9 adversarial calibration on synthetic series: false-positive rate and power "
            "per scenario. Offline; each finished scenario is an immutable record.",
            {"run_id": _f("string", max_length=64), "config": _f("object", required=False)},
        ),
    ):
        fn = _infinity_resumable(caps, kind)
        add(
            TaskSpec(
                id=tid,
                name=name,
                description=desc,
                version="1",
                capability="infinity",
                input_schema=schema,
                output_schema={"run_id": _f("string"), "report_id": _f("string")},
                permissions=("research_compute",),
                timeout_s=12 * 3600,
                retryable=True,
                idempotent=True,
                approval_required=False,
                external_access=(),
                run=fn,
                poll=fn,
            ),
            caps.infinity is not None,
        )
    add(
        TaskSpec(
            id="infinity.strategy.invent",
            name="Invent strategies from a verified THANOS Infinity finding",
            description="M15 Strategy DNA: a pre-declared grid of at most 36 rules from one "
            "finding that M9 judged robust_under_stress, through the Phase 08 backtest, "
            "validation and adversarial ladder. Offline; never promotes, registers a Phase 13 "
            "package, evaluates a holdout or trades.",
            version="1",
            capability="infinity",
            input_schema={"run_id": _f("string", max_length=64),
                          "record_id": _f("string", max_length=40),
                          "config": _f("object", required=False)},
            output_schema={"dna_id": _f("string"), "outcome": _f("string")},
            permissions=("research_compute",),
            timeout_s=120,
            retryable=True,
            idempotent=True,
            approval_required=False,
            external_access=(),
            run=_infinity_invent(caps),
        ),
        caps.infinity is not None,
    )
    program_step = _infinity_program(caps)
    add(
        TaskSpec(
            id="infinity.program.step",
            name="Step a THANOS Infinity research programme",
            description="M25: one step of a research programme on a live feed: a discovery "
            "cycle and a pre-registration, a forward holdout once enough later bars exist, "
            "then verification. Offline; never promotes, invents a strategy, retires a holdout "
            "or trades.",
            version="1",
            capability="infinity",
            input_schema={"program_id": _f("string", max_length=40),
                          "dataset": _f("string", required=False, max_length=200)},
            output_schema={"program_id": _f("string"), "action": _f("string")},
            permissions=("research_compute",),
            timeout_s=12 * 3600,
            retryable=True,
            idempotent=True,
            approval_required=False,
            external_access=(),
            run=program_step,
            poll=program_step,
        ),
        caps.infinity is not None,
    )
    add(
        TaskSpec(
            id="infinity.improvement.evaluate",
            name="Gate a THANOS Infinity self-improvement proposal",
            description="M16: the Infinity tests, ruff and a fixed-seed calibration benchmark "
            "on the base and the patched commit, only in the Docker sandbox (no network). "
            "Blocked without a daemon; never writes to the source tree or applies a patch.",
            version="1",
            capability="infinity",
            input_schema={"proposal_id": _f("string", max_length=40)},
            output_schema={"evaluation_id": _f("string"), "status": _f("string")},
            permissions=("research_compute",),
            timeout_s=3600,
            retryable=False,
            idempotent=False,
            approval_required=False,
            external_access=(),
            run=_infinity_improvement(caps),
        ),
        caps.infinity is not None,
    )
    for kind, tid, name, desc, schema, perms in (
        (
            "review",
            "infinity.idea_review.run",
            "Review a THANOS Infinity idea (governed council)",
            "Twenty-two governed roles review one idea version over metadata only (never "
            "observations). Model roles call configured providers only when the session asks.",
            {"session_id": _f("string", max_length=64), "idea_id": _f("string", max_length=40)},
            ("research_compute", "model_call"),
        ),
        (
            "benchmark",
            "infinity.provider_benchmark.run",
            "Run the THANOS provider benchmark",
            "Fixed, versioned items against selected configured models, scored "
            "deterministically. Provider behaviour only.",
            {"run_id": _f("string", max_length=64), "models": _f("array"),
             "version": _f("string", required=False, max_length=8)},
            ("research_compute", "model_call"),
        ),
    ):
        fn = _infinity_ideas(caps, kind)
        add(
            TaskSpec(
                id=tid,
                name=name,
                description=desc,
                version="1",
                capability="infinity",
                input_schema=schema,
                output_schema={},
                permissions=perms,
                timeout_s=12 * 3600,
                retryable=True,
                idempotent=True,
                approval_required=False,
                external_access=("model_provider",),
                run=fn,
                poll=fn,
            ),
            caps.infinity is not None,
        )
    paper = _trading_paper(caps)
    add(
        TaskSpec(
            id="trading.paper.run",
            name="Advance a paper trading account",
            description="Advance one paper account through the risk engine and the execution "
            "simulator, saving its state after each bar that changes it. No broker order, no "
            "model provider.",
            version="1",
            capability="trading",
            input_schema={"account_id": _f("string", max_length=40)},
            output_schema={"account_id": _f("string"), "status": _f("string")},
            permissions=("paper_trading",),
            timeout_s=30 * 24 * 3600,
            retryable=True,
            idempotent=True,
            approval_required=False,
            external_access=(),
            run=paper,
            poll=paper,
        ),
        caps.trading is not None,
    )
    return reg
