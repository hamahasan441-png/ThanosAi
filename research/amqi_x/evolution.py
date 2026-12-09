"""Autonomous strategy discovery: multi-objective, quality-diverse, candidates only.

Builds on the Phase 08 Strategy DNA (``strategy``), its mutation and
crossover operators (``generation``) and the one backtester. Nothing here
writes a second simulator.

* Selection is NSGA-II style over five objectives measured on the training
  split only: Sharpe, max drawdown, trade sufficiency, sub-period
  consistency and complexity. Profit alone never wins.
* A MAP-Elites archive keeps the best rule per behaviour cell (side, holding
  time, exposure) so the search does not collapse onto one idea.
* Duplicates (same fingerprint) and near-duplicates (entry bars overlap with
  Jaccard >= 0.8) are removed; complexity is capped.
* Survivors are checked on the validation split, the trial ledger counts
  every configuration evaluated, the deflated Sharpe uses that count and the
  population's Sharpe variance, and PBO is computed by CSCV over the final
  population. The test split and the sealed holdout are not read here.
* Results are registered as ``draft`` strategy versions with their lineage.
  Promotion is not available from this module; ``live`` is refused by the
  store itself.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from research.amqi_x import rigor
from research.amqi_x.knowledge import KnowledgeStore, digest
from research.amqi_x.study import StudyContext
from research.discovery.backtest import BacktestResult, Costs, run_backtest
from research.discovery.discovery import chrono_split
from research.discovery.generation import _crossover, _mutate, _random_spec
from research.discovery.strategy import (
    Context,
    StrategyError,
    complexity,
    fingerprint,
    validate,
)

VERSION = "12.0"
MAX_COMPLEXITY = 8
MIN_TRADES = 20
NEAR_DUPLICATE = 0.8
MAX_POPULATION = 48
MAX_GENERATIONS = 10
OBJECTIVES = ("sharpe", "neg_drawdown", "trade_sufficiency", "consistency", "simplicity")


@dataclass
class Individual:
    spec: dict[str, Any]
    parents: list[str]
    origin: str
    generation: int
    objectives: dict[str, float] = field(default_factory=dict)
    metrics: dict[str, float] = field(default_factory=dict)
    entries: frozenset[int] = frozenset()
    cell: tuple[str, str, str] = ("", "", "")
    rank: int = 0
    crowding: float = 0.0

    @property
    def fp(self) -> str:
        return fingerprint(self.spec)


def _objectives(res: BacktestResult, spec: dict[str, Any], start: int, stop: int) -> dict:
    m = res.metrics
    r = [t.r_multiple for t in res.trades]
    thirds = np.array_split(np.arange(start, stop), 3)
    signs = []
    for part in thirds:
        rr = [t.r_multiple for t in res.trades if part[0] <= t.signal_index <= part[-1]]
        if len(rr) >= 5:
            signs.append(np.sign(np.mean(rr)))
    overall = np.sign(np.mean(r)) if r else 0
    consistency = float(np.mean([s == overall for s in signs])) if signs and overall else 0.0
    sharpe = float(m["sharpe"]) if np.isfinite(m["sharpe"]) else -10.0
    return {
        "sharpe": sharpe if m["trades"] >= MIN_TRADES else -10.0,
        "neg_drawdown": -float(m["max_drawdown"]),
        "trade_sufficiency": float(min(1.0, m["trades"] / 50)),
        "consistency": consistency,
        "simplicity": -float(complexity(spec)),
    }


def _cell(res: BacktestResult, spec: dict[str, Any]) -> tuple[str, str, str]:
    side = "long" if "long_when" in spec else "short"
    held = res.metrics.get("avg_bars_held", 0.0)
    hold = "short" if held < 5 else ("medium" if held < 20 else "long")
    exp = res.metrics.get("exposure", 0.0)
    expo = "sparse" if exp < 0.05 else ("moderate" if exp < 0.25 else "dense")
    return side, hold, expo


def _dominates(a: dict[str, float], b: dict[str, float]) -> bool:
    ge = all(a[k] >= b[k] for k in OBJECTIVES)
    gt = any(a[k] > b[k] for k in OBJECTIVES)
    return ge and gt


def nondominated_sort(pop: list[Individual]) -> list[list[Individual]]:
    fronts: list[list[Individual]] = []
    dominated: dict[int, list[int]] = {i: [] for i in range(len(pop))}
    count = [0] * len(pop)
    for i, a in enumerate(pop):
        for j, b in enumerate(pop):
            if i == j:
                continue
            if _dominates(a.objectives, b.objectives):
                dominated[i].append(j)
            elif _dominates(b.objectives, a.objectives):
                count[i] += 1
    current = [i for i in range(len(pop)) if count[i] == 0]
    rank = 0
    while current:
        fronts.append([pop[i] for i in current])
        for i in current:
            pop[i].rank = rank
        nxt = []
        for i in current:
            for j in dominated[i]:
                count[j] -= 1
                if count[j] == 0:
                    nxt.append(j)
        current = nxt
        rank += 1
    return fronts


def _crowding(front: list[Individual]) -> None:
    for ind in front:
        ind.crowding = 0.0
    if len(front) <= 2:
        for ind in front:
            ind.crowding = math.inf
        return
    for k in OBJECTIVES:
        front.sort(key=lambda x: x.objectives[k])
        lo, hi = front[0].objectives[k], front[-1].objectives[k]
        front[0].crowding = front[-1].crowding = math.inf
        if hi == lo:
            continue
        for i in range(1, len(front) - 1):
            front[i].crowding += (front[i + 1].objectives[k] - front[i - 1].objectives[k]) / (
                hi - lo
            )


def _jaccard(a: frozenset[int], b: frozenset[int]) -> float:
    if not a and not b:
        return 1.0
    return len(a & b) / max(1, len(a | b))


def evolve(
    ctx: StudyContext,
    *,
    population: int = 24,
    generations: int = 4,
    seed: int = 0,
    costs: Costs | None = None,
    store: KnowledgeStore | None = None,
    research_store: Any = None,
    seeds: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    population = max(4, min(population, MAX_POPULATION))
    generations = max(0, min(generations, MAX_GENERATIONS))
    rng = np.random.default_rng(seed)
    bars = ctx.research
    split = chrono_split(len(bars))
    sctx = Context(bars)
    seen: dict[str, Individual] = {}
    evaluated = 0
    skipped_negative = 0
    rejected_complexity = 0
    near_dupes = 0

    def assess(spec: dict[str, Any], parents: list[str], origin: str, gen: int):
        nonlocal evaluated, skipped_negative, rejected_complexity
        try:
            validate(spec)
        except StrategyError:
            return None
        if complexity(spec) > MAX_COMPLEXITY:
            rejected_complexity += 1
            return None
        fp = fingerprint(spec)
        if fp in seen:
            return seen[fp]
        if store is not None and store.known_failure(
            fp, ctx.instrument, ctx.timeframe, ctx.data_end
        ):
            skipped_negative += 1
            return None
        res = run_backtest(
            bars, spec, costs=costs, start=split.train.start, stop=split.train.stop, ctx=sctx
        )
        evaluated += 1
        ind = Individual(spec, parents, origin, gen)
        ind.objectives = _objectives(res, spec, split.train.start, split.train.stop)
        ind.metrics = res.metrics
        ind.entries = frozenset(t.signal_index for t in res.trades)
        ind.cell = _cell(res, spec)
        if store is not None:
            store.add_trial(
                family="strategy",
                config_hash=fp,
                dataset=ctx.label,
                statistic=ind.objectives["sharpe"],
                p_value=None,
                n=int(res.metrics["trades"]),
                signature=sorted(ind.entries)[:256],
            )
        seen[fp] = ind
        return ind

    pop: list[Individual] = []
    for s in seeds or []:
        ind = assess(s, [], "seeded", 0)
        if ind is not None:
            pop.append(ind)
    while len(pop) < population and evaluated < population * 4:
        ind = assess(_random_spec(rng), [], "random", 0)
        if ind is not None and ind not in pop:
            pop.append(ind)
    archive: dict[tuple[str, str, str], Individual] = {}

    def to_archive(ind: Individual) -> None:
        cur = archive.get(ind.cell)
        if cur is None or ind.objectives["sharpe"] > cur.objectives["sharpe"]:
            archive[ind.cell] = ind

    for ind in pop:
        to_archive(ind)
    history = []
    for gen in range(1, generations + 1):
        fronts = nondominated_sort(pop)
        for f in fronts:
            _crowding(f)
        parents = sorted(pop, key=lambda x: (x.rank, -x.crowding))[: max(2, population // 2)]
        children = []
        attempts = 0
        while len(children) < population and attempts < population * 4:
            attempts += 1
            a, b = (parents[int(rng.integers(len(parents)))] for _ in range(2))
            if rng.random() < 0.5:
                spec, origin, par = _crossover(a.spec, b.spec, rng), "crossover", [a.fp, b.fp]
            else:
                spec, origin, par = _mutate(a.spec, rng), "mutation", [a.fp]
            ind = assess(spec, par, origin, gen)
            if ind is not None and ind.generation == gen:
                children.append(ind)
                to_archive(ind)
        merged = {i.fp: i for i in pop + children}
        cand = list(merged.values())
        fronts = nondominated_sort(cand)
        nxt: list[Individual] = []
        for f in fronts:
            _crowding(f)
            for ind in sorted(f, key=lambda x: -x.crowding):
                if any(_jaccard(ind.entries, o.entries) >= NEAR_DUPLICATE for o in nxt):
                    near_dupes += 1
                    continue
                nxt.append(ind)
                if len(nxt) >= population:
                    break
            if len(nxt) >= population:
                break
        pop = nxt
        history.append(
            {
                "generation": gen,
                "children": len(children),
                "front0": sum(1 for i in pop if i.rank == 0),
                "best_train_sharpe": max(i.objectives["sharpe"] for i in pop),
            }
        )
    fronts = nondominated_sort(pop)
    front0 = fronts[0] if fronts else []
    members = {i.fp: i for i in front0 + list(archive.values())}
    final = list(members.values())
    # Validation-split check and population-level overfitting diagnostics.
    vstart, vstop = split.validation.start, split.validation.stop
    perf_cols = []
    val_sr = []
    for ind in final:
        vres = run_backtest(bars, ind.spec, costs=costs, start=vstart, stop=vstop, ctx=sctx)
        ind.metrics = {**ind.metrics, **{f"validation_{k}": v for k, v in vres.metrics.items()}}
        full = run_backtest(
            bars, ind.spec, costs=costs, start=split.train.start, stop=vstop, ctx=sctx
        )
        eq = np.nan_to_num(full.equity, nan=np.nan)
        eq = eq[np.isfinite(eq)]
        rets = np.diff(eq) / eq[:-1] if len(eq) > 1 else np.zeros(1)
        perf_cols.append(rets)
        sd = rets.std(ddof=1) if len(rets) > 1 else 0.0
        val_sr.append(float(rets.mean() / sd) if sd > 0 else 0.0)
    pbo = {"pbo": None, "reason": "fewer than 2 survivors"}
    if len(perf_cols) >= 2:
        t = min(len(c) for c in perf_cols)
        pbo = rigor.pbo(np.column_stack([c[:t] for c in perf_cols]))
    sr_var = float(np.var(val_sr)) if len(val_sr) > 1 else 0.0
    trials = evaluated
    if store is not None:
        trials = max(trials, store.trial_summary(dataset=ctx.label, family="strategy")["effective"])
    candidates = []
    for ind, col in zip(final, perf_cols, strict=True):
        dsr = rigor.deflated_sharpe(col, trials, sr_var)
        vm = ind.metrics
        reasons = []
        status = "candidate"
        if vm.get("validation_trades", 0) < MIN_TRADES / 2:
            status = "requires_more_data"
            reasons.append(f"{int(vm.get('validation_trades', 0))} validation trades")
        elif vm.get("validation_sharpe", 0) <= 0:
            status = "rejected"
            reasons.append("non-positive Sharpe on the validation split")
        if dsr.get("dsr") is not None and dsr["dsr"] < 0.95 and status == "candidate":
            status = "inconclusive"
            reasons.append(f"deflated Sharpe probability {dsr['dsr']:.2f} < 0.95 over {trials}")
        if pbo.get("pbo") is not None and pbo["pbo"] >= 0.5 and status == "candidate":
            status = "inconclusive"
            reasons.append(f"population PBO {pbo['pbo']:.2f}: selection is likely overfit")
        if ctx.series == "synthetic":
            reasons.append("synthetic series: calibration only")
            if status == "candidate":
                status = "inconclusive"
        registered = None
        if research_store is not None and status in ("candidate", "inconclusive"):
            registered = research_store.register_strategy(
                genome=ind.spec,
                version_id=ind.fp,
                method=f"amqi_x_{ind.origin}",
                seed=seed,
                complexity=complexity(ind.spec),
                parents=ind.parents,
                created_by="amqi_x",
            )
        if store is not None and status == "rejected":
            store.record_negative(
                fingerprint=ind.fp,
                kind="strategy",
                hypothesis=f"evolved rule {ind.fp[:12]}",
                method=f"amqi_x_{ind.origin}",
                instrument=ctx.instrument,
                timeframe=ctx.timeframe,
                dataset=ctx.label,
                data_end=ctx.data_end,
                reason="; ".join(reasons)[:500],
                failed_tests=["validation_split"],
                metrics=vm,
                conditions={"spec": ind.spec},
            )
        candidates.append(
            {
                "fingerprint": ind.fp,
                "spec": ind.spec,
                "status": status,
                "reasons": reasons,
                "origin": ind.origin,
                "generation": ind.generation,
                "parents": ind.parents,
                "pareto_rank": ind.rank,
                "behaviour_cell": list(ind.cell),
                "objectives": ind.objectives,
                "metrics": vm,
                "deflated_sharpe": dsr,
                "complexity": complexity(ind.spec),
                "registered_as": None
                if registered is None
                else {
                    "version_id": registered.get("version_id"),
                    "status": registered.get("status"),
                },
            }
        )
    order = {"candidate": 0, "inconclusive": 1, "requires_more_data": 2, "rejected": 3}
    candidates.sort(key=lambda c: (order[c["status"]], c["pareto_rank"]))
    return {
        **ctx.head(),
        "version": VERSION,
        "config_hash": digest({"population": population, "generations": generations, "seed": seed}),
        "objectives": list(OBJECTIVES),
        "evaluated": evaluated,
        "skipped_negative_knowledge": skipped_negative,
        "rejected_complexity": rejected_complexity,
        "near_duplicates_removed": near_dupes,
        "archive_cells": len(archive),
        "history": history,
        "pbo": pbo,
        "trials_for_deflation": trials,
        "candidates": candidates,
        "promotion": "none: results are draft strategy versions; live is refused by the store",
        "splits_used": ["train (selection)", "validation (check)"],
    }


def retirement_proposals(
    store: KnowledgeStore, ctx: StudyContext, *, costs: Costs | None = None
) -> list[dict[str, Any]]:
    """Propose retiring stored candidates that no longer hold on newer data.

    A proposal is a record, not an action: nothing is deleted or demoted.
    """
    out = []
    bars = ctx.research
    sctx = Context(bars)
    for rec in store.records(kind="strategy_candidate", instrument=ctx.instrument, limit=200):
        spec = rec["payload"].get("spec")
        end = rec["data_end"]
        if not spec or rec["timeframe"] != ctx.timeframe:
            continue
        start = int(np.searchsorted(bars.t, end, side="right"))
        if len(bars) - start < 200:
            continue
        res = run_backtest(bars, spec, costs=costs, start=start, stop=len(bars), ctx=sctx)
        m = res.metrics
        if m["trades"] >= MIN_TRADES / 2 and m["sharpe"] <= 0:
            out.append(
                {
                    "record_id": rec["record_id"],
                    "fingerprint": rec["payload"].get("fingerprint"),
                    "reason": f"Sharpe {m['sharpe']:.2f} over {int(m['trades'])} trades on "
                    "data after the record was made",
                    "metrics": m,
                }
            )
    return out
