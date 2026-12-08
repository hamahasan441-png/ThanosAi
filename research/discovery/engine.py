"""Continuous discovery loop and its ten research agents.

A cycle runs sixteen steps (``STEPS``) on one stored dataset version. Each
step belongs to one agent, runs in a worker thread under a timeout, and
checkpoints its JSON state to the research store, so a cancelled, failed or
interrupted cycle resumes from the last completed step. Independent steps
(chart, pattern and causal research; generators; adversarial attacks) run
in parallel under a concurrency limit.

The engine reads local datasets only. It never fetches data, never places an
order and never sets a strategy above ``adversarial_survived``: nominating a
paper candidate is a human decision through ``ResearchStore.promote``.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import threading
import time
import traceback
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any

import numpy as np

from research.discovery import (
    adversarial,
    causal,
    chart,
    data_quality,
    discovery,
    generation,
    portfolio,
    stats,
)
from research.discovery.backtest import Costs, run_backtest
from research.discovery.datasets import DatasetStore
from research.discovery.features import FEATURES, log_returns
from research.discovery.store import ResearchStore
from research.discovery.strategy import complexity


@dataclass(frozen=True)
class AgentSpec:
    agent_id: str
    name: str
    responsibility: str
    steps: tuple[int, ...]


AGENTS: list[AgentSpec] = [
    AgentSpec(
        "data_quality",
        "Data Quality Agent",
        "loads the dataset version, enforces the quality gate, checks features for look-ahead",
        (1, 2, 3),
    ),
    AgentSpec(
        "chart_research",
        "Chart Research Agent",
        "market structure, liquidity, imbalance, volume profile, regimes, multi-timeframe",
        (4,),
    ),
    AgentSpec(
        "pattern_discovery",
        "Pattern Discovery Agent",
        "clustering, sequence mining, anomalies, interactions, symbolic regression, similarity",
        (5,),
    ),
    AgentSpec(
        "causal_research",
        "Causal Research Agent",
        "Granger, conditional independence, PC skeleton, stability, graded claims",
        (6,),
    ),
    AgentSpec(
        "research_supervisor",
        "Research Supervisor Agent",
        "turns findings into hypotheses, deduplicates, checks negative knowledge, "
        "prioritises, reports",
        (7, 8, 9, 16),
    ),
    AgentSpec(
        "strategy_generation",
        "Strategy Generation Agent",
        "rule-based, genetic, evolutionary, Bayesian, ML, RL research, hybrid, pattern and "
        "MTF generators",
        (10,),
    ),
    AgentSpec(
        "quantitative_validation",
        "Quantitative Validation Agent",
        "train backtests, validation and test splits, deflated Sharpe, multiple-testing control",
        (11, 12),
    ),
    AgentSpec(
        "adversarial_testing",
        "Adversarial Testing Agent",
        "costs, delays, liquidity, shocks, corruption, walk-forward, Monte Carlo, sensitivity",
        (13,),
    ),
    AgentSpec(
        "risk_research",
        "Risk Research Agent",
        "drawdown, tail risk, losing streaks and capped sizing for surviving strategies",
        (14,),
    ),
    AgentSpec(
        "portfolio_optimization",
        "Portfolio Optimization Agent",
        "correlation, overlap, risk contribution, allocations, stress correlation",
        (15,),
    ),
]

STEPS = {
    1: "load dataset version",
    2: "data quality gate",
    3: "feature look-ahead check",
    4: "chart intelligence scan",
    5: "pattern discovery",
    6: "causal research",
    7: "form hypotheses",
    8: "deduplicate and check negative knowledge",
    9: "prioritise",
    10: "generate strategies",
    11: "train backtests and DNA registration",
    12: "validation and test with correction",
    13: "adversarial testing",
    14: "risk research",
    15: "portfolio optimisation",
    16: "record knowledge and report",
}
STEP_AGENT = {s: a.agent_id for a in AGENTS for s in a.steps}


@dataclass
class Limits:
    max_bars: int = 200_000
    max_strategies: int = 40
    adversarial_top: int = 5
    parallel: int = 4
    step_timeout: float = 600.0
    retries: int = 1


@dataclass
class CycleConfig:
    dataset_id: str
    version: str
    seed: int = 0
    horizon: int = 10
    higher_timeframe: str | None = "H4"
    generators: list[str] = field(
        default_factory=lambda: [
            "rule_based",
            "genetic",
            "ml_logistic",
            "rl_tabular_research",
            "multi_timeframe",
            "hybrid",
            "bayesian_optimization",
            "evolution_strategy",
        ]
    )
    costs: dict[str, float] = field(default_factory=dict)
    fail_at_step: int | None = None  # test hook: raise once at this step


class CycleCancelled(RuntimeError):
    pass


def jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(v) for v in value]
    if isinstance(value, np.ndarray):
        return jsonable(value.tolist())
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float) and not np.isfinite(value):
        return None
    return value


class DiscoveryEngine:
    def __init__(
        self, datasets: DatasetStore, store: ResearchStore, limits: Limits | None = None
    ) -> None:
        self.datasets = datasets
        self.store = store
        self.limits = limits or Limits()
        self._cancel: dict[str, threading.Event] = {}
        self._threads: dict[str, threading.Thread] = {}
        self._failed_once: set[str] = set()

    # control -----------------------------------------------------------------
    def start(self, config: CycleConfig, cycle_id: str | None = None) -> str:
        cycle_id = cycle_id or "cyc_" + uuid.uuid4().hex[:16]
        existing = self.store.load_cycle(cycle_id)
        if existing is None:
            self.store.save_cycle(
                cycle_id, "queued", 0, {"config": asdict(config), "results": {}, "errors": []}
            )
        self._cancel[cycle_id] = threading.Event()
        thread = threading.Thread(
            target=lambda: asyncio.run(self.run(cycle_id)),
            daemon=True,
            name=f"discovery-{cycle_id}",
        )
        self._threads[cycle_id] = thread
        thread.start()
        return cycle_id

    def resume(self, cycle_id: str) -> str:
        cyc = self.store.load_cycle(cycle_id)
        if cyc is None:
            raise KeyError(cycle_id)
        if (
            cyc["status"] in ("running", "queued")
            and cycle_id in self._threads
            and self._threads[cycle_id].is_alive()
        ):
            return cycle_id
        if cyc["status"] == "completed":
            return cycle_id
        return self.start(CycleConfig(**cyc["state"]["config"]), cycle_id)

    def cancel(self, cycle_id: str) -> bool:
        ev = self._cancel.get(cycle_id)
        if ev is None:
            return False
        ev.set()
        return True

    def wait(self, cycle_id: str, timeout: float | None = None) -> dict[str, Any] | None:
        t = self._threads.get(cycle_id)
        if t is not None:
            t.join(timeout)
        return self.store.load_cycle(cycle_id)

    # the cycle ---------------------------------------------------------------
    async def run(self, cycle_id: str) -> dict[str, Any]:
        cyc = self.store.load_cycle(cycle_id)
        assert cyc is not None
        state = cyc["state"]
        config = CycleConfig(**state["config"])
        cancel = self._cancel.setdefault(cycle_id, threading.Event())
        done = int(cyc["step"])
        self.store.audit(
            "research_supervisor",
            "cycle.start",
            cycle_id,
            {"resume_from": done + 1, "dataset": f"{config.dataset_id}@{config.version}"},
        )
        sem = asyncio.Semaphore(self.limits.parallel)
        ctx: dict[str, Any] = {"config": config, "sem": sem, "cancel": cancel, "cycle_id": cycle_id}
        try:
            ctx["bars"] = await self._call(
                lambda: self.datasets.load(config.dataset_id, config.version, allow_rejected=True),
                sem,
            )
            step = done + 1
            while step <= 16:
                if cancel.is_set():
                    raise CycleCancelled()
                # Steps 4-6 are independent research; run them together.
                group = [4, 5, 6] if step == 4 else [step]
                self.store.save_cycle(cycle_id, "running", step - 1, state)
                outs = await asyncio.gather(*(self._run_step(s, ctx, state) for s in group))
                for s, out in zip(group, outs, strict=True):
                    state["results"][str(s)] = jsonable(out)
                step = group[-1] + 1
                self.store.save_cycle(cycle_id, "running", step - 1, state)
                if state["results"].get("2", {}).get("accepted") is False:
                    state["results"]["16"] = {
                        "verdict": "dataset_rejected",
                        "reason": "the quality gate rejected this dataset version",
                    }
                    self.store.save_cycle(cycle_id, "rejected_data", 16, state)
                    self.store.audit("data_quality", "cycle.rejected_data", cycle_id, {})
                    return self.store.load_cycle(cycle_id) or {}
            self.store.save_cycle(cycle_id, "completed", 16, state)
            self.store.audit("research_supervisor", "cycle.completed", cycle_id, {})
        except CycleCancelled:
            cur = self.store.load_cycle(cycle_id) or {"step": done}
            self.store.save_cycle(cycle_id, "cancelled", int(cur["step"]), state)
            self.store.audit(
                "research_supervisor",
                "cycle.cancelled",
                cycle_id,
                {"at_step": int(cur["step"]) + 1},
            )
        except Exception as exc:  # noqa: BLE001 - checkpoint every failure for resume
            cur = self.store.load_cycle(cycle_id) or {"step": done}
            state["errors"].append(
                {
                    "step": int(cur["step"]) + 1,
                    "error": f"{type(exc).__name__}: {exc}",
                    "trace": traceback.format_exc()[-2000:],
                }
            )
            self.store.save_cycle(cycle_id, "failed", int(cur["step"]), state)
            self.store.audit(
                "research_supervisor", "cycle.failed", cycle_id, {"error": str(exc)[:300]}
            )
        return self.store.load_cycle(cycle_id) or {}

    async def _call(self, fn: Callable[[], Any], sem: asyncio.Semaphore) -> Any:
        async with sem:
            return await asyncio.wait_for(asyncio.to_thread(fn), self.limits.step_timeout)

    async def _run_step(self, step: int, ctx: dict[str, Any], state: dict[str, Any]) -> Any:
        fn = getattr(self, f"_step{step}")
        attempts = self.limits.retries + 1
        for attempt in range(attempts):
            if ctx["cancel"].is_set():
                raise CycleCancelled()
            started = time.time()
            try:
                cfg: CycleConfig = ctx["config"]
                key = f"{ctx['cycle_id']}:{step}"
                if cfg.fail_at_step == step and key not in self._failed_once:
                    self._failed_once.add(key)
                    raise RuntimeError(f"injected failure at step {step}")
                if asyncio.iscoroutinefunction(fn):
                    out = await fn(ctx, state)
                else:
                    out = await self._call(lambda: fn(ctx, state), ctx["sem"])
                self.store.audit(
                    STEP_AGENT[step],
                    f"step.{step}",
                    ctx["cycle_id"],
                    {"name": STEPS[step], "seconds": round(time.time() - started, 3)},
                )
                return out
            except CycleCancelled:
                raise
            except Exception:
                if attempt + 1 >= attempts:
                    raise
                self.store.audit(STEP_AGENT[step], "step.retry", ctx["cycle_id"], {"step": step})
        raise AssertionError("unreachable")

    # steps -------------------------------------------------------------------
    def _step1(self, ctx: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
        bars = ctx["bars"]
        if len(bars) > self.limits.max_bars:
            raise ValueError(f"dataset has {len(bars)} bars; the limit is {self.limits.max_bars}")
        return {
            "rows": len(bars),
            "instrument": bars.instrument,
            "timeframe": bars.timeframe,
            "series": bars.series,
            "data_mode": "offline_historical",
            "start": int(bars.t[0]),
            "end": int(bars.t[-1]),
        }

    def _step2(self, ctx: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
        cfg: CycleConfig = ctx["config"]
        manifest = self.datasets.get(cfg.dataset_id, cfg.version).manifest
        q = manifest["quality"]
        return {
            "accepted": bool(manifest["accepted"]),
            "score": q["score"],
            "critical": [i["code"] for i in q["issues"] if i["severity"] == "critical"],
            "warnings": [i["code"] for i in q["issues"] if i["severity"] == "warning"],
        }

    def _step3(self, ctx: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
        bars = ctx["bars"]
        probe = bars.slice(0, min(len(bars), 1500))
        leaks = {n: data_quality.check_lookahead(f, probe) for n, f in FEATURES.items()}
        bad = {k: v for k, v in leaks.items() if v}
        if bad:
            raise ValueError(f"features with look-ahead: {sorted(bad)}")
        return {"features_checked": sorted(leaks), "lookahead": []}

    def _step4(self, ctx: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
        cfg: CycleConfig = ctx["config"]
        bars = ctx["bars"]
        htf = (
            cfg.higher_timeframe
            if cfg.higher_timeframe and _bigger(cfg.higher_timeframe, bars.timeframe)
            else None
        )
        res = chart.analyze(
            bars, horizon=cfg.horizon, seed=cfg.seed, higher_timeframe=htf, n_perm=0
        )
        records = [p.to_dict(max_occurrences=50) for p in res["patterns"]]
        for r in records:
            self.store.save_pattern(jsonable(r))
        return {k: v for k, v in res.items() if k != "patterns"} | {
            "patterns": [
                {
                    "pattern_id": r["pattern_id"],
                    "name": r["name"],
                    "confidence": r["confidence"],
                    "significance": r["significance"],
                    "occurrence_count": r["occurrence_count"],
                    "evidence": r["evidence"],
                }
                for r in records
            ]
        }

    def _step5(self, ctx: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
        cfg: CycleConfig = ctx["config"]
        return discovery.discover(ctx["bars"], seed=cfg.seed, horizon=cfg.horizon, n_perm=0)

    def _step6(self, ctx: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
        bars = ctx["bars"]
        r = log_returns(bars.close)
        data = {
            "return": r,
            "abs_return": np.abs(r),
            "range_change": np.diff(
                np.log(np.maximum(bars.high - bars.low, 1e-12)), prepend=np.nan
            ),
        }
        if np.any(bars.volume > 0):
            data["volume_change"] = np.diff(np.log(np.maximum(bars.volume, 1e-9)), prepend=np.nan)
        reg = chart.regimes(bars)["volatility"]
        return causal.analyze(data, regimes=reg)

    def _step7(self, ctx: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
        res = state["results"]
        hyps = []
        for p in res["4"]["patterns"]:
            if p["confidence"] in ("moderate", "high"):
                hyps.append(
                    {"source": "chart", "ref": p["pattern_id"], "name": p["name"], "pattern": p}
                )
        for c in res["5"]["accepted"]:
            hyps.append(
                {
                    "source": "discovery",
                    "ref": c["candidate_id"],
                    "name": c["description"],
                    "candidate": c,
                }
            )
        causal_notes = [
            f"{r['cause']} -> {r['effect']} (lag {r['lag']}): {r['claim']}"
            for r in res["6"].get("relations", [])
            if r["claim"] in ("predictive", "causal_candidate")
        ]
        return {
            "hypotheses": hyps,
            "causal_notes": causal_notes,
            "note": "causal findings are recorded as research notes, "
            "not converted to trading rules",
        }

    def _step8(self, ctx: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
        bars = ctx["bars"]
        cfg: CycleConfig = ctx["config"]
        split = discovery.chrono_split(len(bars))
        proposals = generation.from_patterns(
            [h["pattern"] for h in state["results"]["7"]["hypotheses"] if h["source"] == "chart"],
            seed=cfg.seed,
        )
        proposals += generation.from_discovery(
            [
                h["candidate"]
                for h in state["results"]["7"]["hypotheses"]
                if h["source"] == "discovery"
            ],
            bars,
            split,
            seed=cfg.seed,
        )
        kept, dup, known = [], 0, []
        seen = set()
        for p in proposals:
            fp = p.fingerprint
            if fp in seen:
                dup += 1
                continue
            seen.add(fp)
            hit = self.store.known_failure(fp, bars.instrument, bars.timeframe, int(bars.t[-1]))
            if hit:
                known.append({"fingerprint": fp, "reason": hit["failure_reason"]})
                continue
            kept.append({"spec": p.spec, "method": p.method, "parents": p.parents, "seed": p.seed})
        return {"from_hypotheses": kept, "duplicates_removed": dup, "skipped_known_failures": known}

    def _step9(self, ctx: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
        items = state["results"]["8"]["from_hypotheses"]
        # Simpler rules first: fewer conditions are less likely to be overfit.
        ranked = sorted(items, key=lambda p: complexity(p["spec"]))
        return {
            "queue": ranked[: self.limits.max_strategies],
            "dropped": max(0, len(ranked) - self.limits.max_strategies),
        }

    async def _step10(self, ctx: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
        cfg: CycleConfig = ctx["config"]
        bars = ctx["bars"]
        split = discovery.chrono_split(len(bars))
        costs = Costs(**cfg.costs)

        def skip(fp: str) -> bool:
            return (
                self.store.known_failure(fp, bars.instrument, bars.timeframe, int(bars.t[-1]))
                is not None
            )

        def run(name: str) -> list[dict[str, Any]]:
            if ctx["cancel"].is_set():
                return []
            if name == "bayesian_optimization":
                props = generation.bayesian_optimize(
                    bars,
                    generation.DEFAULT_TEMPLATE,
                    generation.DEFAULT_SPACE,
                    iterations=12,
                    seed=cfg.seed,
                    split=split,
                    costs=costs,
                    skip=skip,
                )
            elif name == "evolution_strategy":
                props = generation.evolution_strategy(
                    bars,
                    generation.DEFAULT_TEMPLATE,
                    generation.DEFAULT_SPACE,
                    generations=3,
                    seed=cfg.seed,
                    split=split,
                    costs=costs,
                    skip=skip,
                )
            elif name == "genetic":
                props = generation.genetic(
                    bars,
                    population=12,
                    generations=3,
                    seed=cfg.seed,
                    split=split,
                    costs=costs,
                    skip=skip,
                )
            elif name == "rule_based":
                props = generation.rule_based(
                    bars, n=12, seed=cfg.seed, split=split, costs=costs, skip=skip
                )
            else:
                props = generation.GENERATORS[name](
                    bars, seed=cfg.seed, split=split, costs=costs, skip=skip
                )
            return [
                {
                    "spec": p.spec,
                    "method": p.method,
                    "parents": p.parents,
                    "seed": p.seed,
                    "train_score": p.train_score,
                }
                for p in props[:5]
            ]

        results = await asyncio.gather(
            *(self._call(lambda n=n: run(n), ctx["sem"]) for n in cfg.generators),
            return_exceptions=True,
        )
        generated, errors = [], {}
        for name, out in zip(cfg.generators, results, strict=True):
            if isinstance(out, BaseException):
                errors[name] = f"{type(out).__name__}: {out}"
            else:
                generated.extend(out)
        if ctx["cancel"].is_set():
            raise CycleCancelled()
        queue = state["results"]["9"]["queue"] + generated
        unique = {}
        for p in queue:
            unique.setdefault(generation.fingerprint(p["spec"]), p)
        return {
            "candidates": list(unique.values())[: self.limits.max_strategies],
            "generator_errors": errors,
            "per_generator": {
                n: sum(1 for g in generated if g["method"].startswith(n.split("_")[0]))
                for n in cfg.generators
            },
        }

    def _step11(self, ctx: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
        cfg: CycleConfig = ctx["config"]
        bars = ctx["bars"]
        split = discovery.chrono_split(len(bars))
        costs = Costs(**cfg.costs)
        out = []
        for c in state["results"]["10"]["candidates"]:
            if ctx["cancel"].is_set():
                raise CycleCancelled()
            fp = generation.fingerprint(c["spec"])
            self.store.register_strategy(
                genome=c["spec"],
                version_id=fp,
                method=c["method"],
                seed=c["seed"],
                complexity=complexity(c["spec"]),
                parents=c["parents"],
                created_by="strategy_generation",
            )
            res = run_backtest(
                bars, c["spec"], costs=costs, start=split.train.start, stop=split.train.stop
            )
            if self.store.status(fp) == "draft":
                self.store.transition(
                    fp, "backtested", "quantitative_validation", {"train": res.metrics}
                )
            self.store.record_experiment(
                kind="backtest_train",
                subject=fp,
                dataset=res.dataset,
                dataset_hash=bars.content_hash(),
                series=bars.series,
                split=split.to_dict(),
                params={"costs": cfg.costs, "spec": c["spec"]},
                seed=c["seed"],
                metrics=res.metrics,
                verdict="recorded",
                reasons=[],
                agent="quantitative_validation",
            )
            out.append(
                {
                    "fingerprint": fp,
                    "method": c["method"],
                    "train": res.metrics,
                    "result_hash": res.result_hash,
                }
            )
        return {"backtested": out}

    def _step12(self, ctx: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
        cfg: CycleConfig = ctx["config"]
        bars = ctx["bars"]
        split = discovery.chrono_split(len(bars))
        costs = Costs(**cfg.costs)
        specs = {generation.fingerprint(c["spec"]): c for c in state["results"]["10"]["candidates"]}
        rows = []
        train_sr = [b["train"]["sharpe"] for b in state["results"]["11"]["backtested"]]
        for b in state["results"]["11"]["backtested"]:
            fp = b["fingerprint"]
            spec = specs[fp]["spec"]
            val = run_backtest(
                bars, spec, costs=costs, start=split.validation.start, stop=split.validation.stop
            )
            test = run_backtest(
                bars, spec, costs=costs, start=split.test.start, stop=split.test.stop
            )
            r = np.array([t.r_multiple for t in val.trades + test.trades])
            _, p = stats.one_sample_t(r) if len(r) >= 3 else (0.0, 1.0)
            rows.append(
                {
                    "fingerprint": fp,
                    "spec": spec,
                    "method": specs[fp]["method"],
                    "validation": val.metrics,
                    "test": test.metrics,
                    "oos_trades": int(len(r)),
                    "p_value": float(p),
                    "oos_mean_r": float(r.mean()) if len(r) else 0.0,
                }
            )
        qs = stats.benjamini_hochberg([row["p_value"] for row in rows])
        n_trials = max(1, len(rows))
        eff_trials = self._effective_trials(
            bars, [specs[r["fingerprint"]]["spec"] for r in rows], split, costs
        )
        # Deflated Sharpe works in per-bar units; metrics hold annualised Sharpe.
        per_year = 260 * 86400 / bars.step
        sr_var = float(np.var(np.array(train_sr) / np.sqrt(per_year))) if len(train_sr) > 1 else 0.0
        validated = []
        for row, q in zip(rows, qs, strict=True):
            row["q_value"] = float(q)
            reasons = []
            if row["validation"]["sharpe"] <= 0:
                reasons.append("validation Sharpe <= 0")
            if row["test"]["sharpe"] <= 0:
                reasons.append("test Sharpe <= 0")
            if row["oos_trades"] < 20:
                reasons.append(f"only {row['oos_trades']} out-of-sample trades")
            if row["oos_mean_r"] <= 0:
                reasons.append("out-of-sample mean R <= 0")
            if q >= 0.05:
                reasons.append(
                    f"out-of-sample mean R not significant after BH over {n_trials} "
                    f"strategies (q={q:.3f})"
                )
            row["verdict"] = "validated" if not reasons else "rejected"
            row["reasons"] = reasons
            fp = row["fingerprint"]
            if self.store.status(fp) == "backtested":
                self.store.transition(
                    fp,
                    row["verdict"],
                    "quantitative_validation",
                    {"q_value": q, "reasons": reasons},
                )
            self.store.record_experiment(
                kind="validation",
                subject=fp,
                dataset=f"{cfg.dataset_id}@{cfg.version}",
                dataset_hash=bars.content_hash(),
                series=bars.series,
                split=split.to_dict(),
                params={"costs": cfg.costs, "trials": n_trials, "train_sharpe_var": sr_var},
                seed=cfg.seed,
                metrics={
                    "validation": row["validation"],
                    "test": row["test"],
                    "q_value": q,
                    "p_value": row["p_value"],
                },
                verdict=row["verdict"],
                reasons=reasons,
                agent="quantitative_validation",
            )
            if row["verdict"] == "validated":
                validated.append(row)
        return {
            "rows": [{k: v for k, v in r.items() if k != "spec"} for r in rows],
            "validated": [r["fingerprint"] for r in validated],
            "trials": n_trials,
            "effective_trials": eff_trials,
            "train_sharpe_var": sr_var,
        }

    @staticmethod
    def _effective_trials(
        bars: Any, specs: list[dict[str, Any]], split: Any, costs: Costs
    ) -> float:
        """N / (1 + (N - 1) * mean pairwise correlation) of train return streams.

        Generators produce near-duplicates (mutations, nearby parameters); they
        are not independent tries, and counting them as such would make the
        deflated Sharpe test reject every strategy regardless of evidence.
        """
        n = len(specs)
        if n < 2:
            return float(max(1, n))
        streams = []
        for spec in specs:
            res = run_backtest(
                bars, spec, costs=costs, start=split.train.start, stop=split.train.stop
            )
            rets, _ = portfolio.returns_and_positions(res, len(bars))
            streams.append(rets[split.train])
        mat = np.array(streams)
        mat = mat[mat.std(axis=1) > 0]
        if len(mat) < 2:
            return float(n)
        corr = np.corrcoef(mat)
        rho = float(np.clip(corr[np.triu_indices(len(mat), 1)].mean(), 0.0, 1.0))
        return float(n / (1 + (n - 1) * rho))

    async def _step13(self, ctx: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
        cfg: CycleConfig = ctx["config"]
        bars = ctx["bars"]
        specs = {
            generation.fingerprint(c["spec"]): c["spec"]
            for c in state["results"]["10"]["candidates"]
        }
        res12 = state["results"]["12"]
        targets = res12["validated"][: self.limits.adversarial_top]

        def attack(fp: str) -> dict[str, Any]:
            return adversarial.attack(
                bars,
                specs[fp],
                costs=Costs(**cfg.costs),
                seed=cfg.seed,
                trials=max(1, round(res12["effective_trials"])),
                trial_sharpe_var=res12["train_sharpe_var"],
                monte_carlo_runs=500,
            )

        reports = await asyncio.gather(
            *(self._call(lambda fp=fp: attack(fp), ctx["sem"]) for fp in targets)
        )
        out = []
        for fp, rep in zip(targets, reports, strict=True):
            status = (
                "adversarial_survived" if rep["verdict"] == "survived" else "adversarial_broken"
            )
            if self.store.status(fp) == "validated":
                self.store.transition(
                    fp,
                    status,
                    "adversarial_testing",
                    {"report_hash": rep["report_hash"], "failed": rep["failed"]},
                )
            self.store.record_experiment(
                kind="adversarial",
                subject=fp,
                dataset=rep["dataset"],
                dataset_hash=bars.content_hash(),
                series=bars.series,
                split={},
                params={"costs": cfg.costs},
                seed=cfg.seed,
                metrics={"tests": rep["tests"]},
                verdict=rep["verdict"],
                reasons=rep["failed"],
                agent="adversarial_testing",
            )
            out.append(
                {
                    "fingerprint": fp,
                    "verdict": rep["verdict"],
                    "failed": rep["failed"],
                    "report_hash": rep["report_hash"],
                }
            )
        return {"reports": out, "not_attacked": max(0, len(res12["validated"]) - len(targets))}

    def _step14(self, ctx: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
        cfg: CycleConfig = ctx["config"]
        bars = ctx["bars"]
        specs = {
            generation.fingerprint(c["spec"]): c["spec"]
            for c in state["results"]["10"]["candidates"]
        }
        out = {}
        for rep in state["results"]["13"]["reports"]:
            if rep["verdict"] != "survived":
                continue
            res = run_backtest(bars, specs[rep["fingerprint"]], costs=Costs(**cfg.costs))
            r = np.array([t.r_multiple for t in res.trades])
            win = float(np.mean(r > 0)) if len(r) else 0.0
            avg_w = float(r[r > 0].mean()) if np.any(r > 0) else 0.0
            avg_l = float(-r[r < 0].mean()) if np.any(r < 0) else 1.0
            kelly = win - (1 - win) / (avg_w / avg_l) if avg_w > 0 else 0.0
            out[rep["fingerprint"]] = {
                "max_drawdown": res.metrics["max_drawdown"],
                "cvar95_per_bar": res.metrics["cvar95_per_bar"],
                "max_consecutive_losses": res.metrics["max_consecutive_losses"],
                "kelly_fraction": kelly,
                "suggested_risk_per_trade": float(min(0.01, max(0.0, kelly / 4) * 0.1)),
                "note": "research sizing only; capped at 1% per trade and "
                "a quarter of a tenth of Kelly",
            }
        return {"risk": out}

    def _step15(self, ctx: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
        cfg: CycleConfig = ctx["config"]
        bars = ctx["bars"]
        specs = {
            generation.fingerprint(c["spec"]): c["spec"]
            for c in state["results"]["10"]["candidates"]
        }
        pool = list(state["results"]["14"]["risk"]) or state["results"]["12"]["validated"]
        if len(pool) < 2:
            return {"skipped": "fewer than two surviving strategies"}
        rets, pos = {}, {}
        for fp in pool[:8]:
            res = run_backtest(bars, specs[fp], costs=Costs(**cfg.costs))
            rets[fp], pos[fp] = portfolio.returns_and_positions(res, len(bars))
        return portfolio.analyze(
            rets,
            pos,
            instruments={fp: bars.instrument for fp in pool},
            per_year=260 * 86400 / bars.step,
        )

    def _step16(self, ctx: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
        cfg: CycleConfig = ctx["config"]
        bars = ctx["bars"]
        res = state["results"]
        specs = {generation.fingerprint(c["spec"]): c for c in res["10"]["candidates"]}
        negatives = 0
        failed_adv = {
            r["fingerprint"]: r for r in res["13"]["reports"] if r["verdict"] != "survived"
        }
        for row in res["12"]["rows"]:
            fp = row["fingerprint"]
            reasons = row["reasons"] or (
                ["adversarial: " + ", ".join(failed_adv[fp]["failed"])] if fp in failed_adv else []
            )
            if not reasons:
                continue
            spec = specs[fp]
            self.store.add_negative(
                fingerprint=fp,
                kind="strategy",
                hypothesis=json.dumps(spec["spec"], sort_keys=True)[:2000],
                method=spec["method"],
                instrument=bars.instrument,
                timeframe=bars.timeframe,
                dataset=f"{cfg.dataset_id}@{cfg.version}",
                data_end=int(bars.t[-1]),
                failure_reason="; ".join(reasons),
                failed_tests=reasons,
                metrics={
                    "validation": row["validation"],
                    "test": row["test"],
                    "q_value": row["q_value"],
                },
                conditions={"costs": cfg.costs, "seed": cfg.seed, "horizon": cfg.horizon},
                agent="research_supervisor",
                tags=[spec["method"], bars.series],
            )
            negatives += 1
        for p in res["4"]["patterns"]:
            if p["confidence"] == "none" and p["evidence"]:
                fp = p["pattern_id"]
                if (
                    self.store.known_failure(fp, bars.instrument, bars.timeframe, int(bars.t[-1]))
                    is None
                ):
                    self.store.add_negative(
                        fingerprint=fp,
                        kind="pattern",
                        hypothesis=f"{p['name']} has a forward edge",
                        method="chart_intelligence",
                        instrument=bars.instrument,
                        timeframe=bars.timeframe,
                        dataset=f"{cfg.dataset_id}@{cfg.version}",
                        data_end=int(bars.t[-1]),
                        failure_reason=f"{p['significance']}: q={p['evidence'].get('q_value')}",
                        failed_tests=[p["significance"]],
                        metrics=p["evidence"],
                        conditions={"horizon": cfg.horizon},
                        agent="chart_research",
                        tags=["pattern", p["name"], bars.series],
                    )
                    negatives += 1
        survivors = [r["fingerprint"] for r in res["13"]["reports"] if r["verdict"] == "survived"]
        summary = {
            "dataset": f"{cfg.dataset_id}@{cfg.version}",
            "series": bars.series,
            "data_mode": "offline_historical",
            "patterns_tested": len(res["4"]["patterns"]),
            "patterns_confident": sum(
                1 for p in res["4"]["patterns"] if p["confidence"] in ("moderate", "high")
            ),
            "discovery_tested": res["5"]["tested"],
            "discovery_accepted": len(res["5"]["accepted"]),
            "causal_candidates": sum(
                1 for r in res["6"].get("relations", []) if r["claim"] == "causal_candidate"
            ),
            "strategies_tested": len(res["12"]["rows"]),
            "strategies_validated": len(res["12"]["validated"]),
            "adversarial_survivors": survivors,
            "negative_records_added": negatives,
            "live_trading": "not available: research never promotes; "
            "a human can nominate a paper candidate",
        }
        summary["report_hash"] = hashlib.sha256(
            json.dumps(jsonable(summary), sort_keys=True).encode()
        ).hexdigest()[:24]
        if bars.series == "synthetic":
            summary["warning"] = (
                "synthetic series: results show the pipeline works, not that a market edge exists"
            )
        return summary


def _bigger(a: str, b: str) -> bool:
    from research.discovery.bars import timeframe_seconds

    return (
        timeframe_seconds(a) > timeframe_seconds(b)
        and timeframe_seconds(a) % timeframe_seconds(b) == 0
    )
