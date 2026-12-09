"""Experiment manager around the Phase 08 discovery engine.

An experiment names exact dataset versions, strategy specs, parameters,
execution assumptions, windows and a seed. Its config hash covers all of
them plus the code version, so a second experiment with the same hash is a
*repeat*: it is linked to the first and is not counted as another trial.

Work is split into units (one backtest window, one adversarial suite, one
portfolio aggregation). ``step`` runs units until its time budget and
checkpoints after each, so a Phase 10 workflow task can drive it with
Pending/poll. Every backtest goes through ``research.discovery.backtest``;
robustness uses ``research.discovery.adversarial``; portfolio work uses
``research.discovery.portfolio``. No second backtester exists here.
"""

from __future__ import annotations

import copy
import itertools
import platform
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np

from research.discovery import adversarial, portfolio
from research.discovery.backtest import BacktestResult, Costs, run_backtest
from research.discovery.bars import Bars
from research.discovery.data_quality import DataRejected
from research.discovery.datasets import DatasetError, DatasetStore
from research.discovery.discovery import chrono_split
from research.discovery.store import code_version
from research.discovery.strategy import StrategyError, fingerprint, validate
from research.quant import analytics, instruments, quality
from research.quant.store import QuantStore, digest

KINDS = (
    "single",
    "multi_instrument",
    "multi_timeframe",
    "strategy_comparison",
    "parameter_sensitivity",
    "walk_forward",
    "out_of_sample",
    "robustness",
    "portfolio",
)
ACTIVE = ("queued", "running")
TERMINAL = ("completed", "failed", "cancelled")
EXPERIMENT_VERSION = "11.1"


class ExperimentError(ValueError):
    def __init__(
        self, code: str, message: str, status_code: int = 400, details: Any = None
    ) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code
        self.details = details


@dataclass(frozen=True)
class ExperimentLimits:
    max_datasets: int = 8
    max_strategies: int = 6
    max_units: int = 80
    max_bars_per_dataset: int = 1_500_000
    max_grid_variants: int = 40
    max_monte_carlo_runs: int = 2000
    max_concurrent_runs: int = 2
    batch_seconds: float = 40.0


def _get_path(spec: dict[str, Any], path: str) -> Any:
    cur: Any = spec
    for part in path.split("."):
        cur = cur[int(part)] if isinstance(cur, list) else cur[part]
    return cur


def _set_path(spec: dict[str, Any], path: str, value: Any) -> dict[str, Any]:
    out = copy.deepcopy(spec)
    parts = path.split(".")
    cur: Any = out
    for part in parts[:-1]:
        cur = cur[int(part)] if isinstance(cur, list) else cur[part]
    last = parts[-1]
    if isinstance(cur, list):
        cur[int(last)] = value
    else:
        if last not in cur:
            raise ExperimentError("invalid_parameter", f"parameter path {path} does not exist")
        cur[last] = value
    return out


def _costs(execution: dict[str, Any]) -> Costs:
    return Costs(
        spread=execution.get("spread"),
        slippage=float(execution.get("slippage", 0.0)),
        commission_rate=float(execution.get("commission_rate", 0.0)),
        entry_delay=int(execution.get("entry_delay", 1)),
    )


def normalise_spec(raw: dict[str, Any], limits: ExperimentLimits) -> dict[str, Any]:
    """Validate an experiment request and return its canonical form."""
    kind = raw.get("kind", "single")
    if kind not in KINDS:
        raise ExperimentError("invalid_kind", f"kind must be one of {list(KINDS)}")
    datasets = raw.get("datasets") or []
    if not datasets or len(datasets) > limits.max_datasets:
        raise ExperimentError(
            "invalid_datasets", f"between 1 and {limits.max_datasets} datasets are required"
        )
    ds = []
    for d in datasets:
        if not isinstance(d, dict) or not d.get("dataset_id") or not d.get("version"):
            raise ExperimentError(
                "invalid_datasets", "each dataset needs dataset_id and an exact version"
            )
        ds.append({"dataset_id": str(d["dataset_id"]), "version": str(d["version"])})
    if len({(d["dataset_id"], d["version"]) for d in ds}) != len(ds):
        raise ExperimentError("invalid_datasets", "a dataset version is listed twice")
    strategies = raw.get("strategies") or []
    if not strategies or len(strategies) > limits.max_strategies:
        raise ExperimentError(
            "invalid_strategies", f"between 1 and {limits.max_strategies} strategies are required"
        )
    strats = []
    for i, s in enumerate(strategies):
        spec = s.get("spec") if isinstance(s, dict) else None
        try:
            validate(spec)  # type: ignore[arg-type]
        except StrategyError as exc:
            raise ExperimentError("invalid_strategy", f"strategy {i}: {exc}") from exc
        strats.append(
            {
                "name": str(s.get("name") or f"strategy_{i}")[:60],
                "spec": spec,
                "fingerprint": fingerprint(spec),
            }
        )  # type: ignore[arg-type]
    execution = dict(raw.get("execution") or {})
    allowed = {
        "spread",
        "slippage",
        "commission_rate",
        "entry_delay",
        "initial_equity",
        "risk_per_trade",
    }
    if set(execution) - allowed:
        raise ExperimentError(
            "invalid_execution", f"unknown execution keys {sorted(set(execution) - allowed)}"
        )
    execution.setdefault("spread", None)
    execution.setdefault("slippage", 0.0)
    execution.setdefault("commission_rate", 0.0)
    execution.setdefault("entry_delay", 1)
    execution.setdefault("initial_equity", 10_000.0)
    execution.setdefault("risk_per_trade", 0.01)
    if execution["spread"] is not None and float(execution["spread"]) < 0:
        raise ExperimentError("invalid_execution", "spread must be >= 0")
    if not 0 < float(execution["risk_per_trade"]) <= 0.05:
        raise ExperimentError("invalid_execution", "risk_per_trade must be in (0, 0.05]")
    if not 1 <= int(execution["entry_delay"]) <= 10:
        raise ExperimentError("invalid_execution", "entry_delay must be 1..10 bars")
    split = dict(raw.get("split") or {})
    split = {
        "train": float(split.get("train", 0.6)),
        "validation": float(split.get("validation", 0.2)),
        "embargo": int(split.get("embargo", 20)),
    }
    if not (
        0.2 <= split["train"] < 0.9
        and 0.05 <= split["validation"] < 0.5
        and split["train"] + split["validation"] < 0.95
        and 0 <= split["embargo"] <= 1000
    ):
        raise ExperimentError(
            "invalid_split",
            "train in [0.2, 0.9), validation in [0.05, 0.5), "
            "train + validation < 0.95, embargo 0..1000 bars",
        )
    windows = int(raw.get("walk_forward_windows", 5))
    if not 2 <= windows <= 20:
        raise ExperimentError("invalid_windows", "walk_forward_windows must be 2..20")
    grid = raw.get("parameter_grid") or {}
    if kind == "parameter_sensitivity":
        if not grid:
            raise ExperimentError("invalid_parameter", "parameter_sensitivity needs parameter_grid")
        variants = 1
        for path, values in grid.items():
            if not isinstance(values, list) or not values:
                raise ExperimentError("invalid_parameter", f"{path} needs a list of values")
            _get_path(strats[0]["spec"], path) if _has(strats[0]["spec"], path) else _missing(path)
            variants *= len(values)
        if variants > limits.max_grid_variants:
            raise ExperimentError(
                "too_many_variants", f"{variants} variants; the limit is {limits.max_grid_variants}"
            )
    seed = int(raw.get("seed", 0))
    mc = int(raw.get("monte_carlo_runs", 500))
    if not 0 <= mc <= limits.max_monte_carlo_runs:
        raise ExperimentError(
            "invalid_monte_carlo", f"monte_carlo_runs must be 0..{limits.max_monte_carlo_runs}"
        )
    if kind in ("multi_instrument", "multi_timeframe", "portfolio") and len(ds) < 2:
        raise ExperimentError("invalid_datasets", f"{kind} needs at least two datasets")
    if kind == "strategy_comparison" and len(strats) < 2:
        raise ExperimentError(
            "invalid_strategies", "strategy_comparison needs at least two strategies"
        )
    return {
        "name": str(raw.get("name") or kind)[:120],
        "description": str(raw.get("description") or "")[:2000],
        "hypothesis": str(raw.get("hypothesis") or "")[:2000],
        "kind": kind,
        "datasets": ds,
        "strategies": strats,
        "parameter_grid": grid,
        "execution": execution,
        "split": split,
        "walk_forward_windows": windows,
        "seed": seed,
        "monte_carlo_runs": mc,
    }


def _has(spec: dict[str, Any], path: str) -> bool:
    try:
        _get_path(spec, path)
        return True
    except (KeyError, IndexError, ValueError, TypeError):
        return False


def _missing(path: str) -> None:
    raise ExperimentError(
        "invalid_parameter", f"parameter path {path} does not exist in the first strategy"
    )


def config_hash(spec: dict[str, Any], datasets: list[dict[str, Any]], code: str) -> str:
    """Deterministic over datasets (with content hashes), strategies, parameters,
    execution assumptions, windows, seed and code version."""
    return digest(
        {
            "v": EXPERIMENT_VERSION,
            "kind": spec["kind"],
            "datasets": [[d["dataset_id"], d["version"], d["content_hash"]] for d in datasets],
            "strategies": [s["fingerprint"] for s in spec["strategies"]],
            "grid": spec["parameter_grid"],
            "execution": spec["execution"],
            "split": spec["split"],
            "windows": spec["walk_forward_windows"],
            "seed": spec["seed"],
            "monte_carlo_runs": spec["monte_carlo_runs"],
            "code": code,
        }
    )


def environment(seed: int) -> dict[str, Any]:
    return {
        "python": platform.python_version(),
        "numpy": np.__version__,
        "code_version": code_version(),
        "experiment_version": EXPERIMENT_VERSION,
        "validation_version": quality.VALIDATION_VERSION,
        "seed": seed,
        "platform": platform.machine(),
    }


class ExperimentService:
    def __init__(
        self,
        store: QuantStore,
        datasets: DatasetStore,
        limits: ExperimentLimits | None = None,
        *,
        ledger: Any = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.store = store
        self.datasets = datasets
        self.limits = limits or ExperimentLimits()
        self.ledger = ledger  # research.discovery.store.ResearchStore, optional
        self.clock = clock

    # -------------------------------------------------------------- gating
    def gate(self, spec: dict[str, Any]) -> list[dict[str, Any]]:
        """Resolve and gate every dataset; raise if any fails."""
        task = (
            "spread_sensitive_research"
            if spec["execution"]["spread"] is None
            else "candle_research"
        )
        resolved, failures = [], []
        for d in spec["datasets"]:
            try:
                info = self.datasets.get(d["dataset_id"], d["version"])
            except DatasetError as exc:
                raise ExperimentError("unknown_dataset", str(exc), 404) from exc
            m = info.manifest
            if m["rows"] > self.limits.max_bars_per_dataset:
                failures.append(
                    {**d, "reason": f"{m['rows']} bars exceeds {self.limits.max_bars_per_dataset}"}
                )
                continue
            assessment = self.store.latest_assessment(d["dataset_id"], d["version"])
            if assessment is None:
                assessment = self._assess_existing(d["dataset_id"], d["version"])
            elig = assessment["eligibility"].get(
                task, {"eligible": False, "reasons": ["unknown task"]}
            )
            if not elig["eligible"]:
                failures.append(
                    {
                        **d,
                        "task": task,
                        "quality_state": assessment["state"],
                        "reason": "; ".join(elig["reasons"]) or "not eligible",
                    }
                )
                continue
            if not m.get("accepted", False):
                failures.append({**d, "reason": "Phase 08 dataset gate rejected this version"})
                continue
            resolved.append(
                {
                    **d,
                    "content_hash": m["content_hash"],
                    "assessment_id": assessment["assessment_id"],
                    "instrument": m["instrument"],
                    "timeframe": m["timeframe"],
                    "rows": m["rows"],
                    "series": m["series"],
                    "quality_state": assessment["state"],
                    "source": m["source"],
                }
            )
        if failures:
            raise ExperimentError(
                "dataset_gate_failed",
                f"{len(failures)} dataset(s) failed the research gate for {task}",
                422,
                failures,
            )
        kinds = spec["kind"]
        tfs = {r["timeframe"] for r in resolved}
        insts = {r["instrument"] for r in resolved}
        if kinds == "multi_instrument" and len(insts) < 2:
            raise ExperimentError(
                "invalid_datasets", "multi_instrument needs at least two instruments"
            )
        if kinds == "multi_timeframe" and (len(tfs) < 2 or len(insts) != 1):
            raise ExperimentError(
                "invalid_datasets", "multi_timeframe needs one instrument at two or more timeframes"
            )
        if kinds == "portfolio" and len(tfs) != 1:
            raise ExperimentError("invalid_datasets", "portfolio needs one common timeframe")
        return resolved

    def _assess_existing(self, dataset_id: str, version: str) -> dict[str, Any]:
        """Assess a dataset registered before Phase 11 (no quant assessment yet)."""
        bars = self.datasets.load(dataset_id, version, allow_rejected=True)
        try:
            inst = instruments.get(bars.instrument)
        except instruments.InstrumentError:
            inst = None
        mapping = None
        if inst is not None:
            src = bars.source.split(":")[0]
            mapping = inst.provider(src)
        record = quality.assess(bars, instrument=inst, mapping=mapping).to_dict()
        aid = self.store.add_assessment(dataset_id, version, record)
        return {"assessment_id": aid, **record}

    # -------------------------------------------------------------- create
    def create(self, raw: dict[str, Any], requested_by: str = "api") -> dict[str, Any]:
        spec = normalise_spec(raw, self.limits)
        resolved = self.gate(spec)
        code = code_version()
        chash = config_hash(spec, resolved, code)
        units = self.plan(spec, resolved)
        if len(units) > self.limits.max_units:
            raise ExperimentError(
                "too_many_units", f"{len(units)} units; the limit is {self.limits.max_units}"
            )
        full = {**spec, "resolved_datasets": resolved, "units_planned": len(units)}
        return self.store.add_experiment(
            name=spec["name"],
            kind=spec["kind"],
            config_hash=chash,
            spec=full,
            code_version=code,
            created_by=requested_by[:80],
            dependencies=[
                {
                    "dataset_id": r["dataset_id"],
                    "version": r["version"],
                    "content_hash": r["content_hash"],
                    "assessment_id": r["assessment_id"],
                }
                for r in resolved
            ],
        )

    def get(self, experiment_id: str) -> dict[str, Any]:
        exp = self.store.experiment(experiment_id)
        if exp is None:
            raise ExperimentError("unknown_experiment", f"no experiment {experiment_id}", 404)
        return exp

    def plan(self, spec: dict[str, Any], resolved: list[dict[str, Any]]) -> list[dict[str, Any]]:
        kind = spec["kind"]
        units: list[dict[str, Any]] = []
        strategies = list(range(len(spec["strategies"])))
        if kind == "parameter_sensitivity":
            keys = sorted(spec["parameter_grid"])
            for combo in itertools.product(*(spec["parameter_grid"][k] for k in keys)):
                params = dict(zip(keys, combo, strict=True))
                for di in range(len(resolved)):
                    units.append(
                        {
                            "type": "backtest",
                            "dataset": di,
                            "strategy": 0,
                            "params": params,
                            "window": "full",
                        }
                    )
            return units
        for di in range(len(resolved)):
            for si in strategies:
                if kind == "walk_forward":
                    for w in range(spec["walk_forward_windows"]):
                        units.append(
                            {
                                "type": "backtest",
                                "dataset": di,
                                "strategy": si,
                                "params": {},
                                "window": f"wf{w}",
                            }
                        )
                elif kind == "out_of_sample":
                    for w in ("train", "validation", "test"):
                        units.append(
                            {
                                "type": "backtest",
                                "dataset": di,
                                "strategy": si,
                                "params": {},
                                "window": w,
                            }
                        )
                elif kind == "robustness":
                    units.append(
                        {
                            "type": "backtest",
                            "dataset": di,
                            "strategy": si,
                            "params": {},
                            "window": "full",
                        }
                    )
                    units.append(
                        {
                            "type": "adversarial",
                            "dataset": di,
                            "strategy": si,
                            "params": {},
                            "window": "full",
                        }
                    )
                else:
                    units.append(
                        {
                            "type": "backtest",
                            "dataset": di,
                            "strategy": si,
                            "params": {},
                            "window": "full",
                        }
                    )
        if kind == "portfolio":
            units.append(
                {"type": "portfolio", "dataset": -1, "strategy": -1, "params": {}, "window": "full"}
            )
        return units

    # ------------------------------------------------------------------ runs
    def start_run(self, experiment_id: str, requested_by: str = "api") -> dict[str, Any]:
        exp = self.get(experiment_id)
        for r in self.store.runs(experiment_id):
            if r["status"] in ACTIVE:
                return r
        if self.store.count_runs(ACTIVE) >= self.limits.max_concurrent_runs:
            raise ExperimentError(
                "too_many_runs",
                f"{self.limits.max_concurrent_runs} experiment runs are already active",
                429,
            )
        units = self.plan(exp["spec"], exp["spec"]["resolved_datasets"])
        run = self.store.add_run(experiment_id, len(units), requested_by[:80])
        self.store.update_run(run["run_id"], state={"units": units, "outputs": [], "warnings": []})
        return self.store.run(run["run_id"]) or run

    def get_run(self, run_id: str) -> dict[str, Any]:
        run = self.store.run(run_id)
        if run is None:
            raise ExperimentError("unknown_run", f"no run {run_id}", 404)
        return run

    def cancel_run(self, run_id: str) -> dict[str, Any]:
        run = self.get_run(run_id)
        if run["status"] in TERMINAL:
            raise ExperimentError("not_cancellable", f"run is {run['status']}", 409)
        if run["status"] == "queued":
            return self.store.update_run(
                run_id, cancel_requested=True, status="cancelled", finished_at=self.clock()
            )
        return self.store.update_run(run_id, cancel_requested=True)

    def attach_workflow(self, run_id: str, workflow_run_id: str) -> None:
        self.store.update_run(run_id, workflow_run_id=workflow_run_id)

    def _load(self, d: dict[str, Any], cache: dict[str, Bars]) -> Bars:
        key = f"{d['dataset_id']}@{d['version']}"
        if key not in cache:
            bars = self.datasets.load(d["dataset_id"], d["version"])
            if bars.content_hash() != d["content_hash"]:
                raise ExperimentError(
                    "dataset_changed", f"{key} no longer matches its recorded hash", 409
                )
            cache.clear()  # keep one dataset in memory
            cache[key] = bars
        return cache[key]

    def step(self, run_id: str, budget_s: float | None = None) -> dict[str, Any]:
        budget = self.limits.batch_seconds if budget_s is None else budget_s
        deadline = self.clock() + budget
        run = self.store.run(run_id, with_state=True)
        if run is None:
            raise ExperimentError("unknown_run", f"no run {run_id}", 404)
        if run["status"] in TERMINAL:
            return {"done": True, **run}
        exp = self.get(run["experiment_id"])
        spec = exp["spec"]
        state = run["state"]
        if run["status"] == "queued":
            self.store.update_run(run_id, status="running", started_at=self.clock())
        cache: dict[str, Bars] = {}
        processed = 0
        try:
            while len(state["outputs"]) < len(state["units"]):
                if self.store.run(run_id)["cancel_requested"]:  # type: ignore[index]
                    done = self.store.update_run(
                        run_id, status="cancelled", finished_at=self.clock(), state=state
                    )
                    return {"done": True, **done}
                # At least one unit per call, so a tiny budget still progresses.
                if processed and self.clock() >= deadline:
                    self.store.update_run(run_id, state=state, units_done=len(state["outputs"]))
                    return {"done": False, **self.get_run(run_id)}
                unit = state["units"][len(state["outputs"])]
                state["outputs"].append(self._unit(exp, spec, unit, state, cache))
                processed += 1
                self.store.update_run(run_id, state=state, units_done=len(state["outputs"]))
        except (ExperimentError, DataRejected, DatasetError, StrategyError, ValueError) as exc:
            # Expected input problems: the run fails with the reason.
            failed = self.store.update_run(
                run_id,
                status="failed",
                finished_at=self.clock(),
                error=str(exc)[:1000],
                state=state,
            )
            return {"done": True, **failed}
        except Exception as exc:
            # An unexpected defect must not leave the run "running" forever.
            failed = self.store.update_run(
                run_id,
                status="failed",
                finished_at=self.clock(),
                error=f"internal error {type(exc).__name__}: {str(exc)[:500]}",
                state=state,
            )
            return {"done": True, **failed}
        result = self.finalize(exp, run_id, state)
        done = self.store.update_run(
            run_id, status="completed", finished_at=self.clock(), state=state
        )
        return {"done": True, **done, "result_hash": result["result_hash"]}

    def _window(self, spec: dict[str, Any], n: int, window: str) -> tuple[int, int | None]:
        if window == "full":
            return 0, None
        if window.startswith("wf"):
            w = int(window[2:])
            size = n // spec["walk_forward_windows"]
            return w * size, (w + 1) * size
        sp = chrono_split(
            n, spec["split"]["train"], spec["split"]["validation"], spec["split"]["embargo"]
        )
        part = {"train": sp.train, "validation": sp.validation, "test": sp.test}[window]
        return part.start, part.stop

    def _unit(
        self,
        exp: dict[str, Any],
        spec: dict[str, Any],
        unit: dict[str, Any],
        state: dict[str, Any],
        cache: dict[str, Bars],
    ) -> dict[str, Any]:
        ex = spec["execution"]
        costs = _costs(ex)
        if unit["type"] == "portfolio":
            return self._portfolio(spec, state, cache)
        d = spec["resolved_datasets"][unit["dataset"]]
        bars = self._load(d, cache)
        strat = spec["strategies"][unit["strategy"]]
        rules = strat["spec"]
        for path, value in unit["params"].items():
            rules = _set_path(rules, path, value)
        validate(rules)
        try:
            inst = instruments.get(d["instrument"])
            session = inst.session
        except instruments.InstrumentError:
            session = "fx_24x5"
        base = {
            "dataset": f"{d['dataset_id']}@{d['version']}",
            "instrument": d["instrument"],
            "timeframe": d["timeframe"],
            "strategy": strat["name"],
            "strategy_fingerprint": fingerprint(rules),
            "params": unit["params"],
            "window": unit["window"],
            "type": unit["type"],
        }
        if unit["type"] == "adversarial":
            rep = adversarial.attack(
                # trials=1 keeps the unit deterministic; the lab-wide deflated Sharpe
                # with effective trials is applied in ``finalize``.
                bars,
                rules,
                costs=costs,
                seed=spec["seed"],
                trials=1,
                split=chrono_split(
                    len(bars),
                    spec["split"]["train"],
                    spec["split"]["validation"],
                    spec["split"]["embargo"],
                ),
                monte_carlo_runs=spec["monte_carlo_runs"],
            )
            out = {
                **base,
                "verdict": rep["verdict"],
                "failed": rep["failed"],
                "trials_in_suite": 1,
                "report_hash": rep["report_hash"],
                "tests": rep["tests"],
            }
            self._ledger(
                exp,
                d,
                bars,
                unit,
                rules,
                spec,
                {"verdict": rep["verdict"]},
                rep["verdict"],
                rep["failed"],
                "quant_adversarial",
            )
            return out
        start, stop = self._window(spec, len(bars), unit["window"])
        kw = {
            "costs": costs,
            "initial_equity": float(ex["initial_equity"]),
            "risk_per_trade": float(ex["risk_per_trade"]),
            "start": start,
            "stop": stop,
        }
        res = run_backtest(bars, rules, **kw)
        gross = run_backtest(
            bars,
            rules,
            **{
                **kw,
                "costs": Costs(
                    spread=0.0, slippage=0.0, commission_rate=0.0, entry_delay=costs.entry_delay
                ),
            },
        )
        perf = analytics.performance(
            res, t=bars.t, session=session, step_seconds=bars.step, gross=gross
        )
        rsk = analytics.risk(
            res, session=session, step_seconds=bars.step, instrument=d["instrument"]
        )
        p, n = analytics.trade_pvalue(res)
        out = {
            **base,
            "range": [start, stop if stop is not None else len(bars)],
            "result_hash": res.result_hash,
            "performance": perf,
            "risk": rsk,
            "p_value": p,
            "n_trades": n,
            "per_bar_sharpe": analytics.per_bar_sharpe(res),
            "series": bars.series,
            "notes": res.notes,
            "cost_source": "data spread column"
            if ex["spread"] is None
            else "fixed spread assumption",
        }
        self._ledger(
            exp,
            d,
            bars,
            unit,
            rules,
            spec,
            {k: perf[k] for k in ("net_return", "sharpe", "max_drawdown", "trades")},
            "recorded",
            [],
            "quant_backtest",
            result=res,
        )
        return out

    def _ledger(
        self,
        exp: dict[str, Any],
        d: dict[str, Any],
        bars: Bars,
        unit: dict[str, Any],
        rules: dict[str, Any],
        spec: dict[str, Any],
        metrics: dict[str, Any],
        verdict: str,
        reasons: list[str],
        kind: str,
        result: BacktestResult | None = None,
    ) -> None:
        if self.ledger is None:
            return
        self.ledger.record_experiment(
            kind=kind,
            subject=f"{exp['experiment_id']}:{unit['window']}",
            dataset=f"{d['dataset_id']}@{d['version']}",
            dataset_hash=d["content_hash"],
            series=bars.series,
            split=spec["split"],
            params={
                "strategy": fingerprint(rules),
                "params": unit["params"],
                "execution": spec["execution"],
                "config_hash": exp["config_hash"],
            },
            seed=spec["seed"],
            metrics=metrics,
            verdict=verdict,
            reasons=reasons,
            agent="quant_lab",
        )

    def _portfolio(
        self, spec: dict[str, Any], state: dict[str, Any], cache: dict[str, Bars]
    ) -> dict[str, Any]:
        ex = spec["execution"]
        returns: dict[str, np.ndarray] = {}
        positions: dict[str, np.ndarray] = {}
        insts: dict[str, str] = {}
        times: dict[str, np.ndarray] = {}
        per_year = None
        for out in state["outputs"]:
            if out.get("type") != "backtest":
                continue
            di = next(
                i
                for i, d in enumerate(spec["resolved_datasets"])
                if f"{d['dataset_id']}@{d['version']}" == out["dataset"]
            )
            d = spec["resolved_datasets"][di]
            bars = self._load(d, cache)
            rules = next(s["spec"] for s in spec["strategies"] if s["name"] == out["strategy"])
            res = run_backtest(
                bars,
                rules,
                costs=_costs(ex),
                initial_equity=float(ex["initial_equity"]),
                risk_per_trade=float(ex["risk_per_trade"]),
            )
            r, pos = portfolio.returns_and_positions(res, len(bars))
            name = f"{out['strategy']}|{d['instrument']}"
            returns[name], positions[name], insts[name], times[name] = (
                r,
                pos,
                d["instrument"],
                bars.t,
            )
            try:
                session = instruments.get(d["instrument"]).session
            except instruments.InstrumentError:
                session = "fx_24x5"
            per_year = (
                analytics.periods_per_year(session, bars.step)
                if per_year is None
                else min(per_year, analytics.periods_per_year(session, bars.step))
            )
        common = None
        for t in times.values():
            common = t if common is None else np.intersect1d(common, t)
        if common is None or len(common) < 50:
            return {"type": "portfolio", "error": "fewer than 50 shared timestamps across the legs"}
        aligned_r = {k: v[np.searchsorted(times[k], common)] for k, v in returns.items()}
        aligned_p = {k: v[np.searchsorted(times[k], common)] for k, v in positions.items()}
        flat = sorted(k for k, v in aligned_r.items() if not np.nanstd(v) > 0)
        if flat:
            # Allocation needs every leg to have return variation (no trades means none).
            return {
                "type": "portfolio",
                "error": "legs without return variation on the shared bars: " + ", ".join(flat),
            }
        rep = portfolio.analyze(
            aligned_r, aligned_p, instruments=insts, per_year=per_year or 6240.0
        )
        rep["alignment"] = {
            "shared_bars": int(len(common)),
            "dropped": {k: int(len(t) - len(common)) for k, t in times.items()},
            "rule": "inner join on bar open time; returns across missing bars are not filled",
        }
        return {"type": "portfolio", "analysis": rep}

    # -------------------------------------------------------------- evaluate
    def finalize(self, exp: dict[str, Any], run_id: str, state: dict[str, Any]) -> dict[str, Any]:
        spec = exp["spec"]
        outputs = state["outputs"]
        backtests = [o for o in outputs if o.get("type") == "backtest"]
        adv = {(o["dataset"], o["strategy"]): o for o in outputs if o.get("type") == "adversarial"}
        # Units scored for significance: OOS uses the test window, WF scores the whole run.
        scored = [o for o in backtests if spec["kind"] != "out_of_sample" or o["window"] == "test"]
        pvals = [o["p_value"] for o in scored]
        corr = analytics.correct(pvals)
        trials = max(1, self.store.distinct_configs())
        sharpe_vals = [o["per_bar_sharpe"] for o in scored]
        sr_var = float(np.var(sharpe_vals, ddof=1)) if len(sharpe_vals) > 1 else 0.0
        evaluations = []
        for i, o in enumerate(scored):
            q = corr["benjamini_hochberg"][i]
            # The DSR is recomputed from stored per-bar statistics.
            dsr_block = _dsr_from_output(o, trials, sr_var)
            dsr_val = dsr_block["deflated_sharpe_probability"]
            oos = None
            if spec["kind"] == "out_of_sample":
                oos = _oos_check(backtests, o)
            if spec["kind"] == "walk_forward":
                oos = _wf_check(backtests, o, spec["walk_forward_windows"])
            label = analytics.evidence_label(
                trades=o["n_trades"],
                q_value=q,
                dsr=dsr_val,
                oos=oos,
                adversarial=adv.get((o["dataset"], o["strategy"])),
                synthetic=o.get("series") == "synthetic",
            )
            evaluations.append(
                {
                    "unit": i,
                    "dataset": o["dataset"],
                    "strategy": o["strategy"],
                    "window": o["window"],
                    "params": o["params"],
                    "p_value": o["p_value"],
                    "q_value_bh": q,
                    "p_holm": corr["holm"][i],
                    "deflated_sharpe": dsr_block,
                    "out_of_sample": oos,
                    "evidence": label,
                }
            )
        order = {lab: k for k, lab in enumerate(analytics.EVIDENCE_LABELS)}
        overall = min(
            (e["evidence"]["label"] for e in evaluations),
            key=lambda x: order[x],
            default="insufficient_evidence",
        )
        best = max(
            (e["evidence"]["label"] for e in evaluations),
            key=lambda x: order[x],
            default="insufficient_evidence",
        )
        warnings = list(state.get("warnings", []))
        for d in spec["resolved_datasets"]:
            if d["quality_state"] == "accepted_with_warnings":
                warnings.append(
                    f"{d['dataset_id']}@{d['version']} was accepted with quality warnings"
                )
        if spec["execution"]["spread"] is not None:
            warnings.append("costs use a fixed spread assumption, not observed spreads")
        if exp["repeat_of"]:
            warnings.append(f"repeat of {exp['repeat_of']}: not independent evidence")
        units_hash = digest([{k: v for k, v in o.items() if k != "tests"} for o in outputs])
        prior = self.store.results_for_config(exp["config_hash"])
        prior_det = [p for p in prior if p["run_id"] != run_id]
        record = {
            "experiment_id": exp["experiment_id"],
            "kind": spec["kind"],
            "config_hash": exp["config_hash"],
            "deterministic_hash": units_hash,
            "units": outputs,
            "evaluation": {
                "multiple_testing": {
                    "method": "Benjamini-Hochberg and Holm across the units scored in this run",
                    "units_scored": len(scored),
                },
                "effective_trials": trials,
                "effective_trials_definition": (
                    "distinct experiment config hashes in this lab; repeats do not add trials"
                ),
                "units": evaluations,
                "weakest_label": overall,
                "strongest_label": best,
                "tradability": "not_assessed",
                "statement": (
                    "statistical significance is not profitability; correlation is not causation"
                ),
            },
            "warnings": warnings,
        }
        env = environment(spec["seed"])
        reproducibility = _reproducibility(prior_det, units_hash, self.store)
        record["reproducibility"] = reproducibility
        state["warnings"] = warnings
        return self.store.add_result(run_id, exp["experiment_id"], exp["config_hash"], record, env)

    def results(self, experiment_id: str) -> list[dict[str, Any]]:
        out = []
        for r in self.store.runs(experiment_id):
            res = self.store.result(r["run_id"])
            if res is not None:
                out.append(res)
        return out

    def reproducibility(self, experiment_id: str) -> dict[str, Any]:
        exp = self.get(experiment_id)
        prior = self.store.results_for_config(exp["config_hash"])
        hashes = []
        for p in prior:
            res = self.store.result(p["run_id"])
            if res is not None:
                hashes.append(
                    {
                        "run_id": p["run_id"],
                        "experiment_id": p["experiment_id"],
                        "deterministic_hash": res["record"]["deterministic_hash"],
                        "hash_verified": res["hash_verified"],
                        "environment": res["environment"],
                    }
                )
        distinct = {h["deterministic_hash"] for h in hashes}
        status = (
            "not_run"
            if not hashes
            else "single_run"
            if len(hashes) == 1
            else "reproduced"
            if len(distinct) == 1
            else "not_reproduced"
        )
        return {
            "experiment_id": experiment_id,
            "config_hash": exp["config_hash"],
            "repeat_of": exp["repeat_of"],
            "status": status,
            "runs": hashes,
            "independent_evidence": exp["repeat_of"] is None,
            "note": (
                "a repeat with the same config hash checks reproducibility; it is not a new trial"
            ),
        }


def _dsr_from_output(o: dict[str, Any], trials: int, sr_var: float) -> dict[str, Any]:
    from research.discovery import stats

    rd = o["risk"]["return_distribution"]
    n = rd["bars"]
    sr = o["per_bar_sharpe"]
    if n < 3 or not sr:
        return {
            "deflated_sharpe_probability": None,
            "trials": trials,
            "reason": "no return variation",
        }
    sk = rd["skew"] or 0.0
    ku = rd["kurtosis"] or 3.0
    return {
        "deflated_sharpe_probability": round(
            stats.deflated_sharpe(sr, n, sk, ku, trials, sr_var), 6
        ),
        "probabilistic_sharpe": round(stats.probabilistic_sharpe(sr, n, sk, ku), 6),
        "per_bar_sharpe": round(sr, 8),
        "trials": trials,
        "trial_sharpe_variance": sr_var,
    }


def _oos_check(backtests: list[dict[str, Any]], test_unit: dict[str, Any]) -> dict[str, Any]:
    same = {
        o["window"]: o
        for o in backtests
        if o["dataset"] == test_unit["dataset"] and o["strategy"] == test_unit["strategy"]
    }
    tr, va, te = same.get("train"), same.get("validation"), same.get("test")
    if not (tr and va and te):
        return {"passed": False, "reason": "missing a window"}
    ok = (
        (te["performance"]["sharpe"] or 0) > 0
        and (va["performance"]["sharpe"] or 0) > 0
        and te["n_trades"] >= 10
    )
    return {
        "passed": bool(ok),
        "reason": ""
        if ok
        else "validation or test Sharpe not positive, or fewer than 10 test trades",
        "train_sharpe": tr["performance"]["sharpe"],
        "validation_sharpe": va["performance"]["sharpe"],
        "test_sharpe": te["performance"]["sharpe"],
        "test_trades": te["n_trades"],
    }


def _wf_check(
    backtests: list[dict[str, Any]], unit: dict[str, Any], windows: int
) -> dict[str, Any]:
    same = [
        o
        for o in backtests
        if o["dataset"] == unit["dataset"] and o["strategy"] == unit["strategy"]
    ]
    positive = sum(1 for o in same if (o["performance"]["net_return"] or 0) > 0)
    need = windows // 2 + 1
    return {
        "passed": positive >= need,
        "positive_windows": positive,
        "windows": len(same),
        "reason": ""
        if positive >= need
        else f"{positive} of {len(same)} windows positive; need {need}",
    }


def _reproducibility(
    prior: list[dict[str, Any]], units_hash: str, store: QuantStore
) -> dict[str, Any]:
    if not prior:
        return {"status": "first_run", "matches": [], "differs": []}
    matches, differs = [], []
    for p in prior:
        res = store.result(p["run_id"])
        if res is None:
            continue
        (matches if res["record"]["deterministic_hash"] == units_hash else differs).append(
            p["run_id"]
        )
    status = (
        "reproduced" if matches and not differs else "not_reproduced" if differs else "first_run"
    )
    return {"status": status, "matches": matches, "differs": differs}
