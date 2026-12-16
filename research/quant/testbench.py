"""THANOS Command test bench (WP2/WP3/WP5/WP7/WP8).

One request names an instrument, timeframe, window and optionally a strategy
(a Phase 08 rule spec, a Strategy DNA survivor, or a formalized Idea Lab
candidate that already has a Phase 08 spec). The test bench orchestrates the
existing parts only:

``MarketDataEngine``/source ranker -> ``AcquisitionService`` (chunked,
resumable, never registers partial data) -> ``DatasetStore`` (resample and
register a derived version) -> quality assessment -> the Phase 08 backtester
-> one append-only, hashed report.

It never places orders, never adds a second backtester and never promotes a
strategy. A partial acquisition is resumed at most three times, then the test
stops in ``data_partial`` with no report.
"""

from __future__ import annotations

import hashlib
import time
import uuid
from collections.abc import Callable
from typing import Any

import numpy as np

from research.discovery.backtest import BacktestResult, Costs, run_backtest
from research.discovery.bars import Bars, BarsError, resample, timeframe_seconds
from research.discovery.datasets import DatasetError, DatasetStore
from research.discovery.strategy import StrategyError, fingerprint, validate
from research.quant import instruments, ranker
from research.quant import report as rp
from research.quant.acquisition import AcquisitionError, AcquisitionService
from research.quant.providers import Provider
from research.quant.store import QuantStore, digest

DEPTHS = ("quick", "full")
ORIGINS = ("human", "system")
ACTIVE = ("queued", "running")
TERMINAL = ("completed", "data_partial", "failed", "cancelled")
MAX_RESUMES = 3


class TestBenchError(ValueError):
    def __init__(
        self, code: str, message: str, status_code: int = 400, details: dict[str, Any] | None = None
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details


def _now_id() -> str:
    return "qt_" + uuid.uuid4().hex[:29]


def normalize_request(raw: dict[str, Any]) -> dict[str, Any]:
    """Validate and canonicalise a test request. Raises TestBenchError."""
    if not isinstance(raw, dict):
        raise TestBenchError("invalid_request", "a test request must be an object")
    unknown = set(raw) - {
        "instrument",
        "timeframe",
        "window",
        "needs",
        "strategy_ref",
        "risk_per_trade",
        "assumptions",
        "depth",
        "origin",
        "idea_candidate_id",
    }
    if unknown:
        raise TestBenchError("invalid_request", f"unknown fields: {sorted(unknown)}")
    try:
        inst = instruments.get(str(raw.get("instrument") or ""))
    except instruments.InstrumentError as exc:
        raise TestBenchError("unknown_instrument", str(exc), 404) from exc
    tf = str(raw.get("timeframe") or "").upper()
    try:
        timeframe_seconds(tf)
    except ValueError as exc:
        raise TestBenchError("invalid_timeframe", f"unknown timeframe {tf!r}") from exc
    window = raw.get("window", "30d")
    needs = raw.get("needs") or []
    if not isinstance(needs, list) or any(n not in ranker.NEEDS for n in needs):
        raise TestBenchError("invalid_request", f"needs must be a subset of {list(ranker.NEEDS)}")
    ref = raw.get("strategy_ref")
    if raw.get("idea_candidate_id") and ref is None:
        ref = {"idea_candidate_id": str(raw["idea_candidate_id"])}
    if ref is not None and not isinstance(ref, dict):
        raise TestBenchError("invalid_request", "strategy_ref must be an object")
    if isinstance(ref, dict):
        known = {"spec", "dna_id", "idea_candidate_id"}
        if len([k for k in known if k in ref]) != 1:
            raise TestBenchError(
                "invalid_strategy",
                "strategy_ref needs exactly one of spec, dna_id, idea_candidate_id",
            )
    risk = float(raw.get("risk_per_trade", 0.01))
    if not 0 < risk <= 0.05:
        raise TestBenchError("invalid_request", "risk_per_trade must be in (0, 0.05]")
    ass = raw.get("assumptions") or {}
    if not isinstance(ass, dict):
        raise TestBenchError("invalid_request", "assumptions must be an object")
    if set(ass) - {"commission_rate", "slippage", "fixed_spread"}:
        raise TestBenchError("invalid_request", "unknown assumption keys")
    commission = float(ass.get("commission_rate", 0.0))
    slippage = float(ass.get("slippage", 0.0))
    fixed_spread = ass.get("fixed_spread")
    if commission < 0 or commission > 0.01:
        raise TestBenchError("invalid_request", "commission_rate must be in [0, 0.01]")
    if slippage < 0:
        raise TestBenchError("invalid_request", "slippage cannot be negative")
    if fixed_spread is not None:
        fixed_spread = float(fixed_spread)
        if not np.isfinite(fixed_spread) or fixed_spread < 0:
            raise TestBenchError("invalid_request", "fixed_spread cannot be negative")
    depth = str(raw.get("depth") or "quick")
    if depth not in DEPTHS:
        raise TestBenchError("invalid_request", f"depth must be one of {list(DEPTHS)}")
    origin = str(raw.get("origin") or "human")
    if origin not in ORIGINS:
        raise TestBenchError("invalid_request", f"origin must be one of {list(ORIGINS)}")
    return {
        "instrument": inst.symbol,
        "timeframe": tf,
        "window": window,
        "needs": [str(n) for n in dict.fromkeys(needs)],
        "strategy_ref": ref,
        "risk_per_trade": risk,
        "assumptions": {
            "commission_rate": commission,
            "slippage": slippage,
            "fixed_spread": fixed_spread,
        },
        "depth": depth,
        "origin": origin,
    }


def request_hash(request: dict[str, Any]) -> str:
    return hashlib.sha256(digest(request).encode()).hexdigest()


def _default_resolver(ref: dict[str, Any]) -> dict[str, Any]:
    if "spec" in ref:
        spec = ref["spec"]
        if not isinstance(spec, dict):
            raise TestBenchError("invalid_strategy", "spec must be an object")
        try:
            validate(spec)
        except StrategyError as exc:
            raise TestBenchError("invalid_strategy", str(exc)) from exc
        return {
            "ref": {"spec": spec},
            "name": str(spec.get("name") or "custom rule"),
            "fingerprint": fingerprint(spec),
            "spec": spec,
            "ladder_version": fingerprint(spec),
        }
    raise TestBenchError(
        "formalize_first",
        "this strategy reference must be resolved to a Phase 08 rule spec first",
        409,
    )


def _concat(bars_list: list[Bars]) -> Bars:
    if len(bars_list) == 1:
        return bars_list[0]
    first = bars_list[0]
    order = np.argsort(np.concatenate([b.t for b in bars_list]), kind="stable")
    t = np.concatenate([b.t for b in bars_list])[order]
    # Drop duplicate timestamps (keep the first segment's bar).
    _, idx = np.unique(t, return_index=True)
    idx = np.sort(idx)
    cols: dict[str, Any] = {}
    for name in ("open", "high", "low", "close", "volume"):
        cols[name] = np.concatenate([getattr(b, name) for b in bars_list])[order][idx]
    spread = None
    if all(b.spread is not None for b in bars_list):
        spread = np.concatenate([b.spread for b in bars_list if b.spread is not None])[order][idx]
    buy = None
    if all(b.buy_volume is not None for b in bars_list):
        buy = np.concatenate([b.buy_volume for b in bars_list if b.buy_volume is not None])[order][
            idx
        ]
    return Bars(
        instrument=first.instrument,
        timeframe=first.timeframe,
        t=t[idx],
        open=cols["open"],
        high=cols["high"],
        low=cols["low"],
        close=cols["close"],
        volume=cols["volume"],
        spread=spread,
        buy_volume=buy,
        source=first.source,
        series=first.series,
        meta={**first.meta, "merged_segments": len(bars_list)},
    )


class TestBench:
    def __init__(
        self,
        store: QuantStore,
        datasets: DatasetStore,
        providers: dict[str, Provider],
        acquisitions: AcquisitionService,
        *,
        batch_seconds: float = 40.0,
        clock: Callable[[], float] = time.time,
        strategy_resolver: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
        risk_profile_provider: Callable[[], dict[str, Any] | None] | None = None,
        ladder_state_provider: Callable[[str], str | None] | None = None,
        on_report: Callable[[dict[str, Any], dict[str, Any]], None] | None = None,
    ) -> None:
        self.store = store
        self.datasets = datasets
        self.providers = providers
        self.acquisitions = acquisitions
        self.batch_seconds = batch_seconds
        self.clock = clock
        self.strategy_resolver = strategy_resolver or _default_resolver
        self.risk_profile_provider = risk_profile_provider or (lambda: None)
        self.ladder_state_provider = ladder_state_provider or (lambda _v: None)
        self.on_report = on_report

    def _live_tested(self) -> dict[str, bool]:
        return {
            pid: bool(self.store.provider_summary(pid)["live_tested"]) for pid in self.providers
        }

    # ---------------------------------------------------------------- create
    def create(
        self,
        raw: dict[str, Any],
        requested_by: str = "api",
        *,
        resolver: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        request = normalize_request(raw)
        inst = instruments.get(request["instrument"])
        try:
            start, end = ranker.parse_window(
                request["window"], asset_class=inst.asset_class, clock=self.clock
            )
        except ranker.RankerError as exc:
            raise TestBenchError(exc.code, str(exc), exc.status_code) from exc
        try:
            plan = ranker.rank(
                inst.symbol,
                request["timeframe"],
                start=start,
                end=end,
                needs=request["needs"],
                providers=self.providers,
                live_tested=self._live_tested(),
                clock=self.clock,
            )
        except ranker.RankerError as exc:
            raise TestBenchError(exc.code, str(exc), exc.status_code) from exc
        chosen_acqs = [a for a in plan.acquisitions if a.get("role") == "primary"]
        if not plan.chosen or not chosen_acqs:
            raise TestBenchError(
                "no_source",
                plan.reason or f"no source serves {inst.symbol} {request['timeframe']}",
                409,
            )
        resolved: dict[str, Any] | None = None
        if request["strategy_ref"] is not None:
            try:
                resolve = resolver or self.strategy_resolver
                resolved = resolve(dict(request["strategy_ref"]))
            except TestBenchError:
                raise
            except Exception as exc:
                raise TestBenchError("invalid_strategy", str(exc)) from exc
            validate(resolved["spec"])
        rid = _now_id()
        row = {
            "id": rid,
            "request_hash": request_hash(request),
            "instrument": inst.symbol,
            "timeframe": request["timeframe"],
            "kind": "strategy" if resolved is not None else "data",
            "origin": request["origin"],
            "depth": request["depth"],
            "status": "running",
            "stage": "acquire",
            "progress": 0.0,
            "request": request,
            "plan": plan.to_dict(),
            "strategy": resolved,
            "acquisition_ids": "[]",
            "dataset_refs": "[]",
            "state": {"acquire_attempts": {}, "notes": []},
            "error": None,
            "workflow_run_id": None,
            "report_id": None,
            "requested_by": requested_by[:80],
        }
        self.store.create_test(row)
        created: list[dict[str, Any]] = []
        ids: list[str] = []
        for a in chosen_acqs:
            try:
                acq, is_new = self.acquisitions.create(
                    provider_id=a["provider_id"],
                    instrument=inst.symbol,
                    timeframe=a["timeframe"],
                    start=a["start"],
                    end=a["end"],
                    requested_by=f"test:{rid}",
                )
            except AcquisitionError as exc:
                self.store.update_test(rid, status="failed", stage="acquire", error=str(exc)[:500])
                raise TestBenchError(exc.code, str(exc), exc.status_code) from exc
            ids.append(acq["acquisition_id"])
            created.append(
                {
                    "acquisition_id": acq["acquisition_id"],
                    "created": is_new,
                    "workflow_run_id": acq.get("workflow_run_id"),
                }
            )
        self.store.update_test(rid, acquisition_ids=ids)
        return {"test": self.get(rid), "acquisitions": created}

    # ---------------------------------------------------------------- reads
    def get(self, test_id: str) -> dict[str, Any]:
        t = self.store.test(test_id)
        if t is None:
            raise TestBenchError("unknown_test", f"no test {test_id}", 404)
        return t

    def list(self, limit: int = 50) -> list[dict[str, Any]]:
        return self.store.tests(limit=limit)

    # --------------------------------------------------------------- cancel
    def cancel(self, test_id: str) -> dict[str, Any]:
        t = self.get(test_id)
        if t["status"] in TERMINAL:
            return t
        for aid in t["acquisition_ids"]:
            try:
                self.acquisitions.cancel(aid)
            except AcquisitionError:
                pass
        return self.store.update_test(test_id, status="cancelled", stage="cancelled")

    # ----------------------------------------------------------------- step
    def step(self, test_id: str, budget_s: float | None = None) -> dict[str, Any]:
        t = self.get(test_id)
        if t["status"] in TERMINAL:
            return {"done": True, "test_id": test_id, "status": t["status"], "stage": t["stage"]}
        budget = float(self.batch_seconds if budget_s is None else budget_s)
        try:
            if t["stage"] == "acquire":
                out = self._step_acquire(t, budget)
            elif t["stage"] == "quality":
                out = self._step_quality(t)
            elif t["stage"] == "report":
                out = self._step_report(t)
            else:
                out = {"done": True, "status": t["status"], "stage": t["stage"]}
        except TestBenchError as exc:
            self.store.update_test(
                test_id, status="failed", stage=t["stage"], error=exc.message[:500]
            )
            return {
                "done": True,
                "test_id": test_id,
                "status": "failed",
                "stage": t["stage"],
                "error": exc.message,
            }
        except (DatasetError, AcquisitionError, StrategyError, BarsError) as exc:
            self.store.update_test(test_id, status="failed", stage=t["stage"], error=str(exc)[:500])
            return {
                "done": True,
                "test_id": test_id,
                "status": "failed",
                "stage": t["stage"],
                "error": str(exc)[:500],
            }
        if not out.get("done"):
            self.store.update_test(test_id, status="running", stage=t["stage"])
        return {"test_id": test_id, **out}

    def _state(self, t: dict[str, Any]) -> dict[str, Any]:
        return dict(t.get("state") or {})

    def _step_acquire(self, t: dict[str, Any], budget: float) -> dict[str, Any]:
        state = self._state(t)
        attempts = dict(state.get("acquire_attempts") or {})
        ids = list(t["acquisition_ids"])
        if not ids:
            raise TestBenchError("no_acquisition", "the test has no acquisition")
        total = len(ids)
        finished = 0
        pending = False
        for aid in ids:
            acq = self.acquisitions.get(aid)
            status = acq["status"]
            if status in ("queued", "running"):
                out = self.acquisitions.step(aid, budget_s=budget)
                if not out["done"]:
                    pending = True
                    continue
                acq = self.acquisitions.get(aid)
                status = acq["status"]
            if status in ("completed",):
                if acq.get("dataset_version") and acq.get("dataset_id"):
                    finished += 1
                else:
                    raise TestBenchError(
                        "data_incomplete", "completed acquisition registered no dataset"
                    )
            elif status == "no_data":
                raise TestBenchError("no_data", f"no data was returned for {acq['instrument']}")
            elif status in ("partial", "failed", "cancelled"):
                n = int(attempts.get(aid, 0))
                if n < MAX_RESUMES:
                    attempts[aid] = n + 1
                    self.acquisitions.resume(aid)
                    pending = True
                else:
                    self.store.update_test(
                        t["test_id"],
                        status="data_partial",
                        stage="acquire",
                        state={**state, "acquire_attempts": attempts},
                    )
                    return {
                        "done": True,
                        "status": "data_partial",
                        "stage": "acquire",
                        "resume_available": True,
                        "detail": (
                            "acquisition stayed partial after 3 resumes; no report was written"
                        ),
                    }
            else:
                raise TestBenchError("acquisition_state", f"acquisition {aid} is {status}")
        state["acquire_attempts"] = attempts
        progress = round(finished / max(1, total), 4)
        if pending or finished < total:
            self.store.update_test(
                t["test_id"],
                stage="acquire",
                progress=progress,
                state=state,
            )
            return {"done": False, "status": "running", "stage": "acquire", "progress": progress}
        self.store.update_test(t["test_id"], stage="quality", progress=0.85, state=state)
        t = self.get(t["test_id"])
        return self._step_quality(t)

    def _step_quality(self, t: dict[str, Any]) -> dict[str, Any]:
        plan = dict(t.get("plan") or {})
        native_tf = plan.get("native_timeframe") or t["timeframe"]
        resample_to = plan.get("resample_to")
        bars_list: list[Bars] = []
        refs: list[dict[str, Any]] = []
        for aid in t["acquisition_ids"]:
            acq = self.acquisitions.get(aid)
            if not acq.get("dataset_id") or not acq.get("dataset_version"):
                raise TestBenchError("data_incomplete", "acquisition did not register a dataset")
            bars = self.datasets.load(acq["dataset_id"], acq["dataset_version"])
            bars_list.append(bars)
            prov = self.store.provenance(acq["dataset_id"], acq["dataset_version"]) or {}
            refs.append(
                {
                    "dataset": f"{acq['dataset_id']}@{acq['dataset_version']}",
                    "dataset_id": acq["dataset_id"],
                    "version": acq["dataset_version"],
                    "source": bars.source,
                    "provider_id": acq["provider_id"],
                    "timeframe": bars.timeframe,
                    "rows": len(bars),
                    "start": int(bars.t[0]) if len(bars) else None,
                    "end": int(bars.t[-1]) if len(bars) else None,
                    "content_hash": self.datasets.get(
                        acq["dataset_id"], acq["dataset_version"]
                    ).manifest.get("content_hash"),
                    "raw_hash": prov.get("raw_hash"),
                    "normalized_hash": prov.get("normalized_hash"),
                }
            )
        merged = _concat(bars_list)
        final = merged
        if len(bars_list) > 1 or (resample_to and resample_to != merged.timeframe):
            if resample_to and resample_to != merged.timeframe:
                final = resample(merged, resample_to)
            else:
                final = merged
            parent = refs[0]["dataset"] if refs else None
            transform = (
                f"resample:{native_tf}->{resample_to}"
                if resample_to and resample_to != native_tf
                else "merge"
            )
            saved = self.datasets.save(
                f"test_{t['test_id']}",
                final,
                parent=parent,
                transform=transform,
                notes=(
                    f"test bench derived version for {t['test_id']} "
                    f"from {len(refs)} acquisition(s)"
                ),
            )
            final = self.datasets.load(saved.dataset_id, saved.version)
            refs.append(
                {
                    "dataset": f"{saved.dataset_id}@{saved.version}",
                    "dataset_id": saved.dataset_id,
                    "version": saved.version,
                    "source": final.source,
                    "provider_id": refs[0]["provider_id"] if refs else "",
                    "timeframe": final.timeframe,
                    "rows": len(final),
                    "start": int(final.t[0]) if len(final) else None,
                    "end": int(final.t[-1]) if len(final) else None,
                    "content_hash": saved.manifest.get("content_hash"),
                    "raw_hash": None,
                    "normalized_hash": None,
                    "parent": parent,
                    "transform": transform,
                }
            )
            final_ref = f"{saved.dataset_id}@{saved.version}"
            state = self._state(t)
            state["derived_dataset"] = final_ref
        else:
            final_ref = refs[-1]["dataset"] if refs else None
            state = self._state(t)
            state["derived_dataset"] = final_ref
        if final.series != "historical":
            raise TestBenchError("synthetic_data", "synthetic series are not research-eligible")
        assessment_state: str | None = None
        if final_ref:
            ds_id, _, ver = final_ref.partition("@")
            assessment = self.store.latest_assessment(ds_id, ver)
            assessment_state = (assessment or {}).get("state")
        state["dataset_refs"] = refs
        state["quality_state"] = assessment_state
        self.store.update_test(
            t["test_id"],
            stage="report",
            progress=0.95,
            dataset_refs=refs,
            state=state,
        )
        t = self.get(t["test_id"])
        return self._step_report(t)

    def _crosscheck(
        self, t: dict[str, Any], final: Bars, refs: list[dict[str, Any]]
    ) -> dict[str, Any] | None:
        """Compare against a second stored source of the same instrument when one exists."""
        from research.quant import crosscheck

        mine = {str(r.get("provider_id")) for r in refs}
        try:
            inst = instruments.get(t["instrument"])
        except instruments.InstrumentError:
            return None
        candidates = []
        for d in self.datasets.list():
            if str(d.get("instrument")) != inst.symbol:
                continue
            if str(d.get("timeframe")) != final.timeframe.upper():
                continue
            if not d.get("accepted") or d.get("series") != "historical":
                continue
            ref = f"{d['dataset_id']}@{d['version']}"
            if ref == (refs[-1]["dataset"] if refs else ""):
                continue
            prov = self.store.provenance(str(d["dataset_id"]), str(d["version"])) or {}
            pid = prov.get("provider_id") or d.get("source")
            if pid in mine:
                continue
            candidates.append((ref, str(pid)))
        if not candidates:
            return None
        try:
            other = self.datasets.load(*candidates[0][0].split("@", 1))
            out = crosscheck.compare_pair(final, other, "test_bench", candidates[0][1])
            return {"status": "ok", "with": candidates[0][1], "compare": out}
        except Exception as exc:
            return {"status": "not_run", "reason": f"{type(exc).__name__}: {exc}"[:200]}

    def _step_report(self, t: dict[str, Any]) -> dict[str, Any]:
        state = self._state(t)
        refs = list(t["dataset_refs"] or state.get("dataset_refs") or [])
        request = dict(t.get("request") or {})
        plan = dict(t.get("plan") or {})
        strategy = t.get("strategy")
        derived = state.get("derived_dataset") or (refs[-1]["dataset"] if refs else None)
        if not derived:
            raise TestBenchError("data_incomplete", "no dataset is attached to the test")
        ds_id, _, ver = str(derived).partition("@")
        bars = self.datasets.load(ds_id, ver)
        quality_state = state.get("quality_state")
        if quality_state is None:
            quality_state = (self.store.latest_assessment(ds_id, ver) or {}).get("state")
        lineage: list[dict[str, Any]] = []
        for r in refs:
            prov = self.store.provenance(str(r["dataset_id"]), str(r["version"]))
            if prov:
                lineage.append(
                    {
                        "dataset": r["dataset"],
                        "acquisition_id": prov.get("acquisition_id"),
                        "parent": prov.get("parent"),
                        "relation": prov.get("relation"),
                        "raw_hash": prov.get("raw_hash"),
                    }
                )
        result: BacktestResult | None = None
        if strategy is not None:
            spec = strategy["spec"]
            validate(spec)
            ass = request.get("assumptions") or {}
            costs = Costs(
                spread=ass.get("fixed_spread"),
                slippage=float(ass.get("slippage") or 0.0),
                commission_rate=float(ass.get("commission_rate") or 0.0),
            )
            result = run_backtest(
                bars,
                spec,
                costs=costs,
                initial_equity=10000.0,
                risk_per_trade=float(request.get("risk_per_trade") or 0.01),
            )
        cross = self._crosscheck(t, bars, refs)
        risk_profile = None
        try:
            risk_profile = self.risk_profile_provider()
        except Exception:
            risk_profile = None
        ladder_version = (strategy or {}).get("ladder_version") or (
            result.strategy_fingerprint if result is not None else ""
        )
        ladder_state = None
        if ladder_version:
            try:
                ladder_state = self.ladder_state_provider(ladder_version)
            except Exception:
                ladder_state = None
        report = rp.build_report(
            request=request,
            instrument=t["instrument"],
            timeframe=t["timeframe"],
            bars=bars,
            dataset_refs=refs,
            quality_state=quality_state,
            lineage=lineage,
            single_source=bool(plan.get("single_source")),
            single_source_reason=str(plan.get("single_source_reason") or ""),
            crosscheck_with=list(plan.get("crosscheck_with") or []),
            crosscheck=cross,
            labels=list(plan.get("labels") or []),
            best_source_reason=str(plan.get("reason") or ""),
            strategy=strategy,
            result=result,
            risk_profile=risk_profile,
            origin=t["origin"],
            ladder_state=ladder_state,
        )
        body = self.store.add_test_report(
            test_id=t["test_id"],
            request_hash=t["request_hash"],
            report_hash=report["report_hash"],
            deterministic_hash=report["deterministic_hash"],
            instrument=t["instrument"],
            timeframe=t["timeframe"],
            kind=report["kind"],
            verdict=report["verdict"]["label"],
            outcome=report.get("outcome", ""),
            origin=report["origin"],
            body=report,
        )
        self.store.update_test(
            t["test_id"],
            status="completed",
            stage="done",
            progress=1.0,
            report_id=body["id"],
            state=state,
        )
        if self.on_report is not None:
            try:
                self.on_report(self.get(t["test_id"]), report)
            except Exception:
                # A knowledge-record failure must not lose the stored report.
                pass
        return {
            "done": True,
            "status": "completed",
            "stage": "done",
            "report_id": body["id"],
            "report_hash": body["report_hash"],
        }

    # ------------------------------------------------------------ reproduce
    def reproduce(self, test_id: str) -> dict[str, Any]:
        t = self.get(test_id)
        if not t.get("report_id"):
            raise TestBenchError("no_report", "this test has no report to reproduce", 409)
        stored = self.store.test_report(t["report_id"])
        if stored is None:
            raise TestBenchError("no_report", "the report is missing", 404)
        request = dict(t.get("request") or {})
        strategy = t.get("strategy")
        state = self._state(t)
        derived = state.get("derived_dataset") or (
            t["dataset_refs"][-1]["dataset"] if t["dataset_refs"] else None
        )
        if not derived or strategy is None:
            return {
                "same": False,
                "deterministic_hash": stored["deterministic_hash"],
                "original_deterministic_hash": stored["deterministic_hash"],
                "note": "reproduction replays strategy reports on the stored dataset",
            }
        ds_id, _, ver = str(derived).partition("@")
        bars = self.datasets.load(ds_id, ver)
        ass = request.get("assumptions") or {}
        costs = Costs(
            spread=ass.get("fixed_spread"),
            slippage=float(ass.get("slippage") or 0.0),
            commission_rate=float(ass.get("commission_rate") or 0.0),
        )
        result = run_backtest(
            bars,
            strategy["spec"],
            costs=costs,
            initial_equity=10000.0,
            risk_per_trade=float(request.get("risk_per_trade") or 0.01),
        )
        report = stored["body"]
        data = dict(report.get("data") or {})
        rebuilt = rp.build_report(
            request=request,
            instrument=t["instrument"],
            timeframe=t["timeframe"],
            bars=bars,
            dataset_refs=list(t["dataset_refs"]),
            quality_state=state.get("quality_state"),
            lineage=list(data.get("lineage") or []),
            single_source=bool(data.get("single_source")),
            single_source_reason=str(data.get("single_source_reason") or ""),
            crosscheck_with=list(data.get("crosscheck_with") or []),
            crosscheck=data.get("crosscheck"),
            labels=list(data.get("labels") or []),
            best_source_reason=str(data.get("best_source_reason") or ""),
            strategy=strategy,
            result=result,
            origin=t["origin"],
            ladder_state=(report.get("verdict") or {}).get("ladder_state"),
            created_at=report.get("created_at"),
        )
        same = rebuilt["deterministic_hash"] == stored["deterministic_hash"]
        return {
            "same": same,
            "same_report_hash": rebuilt["report_hash"] == stored["report_hash"],
            "deterministic_hash": rebuilt["deterministic_hash"],
            "original_deterministic_hash": stored["deterministic_hash"],
            "report_id": stored["id"],
        }


def count_summary(store: QuantStore) -> dict[str, int]:
    """Counts from stored records only: running tests, robust/historical and rejected."""
    return store.test_counts()
