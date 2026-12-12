"""Research orchestrator: manual instrument research and autonomous scans.

Jobs live in ``research_jobs`` (mutable operational state). Workers are
threads, at most ``max_workers`` at once. Every stage writes a checkpoint,
so a paused, stopped or crashed job resumes at the first unfinished stage;
jobs left ``running`` by a dead process are re-queued at start-up. Pause,
resume and cancel take effect at stage boundaries. An identical
configuration that is still queued, running or paused is not queued twice.

Limits are explicit and finite: bars per job, wall time per job, process
memory, instruments per scan, workers, and a minimum schedule interval.
A job that crosses a limit fails with the limit named; nothing is silently
truncated except bars beyond ``max_bars``, and that trimming is recorded.

The orchestrator reads stored datasets only. Data acquisition is its own
explicit job kind (``acquire``). Nothing here places orders or promotes
strategies.
"""

from __future__ import annotations

import asyncio
import resource
import threading
import time
import traceback
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np

from research.discovery import data_quality
from research.discovery.bars import Bars, BarsError, dataset_label, resample, timeframe_seconds
from research.discovery.datasets import DatasetStore
from research.discovery.discovery import chrono_split
from research.discovery.engine import jsonable
from research.discovery.evidence import forward_atr_returns
from research.intelligence import (
    acquire,
    candles,
    challenge,
    crossmarket,
    hypotheses,
    liquidity,
    mtf,
    observations,
    patterns,
    profiles,
    regimes,
    report,
    sr,
    structure,
    validation,
    zones,
)
from research.intelligence.events import events_hash
from research.intelligence.memory import IntelligenceStore

VERSION = "9.1"
JOB_KINDS = ("manual", "autonomous_scan", "acquire")
MIN_SCHEDULE_INTERVAL = 300
MAX_SCAN_INSTRUMENTS = 50


def algorithm_versions() -> dict[str, str]:
    mods = (candles, challenge, crossmarket, hypotheses, liquidity, patterns, profiles)
    mods += (regimes, sr, structure, zones)
    out = {m.__name__.rsplit(".", 1)[-1]: m.VERSION for m in mods}
    out["validation"] = validation.VERSION
    out["orchestrator"] = VERSION
    return out


# The eleven steps of manual research and the stages each one runs.
STEPS: list[tuple[str, tuple[str, ...]]] = [
    ("load_data", ("load",)),
    ("verify_data", ("data_quality",)),
    ("market_profile", ("profile",)),
    ("chart_intelligence", ("structure", "liquidity", "zones", "support_resistance", "candles")),
    ("regimes", ("regimes",)),
    ("multi_timeframe", ("multi_timeframe",)),
    ("pattern_discovery", ("patterns",)),
    ("hypotheses", ("hypotheses",)),
    ("cross_market_and_causal", ("cross_market", "causal")),
    ("adversarial", ("adversarial",)),
    ("store_and_report", ("report",)),
]
STAGES = [s for _, group in STEPS for s in group]
DEPTHS: dict[str, dict[str, Any]] = {
    "quick": {
        "skip": {"zones", "support_resistance", "candles", "multi_timeframe", "adversarial"},
        "pattern_methods": ("precursor",),
        "max_bars": 20_000,
    },
    "standard": {
        "skip": set(),
        "pattern_methods": ("sax", "precursor", "segments"),
        "max_bars": 60_000,
    },
    "deep": {
        "skip": set(),
        "pattern_methods": tuple(patterns.METHODS),
        "max_bars": 200_000,
    },
}
OBJECTIVES = {
    "known": {"structure", "liquidity", "zones", "support_resistance", "candles", "hypotheses"},
    "novel": {"patterns"},
}


@dataclass
class Limits:
    max_workers: int = 2
    max_bars: int = 200_000
    max_job_seconds: float = 3600.0
    max_rss_mb: int = 4096
    max_scan_instruments: int = 10


class JobStopped(RuntimeError):
    """Raised at a stage boundary when a job is paused, cancelled or stopped."""

    def __init__(self, status: str) -> None:
        super().__init__(status)
        self.status = status


class LimitExceeded(RuntimeError):
    pass


def _rss_mb() -> float:
    # ru_maxrss is KiB on Linux: the peak of the whole process.
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def manual_config(
    *,
    dataset_id: str,
    version: str,
    timeframe: str | None = None,
    start: int | None = None,
    end: int | None = None,
    timeframes: list[str] | None = None,
    depth: str = "standard",
    objectives: list[str] | None = None,
    compare_with: list[dict[str, str]] | None = None,
    horizon: int = 10,
    seed: int = 0,
) -> dict[str, Any]:
    if depth not in DEPTHS:
        raise ValueError(f"depth must be one of {sorted(DEPTHS)}")
    for o in objectives or []:
        if o not in OBJECTIVES:
            raise ValueError(f"objective must be one of {sorted(OBJECTIVES)}")
    return {
        "dataset_id": dataset_id,
        "version": version,
        "timeframe": timeframe.upper() if timeframe else None,
        "start": start,
        "end": end,
        "timeframes": [t.upper() for t in (timeframes or ["H4", "D1"])],
        "depth": depth,
        "objectives": sorted(objectives or ["known", "novel"]),
        "compare_with": compare_with or [],
        "horizon": int(horizon),
        "seed": int(seed),
    }


def focus_targets(
    targets: list[dict[str, str]], include: list[str] | None
) -> list[dict[str, str]]:
    """The focus targets a scan covers: all of them, or those whose instrument
    is in ``include``."""
    if not include:
        return list(targets)
    return [t for t in targets if t["instrument"] in include]


class Orchestrator:
    def __init__(
        self,
        datasets: DatasetStore,
        store: IntelligenceStore,
        limits: Limits | None = None,
        data_root: Path | None = None,
    ) -> None:
        self.datasets = datasets
        self.store = store
        self.limits = limits or Limits()
        self.data_root = data_root
        self._flags: dict[str, str] = {}
        self._threads: dict[str, threading.Thread] = {}
        self._lock = threading.Lock()
        self._dispatcher: threading.Thread | None = None
        self._stop = threading.Event()
        self._paused = False
        self.recovered = store.recover_jobs()
        self._stage_hook: Callable[[str, str], None] | None = None  # tests
        # M27: the research focus (pair and timeframe targets), read when a
        # scheduled scan with ``use_focus`` fires. None means no focus store.
        self.focus_source: Callable[[], list[dict[str, str]]] | None = None

    # control ---------------------------------------------------------------------
    def submit(
        self, kind: str, config: dict[str, Any], *, priority: int = 0, requested_by: str = "user"
    ) -> tuple[dict[str, Any], bool]:
        if kind not in JOB_KINDS:
            raise ValueError(f"job kind must be one of {JOB_KINDS}")
        if kind == "manual":
            self.datasets.get(config["dataset_id"], config["version"])  # must exist
        return self.store.create_job(kind, config, priority, requested_by)

    def start(self) -> None:
        if self._dispatcher and self._dispatcher.is_alive():
            return
        self._stop.clear()
        self._dispatcher = threading.Thread(target=self._dispatch, daemon=True, name="research")
        self._dispatcher.start()

    def stop(self, wait: float = 30.0) -> None:
        """Stop dispatching; running jobs return to the queue at their next
        stage boundary with their checkpoint kept."""
        self._stop.set()
        with self._lock:
            for jid in list(self._threads):
                self._flags[jid] = "queued"
        deadline = time.time() + wait
        for th in list(self._threads.values()):
            th.join(max(0.0, deadline - time.time()))
        if self._dispatcher:
            self._dispatcher.join(max(0.0, deadline - time.time()))

    def pause_all(self) -> None:
        self._paused = True
        with self._lock:
            for jid in list(self._threads):
                self._flags[jid] = "paused"

    def resume_all(self) -> None:
        self._paused = False
        for j in self.store.jobs(status="paused"):
            self.store.update_job(j["job_id"], status="queued")

    def pause(self, job_id: str) -> dict[str, Any]:
        job = self._get(job_id)
        if job["status"] == "queued":
            return self.store.update_job(job_id, status="paused")
        if job["status"] == "running":
            self._flags[job_id] = "paused"
            return job
        raise ValueError(f"cannot pause a {job['status']} job")

    def resume(self, job_id: str) -> dict[str, Any]:
        job = self._get(job_id)
        if job["status"] not in ("paused", "failed"):
            raise ValueError(f"cannot resume a {job['status']} job")
        return self.store.update_job(job_id, status="queued", error="")

    def cancel(self, job_id: str) -> dict[str, Any]:
        job = self._get(job_id)
        if job["status"] in ("queued", "paused"):
            return self.store.update_job(job_id, status="cancelled")
        if job["status"] == "running":
            self._flags[job_id] = "cancelled"
            return job
        raise ValueError(f"cannot cancel a {job['status']} job")

    def status(self) -> dict[str, Any]:
        jobs = self.store.jobs(limit=500)
        counts = {
            s: sum(j["status"] == s for j in jobs)
            for s in ("queued", "running", "paused", "completed", "failed", "cancelled")
        }
        return {
            "dispatching": bool(self._dispatcher and self._dispatcher.is_alive()),
            "paused": self._paused,
            "workers": len(self._threads),
            "limits": asdict(self.limits),
            "counts": counts,
            "recovered_after_restart": self.recovered,
            "process_peak_rss_mb": round(_rss_mb(), 1),
        }

    def add_schedule(self, name: str, kind: str, config: dict[str, Any], interval_s: int) -> str:
        if interval_s < MIN_SCHEDULE_INTERVAL:
            raise ValueError(f"schedule interval must be at least {MIN_SCHEDULE_INTERVAL} s")
        if kind not in JOB_KINDS:
            raise ValueError(f"job kind must be one of {JOB_KINDS}")
        return self.store.add_schedule(name, kind, config, interval_s)

    def tick(self, now: float | None = None) -> list[str]:
        """Queue every due schedule once; returns the job ids queued."""
        now = time.time() if now is None else now
        queued = []
        for s in self.store.schedules():
            if s["enabled"] and s["next_run"] <= now:
                config = s["config"]
                if config.get("use_focus"):
                    targets = focus_targets(
                        self.focus_source() if self.focus_source else [],
                        config.get("include"),
                    )
                    if not targets:
                        # No focus now: the schedule waits for one instead of
                        # scanning every stored instrument.
                        self.store.set_schedule(s["schedule_id"], ran_at=now)
                        continue
                    config = {**config, "focus": targets}
                job, created = self.submit(
                    s["kind"], config, requested_by=f"schedule:{s['name']}"
                )
                if created:
                    queued.append(job["job_id"])
                self.store.set_schedule(s["schedule_id"], ran_at=now)
        return queued

    def run_now(self, job_id: str) -> dict[str, Any]:
        """Run one queued job in the calling thread (tests and CLI)."""
        self.store.update_job(job_id, status="running")
        self._work(job_id)
        return self._get(job_id)

    # internals --------------------------------------------------------------------
    def _get(self, job_id: str) -> dict[str, Any]:
        job = self.store.job(job_id)
        if job is None:
            raise KeyError(job_id)
        return job

    def _dispatch(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
                with self._lock:
                    for jid in [j for j, t in self._threads.items() if not t.is_alive()]:
                        self._threads.pop(jid, None)
                        self._flags.pop(jid, None)
                    room = self.limits.max_workers - len(self._threads)
                while room > 0 and not self._paused and not self._stop.is_set():
                    job = self.store.next_queued()
                    if job is None:
                        break
                    self.store.update_job(job["job_id"], status="running")
                    th = threading.Thread(target=self._work, args=(job["job_id"],), daemon=True)
                    with self._lock:
                        self._threads[job["job_id"]] = th
                    th.start()
                    room -= 1
            except Exception:  # noqa: BLE001 - the dispatcher must survive one bad tick
                traceback.print_exc()
            self._stop.wait(0.2)

    def _boundary(self, job_id: str, started: float) -> None:
        flag = self._flags.pop(job_id, None)
        if flag:
            raise JobStopped(flag)
        if time.time() - started > self.limits.max_job_seconds:
            raise LimitExceeded(f"job ran longer than {self.limits.max_job_seconds} s")
        if _rss_mb() > self.limits.max_rss_mb:
            raise LimitExceeded(f"process memory above {self.limits.max_rss_mb} MB")

    def _work(self, job_id: str) -> None:
        job = self._get(job_id)
        started = time.time()
        cpu0 = time.thread_time()
        cp = job["checkpoint"] or {}
        done: list[str] = cp.get("done", [])
        result: dict[str, Any] = cp.get("result", {"stages": {}})
        # Set before the run: the report stage reads it while the job is running.
        result["code_version"] = self.store._code_version
        try:
            runner = {
                "manual": self._manual,
                "autonomous_scan": self._scan,
                "acquire": self._acquire,
            }[job["kind"]]
            runner(job, done, result, started)
            result["resources"] = {
                "wall_s": round(time.time() - started, 2),
                "thread_cpu_s": round(time.thread_time() - cpu0, 2),
                "process_peak_rss_mb": round(_rss_mb(), 1),
            }
            self.store.update_job(
                job_id,
                status="completed",
                error="",
                progress=1.0,
                stage="done",
                result=jsonable(result),
                checkpoint={"done": done, "result": jsonable(result)},
                resources=result["resources"],
            )
        except JobStopped as stop:
            self.store.update_job(
                job_id, status=stop.status, checkpoint={"done": done, "result": jsonable(result)}
            )
        except Exception as exc:  # noqa: BLE001 - recorded on the job
            self.store.update_job(
                job_id,
                status="failed",
                error=f"{type(exc).__name__}: {exc}"[:2000],
                checkpoint={"done": done, "result": jsonable(result)},
                resources={"wall_s": round(time.time() - started, 2)},
            )

    def _checkpoint(self, job_id: str, stage: str, done: list[str], result: dict, total: int):
        done.append(stage)
        self.store.update_job(
            job_id,
            stage=stage,
            progress=round(len(done) / total, 3),
            checkpoint={"done": done, "result": jsonable(result)},
        )
        if self._stage_hook:
            self._stage_hook(job_id, stage)

    # manual research -----------------------------------------------------------------
    def load(self, cfg: dict[str, Any], max_bars: int) -> tuple[Bars, dict[str, Any]]:
        bars = self.datasets.load(cfg["dataset_id"], cfg["version"])
        info: dict[str, Any] = {
            "instrument": bars.instrument,
            "dataset_id": cfg["dataset_id"],
            "version": cfg["version"],
            "source": bars.source,
            "series": bars.series,
            "stored_timeframe": bars.timeframe,
            "lineage": self.datasets.lineage(cfg["dataset_id"], cfg["version"]),
        }
        tag = ""
        if cfg.get("start") or cfg.get("end"):
            lo = int(np.searchsorted(bars.t, cfg.get("start") or bars.t[0]))
            hi = int(np.searchsorted(bars.t, cfg.get("end") or bars.t[-1], side="right"))
            bars = bars.slice(lo, hi)
            tag += f":{cfg.get('start')}-{cfg.get('end')}"
        if cfg.get("timeframe") and cfg["timeframe"] != bars.timeframe:
            if timeframe_seconds(cfg["timeframe"]) < bars.step:
                raise BarsError("cannot research a timeframe finer than the stored data")
            bars = resample(bars, cfg["timeframe"])
            tag += f":{cfg['timeframe']}"
            info["resampled_to"] = cfg["timeframe"]
        if len(bars) > max_bars:
            info["trimmed"] = f"kept the last {max_bars} of {len(bars)} bars (limit)"
            bars = bars.slice(len(bars) - max_bars, len(bars))
            tag += f":last{max_bars}"
        bars.meta["dataset_version"] = cfg["version"] + tag
        info.update(
            label=dataset_label(bars),
            rows=len(bars),
            timeframe=bars.timeframe,
            start=int(bars.t[0]) if len(bars) else None,
            end=int(bars.t[-1]) if len(bars) else None,
        )
        if len(bars) < 500:
            raise ValueError(f"{len(bars)} bars after filtering; research needs at least 500")
        return bars, info

    def _resolve_compare(self, items: list[dict[str, str]], timeframe: str) -> dict[str, Bars]:
        out = {}
        for it in items:
            try:
                b = self.datasets.load(it["dataset_id"], it["version"])
                if b.timeframe != timeframe and timeframe_seconds(timeframe) > b.step:
                    b = resample(b, timeframe)
                if b.timeframe == timeframe:
                    out[b.instrument] = b
            except Exception:  # noqa: BLE001 - reported by the cross-market stage
                continue
        return out

    def _manual(self, job: dict, done: list[str], result: dict, started: float) -> None:
        cfg = job["config"]
        depth = DEPTHS[cfg.get("depth", "standard")]
        max_bars = min(self.limits.max_bars, depth["max_bars"])
        wanted = set(STAGES) - depth["skip"]
        objectives = set(cfg.get("objectives") or OBJECTIVES)
        for obj, stages in OBJECTIVES.items():
            if obj not in objectives:
                wanted -= stages
        bars, info = self.load(cfg, max_bars)
        result["dataset"] = info
        result["steps"] = [
            {"step": i + 1, "name": n, "stages": list(g)} for i, (n, g) in enumerate(STEPS)
        ]
        st = result["stages"]
        cache: dict[str, Any] = {}

        def events() -> list:
            if "events" not in cache:
                cache["events"] = structure.detect(bars) + liquidity.interactions(bars)
            return cache["events"]

        def regime() -> regimes.RegimeResult:
            if "regime" not in cache:
                cache["regime"] = regimes.classify(bars, seed=cfg.get("seed", 0))
            return cache["regime"]

        related = self._resolve_compare(cfg.get("compare_with", []), bars.timeframe)
        horizon = cfg.get("horizon", 10)
        seed = cfg.get("seed", 0)
        total = len(STAGES)
        for stage in STAGES:
            if stage in done:
                continue
            self._boundary(job["job_id"], started)
            if stage not in wanted:
                st[stage] = {"status": "skipped", "reason": "not in depth/objectives"}
            elif stage == "load":
                st[stage] = {"status": "ok", **info}
            elif stage == "data_quality":
                rep = data_quality.assess(bars)
                st[stage] = {"status": "ok", "accepted": rep.accepted, **rep.to_dict()}
                if not rep.accepted:
                    raise ValueError("data failed the quality gate; research stopped")
            elif stage == "profile":
                prof = profiles.build(
                    bars, related=related, code_version=self.store._code_version, horizon=horizon
                )
                self.store.save_profile(jsonable(prof))
                st[stage] = {"status": "ok", "profile_version": prof["profile_version"]}
            elif stage == "structure":
                ev = structure.detect(bars)
                self.store.save_events(ev, info["label"])
                counts: dict[str, int] = {}
                for e in ev:
                    counts[e.name] = counts.get(e.name, 0) + 1
                lg = structure.legs(bars, 5, structure.StructureParams())
                st[stage] = {
                    "status": "ok",
                    "counts": counts,
                    "legs": len(lg),
                    "state_at_end": structure.state_at(bars, len(bars) - 1),
                    "algorithm_version": structure.VERSION,
                }
            elif stage == "liquidity":
                lev = liquidity.interactions(bars)
                self.store.save_events(lev, info["label"])
                st[stage] = {
                    "status": "ok",
                    "summary": liquidity.summary(lev),
                    "note": liquidity.OBSERVABILITY_NOTE,
                }
            elif stage == "zones":
                lab = np.asarray(regime().rules["environment"]).astype(str)
                zs = zones.detect(bars)
                st[stage] = {
                    "status": "ok",
                    "zones": len(zs),
                    "stats": zones.zone_stats(bars, zs, seed=seed, regimes=lab),
                    "sensitivity": zones.sensitivity(bars)
                    if cfg.get("depth") == "deep"
                    else "deep depth only",
                }
            elif stage == "support_resistance":
                sev = sr.detect(bars)
                self.store.save_events(sev, info["label"])
                st[stage] = {
                    "status": "ok",
                    "events": len(sev),
                    "strength_and_decay": sr.strength_and_decay(bars, sev, horizon),
                }
            elif stage == "candles":
                cev = candles.detect(bars)
                st[stage] = {
                    "status": "ok",
                    "events": len(cev),
                    "combinations": candles.combinations(bars, horizon=horizon),
                }
            elif stage == "regimes":
                res = regime()
                tr = regimes.transitions(bars, res)
                self.store.save_events(tr, info["label"])
                st[stage] = {
                    "status": "ok",
                    "summary": regimes.summary(res),
                    "transitions": len(tr),
                    "transition_effects": regimes.transition_effects(
                        bars, *self._shift_events(events()), tr, horizon=horizon
                    ),
                }
            elif stage == "multi_timeframe":
                fr = mtf.frames(bars, cfg.get("timeframes", ["H4", "D1"]))
                studies = []
                for tf in fr:
                    if tf == bars.timeframe:
                        continue
                    tc = mtf.TemporalContext(bars, {bars.timeframe: bars, tf: fr[tf]})
                    for fam in ("internal_bos", "external_bos", "breakout"):
                        ltf = [e for e in events() if e.name in (f"{fam}_bull", f"{fam}_bear")]
                        studies.append(
                            mtf.combo_study(
                                bars,
                                ltf,
                                condition=f"{fam} with closed {tf} trend aligned",
                                htf_trend=tc.layers[tf]["trend"],
                                horizon=horizon,
                                seed=seed,
                            )
                        )
                st[stage] = {
                    "status": "ok",
                    "timeframes": list(fr),
                    "studies": mtf.finalize(studies),
                }
            elif stage == "patterns":
                lab = np.asarray(regime().rules["environment"]).astype(str)
                pr = patterns.discover(
                    bars,
                    methods=depth["pattern_methods"],
                    horizon=horizon,
                    seed=seed,
                    regime_labels=lab,
                    structure_events=events(),
                )
                for p in pr["patterns"]:
                    eid = self.store.save_pattern_evaluation(jsonable(p))
                    self.store.link(
                        "experiment",
                        job["job_id"],
                        "pattern",
                        p["dna"]["pattern_key"],
                        "evaluated_in",
                    )
                    p["evaluation_id"] = eid
                levels: dict[str, int] = {}
                for p in pr["patterns"]:
                    levels[p["evidence_level"]] = levels.get(p["evidence_level"], 0) + 1
                st[stage] = {
                    "status": "ok",
                    "considered": pr["considered"],
                    "levels": levels,
                    "procedure_cv": pr["procedure_cv"],
                    "patterns": [
                        {
                            "pattern_key": p["dna"]["pattern_key"],
                            "name": p["dna"]["name"],
                            "evidence_level": p["evidence_level"],
                        }
                        for p in pr["patterns"]
                    ],
                }
            elif stage == "hypotheses":
                ctx = hypotheses.Context(
                    bars=bars,
                    events=events(),
                    fwd={horizon: forward_atr_returns(bars, horizon)},
                    split=chrono_split(len(bars)),
                    regime_label=np.asarray(regime().rules["environment"]).astype(str),
                    related=related,
                )
                hr = hypotheses.HypothesisEngine(self.store).run(
                    bars, related=related, horizon=horizon, ctx=ctx
                )
                for r in hr["results"]:
                    self.store.link(
                        "experiment",
                        job["job_id"],
                        "hypothesis",
                        r["hypothesis"]["hypothesis_id"],
                        "tested_in",
                    )
                st[stage] = {
                    "status": "ok",
                    "tested": hr["tested"],
                    "outcome_counts": hr["outcome_counts"],
                    "skipped": hr["skipped"],
                }
            elif stage == "cross_market":
                if not related:
                    st[stage] = {"status": "skipped", "reason": "no comparison dataset available"}
                else:
                    rows = []
                    for sym, ob in related.items():
                        s_ = crossmarket.study(bars, ob)
                        self.store.save_relationship(jsonable(s_))
                        rows.append(
                            {
                                "with": sym,
                                "relationship": s_.get("relationship"),
                                "available": s_["available"],
                                "reason": s_.get("reason"),
                            }
                        )
                    st[stage] = {"status": "ok", "studies": rows}
            elif stage == "causal":
                lab = np.asarray(regime().rules["environment"]).astype(str)
                st[stage] = {
                    "status": "ok",
                    "incremental": observations.incremental(bars, events()),
                    "screen": observations.causal_frame(bars, events(), regimes=lab),
                }
            elif stage == "adversarial":
                st[stage] = self._adversarial(bars, st, related, horizon, seed)
            elif stage == "report":
                result["events_hash"] = events_hash(events())
                result["algorithm_versions"] = algorithm_versions()
                snapshot = {**job, "result": jsonable(result), "status": "completed"}
                rep = report.build(self.store, snapshot)
                rid = self.store.save_report(rep)
                st[stage] = {"status": "ok", "report_id": rid, "report_hash": rep["report_hash"]}
            self._checkpoint(job["job_id"], stage, done, result, total)

    @staticmethod
    def _shift_events(ev: list) -> tuple[np.ndarray, np.ndarray]:
        sel = [e for e in ev if e.name.startswith(("mss_", "external_bos_", "internal_choch_"))]
        return (
            np.array([e.confirm for e in sel], dtype=int),
            np.array([e.direction or 1 for e in sel], dtype=float),
        )

    def _adversarial(self, bars, st, related, horizon, seed) -> dict[str, Any]:
        """Challenge the strongest stored event families of this run."""
        candidates = [
            (["mss_bull", "mss_bear"], "structure"),
            (["liquidity_sweep"], "liquidity"),
            (["breakout_bull", "breakout_bear"], "structure"),
        ]
        out = []
        for names, fam in candidates:
            det = challenge.event_detector(names, fam)
            idx, dirs = det(bars)
            if len(idx) < 30:
                out.append({"finding": names, "verdict": "not_run", "reason": f"{len(idx)} events"})
                continue
            r = challenge.challenge(
                bars,
                idx,
                dirs,
                horizon=horizon,
                detector=det,
                detector_family=lambda s, n=names, f=fam: challenge.event_detector(n, f, s),
                other_instruments=related,
                seed=seed,
            )
            self.store.record_experiment(
                kind="adversarial_finding",
                subject=",".join(names),
                dataset=dataset_label(bars),
                dataset_hash=bars.content_hash(),
                series=bars.series,
                split={},
                params={"horizon": horizon, "family": fam},
                seed=seed,
                metrics=jsonable(r),
                verdict=r["verdict"],
                reasons=r["failed"],
                agent="adversarial_research",
            )
            out.append(
                {
                    "finding": names,
                    "verdict": r["verdict"],
                    "failed": r["failed"],
                    "edge_atr": r["edge_atr"],
                    "challenge_hash": r["challenge_hash"],
                }
            )
        return {"status": "ok", "challenges": out}

    # autonomous scan ---------------------------------------------------------------------
    def availability(
        self, include: list[str] | None = None, exclude: list[str] | None = None
    ) -> list[dict[str, Any]]:
        latest: dict[str, dict[str, Any]] = {}
        for d in self.datasets.list():
            inst = str(d["instrument"])
            if include and inst not in include:
                continue
            if exclude and inst in exclude:
                continue
            key = f"{inst}:{d['timeframe']}"
            if d["accepted"] and (key not in latest or d["created_at"] > latest[key]["created_at"]):
                latest[key] = d
        return sorted(latest.values(), key=lambda d: (str(d["instrument"]), str(d["timeframe"])))

    def focus_universe(
        self, targets: list[dict[str, str]], exclude: list[str] | None = None
    ) -> tuple[list[dict[str, Any]], list[str]]:
        """One stored dataset per focus target: the target's own timeframe when
        stored, otherwise the highest stored timeframe that divides it, which
        the research job then resamples to the target's timeframe."""
        stored = self.availability(None, exclude)
        chosen, missing = [], []
        for t in targets:
            step = timeframe_seconds(t["timeframe"])
            fits = []
            for d in stored:
                if d["instrument"] != t["instrument"]:
                    continue
                try:
                    s = timeframe_seconds(str(d["timeframe"]))
                except BarsError:
                    continue
                if s <= step and step % s == 0:
                    fits.append((s, d))
            if not fits:
                missing.append(f"{t['instrument']} {t['timeframe']}")
                continue
            s, d = max(fits, key=lambda x: x[0])
            chosen.append({**d, "target": f"{t['instrument']} {t['timeframe']}",
                           "research_timeframe": None if s == step else t["timeframe"]})
        return chosen, missing

    def _scan(self, job: dict, done: list[str], result: dict, started: float) -> None:
        cfg = job["config"]
        cap = min(
            int(cfg.get("max_instruments", self.limits.max_scan_instruments)), MAX_SCAN_INSTRUMENTS
        )
        stages = ["universe", "queue_research", "cross_instrument", "rankings"]
        st = result["stages"]
        for stage in stages:
            if stage in done:
                continue
            self._boundary(job["job_id"], started)
            if stage == "universe":
                if cfg.get("focus"):
                    avail, missing = self.focus_universe(cfg["focus"], cfg.get("exclude"))
                else:
                    avail = self.availability(cfg.get("include"), cfg.get("exclude"))
                    missing = []
                    tfs = cfg.get("timeframes")
                    if tfs:
                        avail = [d for d in avail if d["timeframe"] in tfs]
                chosen = avail[:cap]
                st[stage] = {
                    "status": "ok",
                    "available": len(avail),
                    "chosen": chosen,
                    "dropped_by_limit": max(0, len(avail) - cap),
                }
                if cfg.get("focus"):
                    st[stage]["focus"] = cfg["focus"]
                    st[stage]["targets_without_data"] = missing
            elif stage == "queue_research":
                children = []
                for d in st["universe"]["chosen"]:
                    c = manual_config(
                        dataset_id=d["dataset_id"],
                        version=d["version"],
                        timeframe=d.get("research_timeframe"),
                        depth=cfg.get("depth", "quick"),
                        horizon=cfg.get("horizon", 10),
                        seed=cfg.get("seed", 0),
                    )
                    prior = self.store.completed_job("manual", c)
                    if prior is not None:
                        children.append(
                            {
                                "job_id": prior["job_id"],
                                "instrument": d["instrument"],
                                "created": False,
                                "reused_completed": True,
                            }
                        )
                        continue
                    child, created = self.store.create_job(
                        "manual",
                        c,
                        int(cfg.get("child_priority", job["priority"])),
                        f"scan:{job['job_id']}",
                    )
                    children.append(
                        {
                            "job_id": child["job_id"],
                            "instrument": d["instrument"],
                            "created": created,
                        }
                    )
                st[stage] = {"status": "ok", "children": children}
            elif stage == "cross_instrument":
                chosen = st["universe"]["chosen"]
                rows = []
                for i in range(len(chosen)):
                    for k in range(i + 1, len(chosen)):
                        a_, b_ = chosen[i], chosen[k]
                        if (
                            a_["timeframe"] != b_["timeframe"]
                            or a_["instrument"] == b_["instrument"]
                        ):
                            continue
                        ba = self.datasets.load(a_["dataset_id"], a_["version"])
                        bb = self.datasets.load(b_["dataset_id"], b_["version"])
                        s_ = crossmarket.study(ba, bb)
                        self.store.save_relationship(jsonable(s_))
                        rows.append(
                            {
                                "pair": f"{ba.instrument}/{bb.instrument}",
                                "relationship": s_.get("relationship"),
                                "available": s_["available"],
                                "reason": s_.get("reason"),
                            }
                        )
                        self._boundary(job["job_id"], started)
                st[stage] = {"status": "ok", "pairs": rows}
            elif stage == "rankings":
                from research.intelligence import ranking

                mans = {}
                for d in st["universe"]["chosen"]:
                    mans[str(d["instrument"])] = self.datasets.get(
                        d["dataset_id"], d["version"]
                    ).manifest
                rk = ranking.rankings(self.store, mans)
                st[stage] = {
                    "status": "ok",
                    "instruments_to_research": rk["instruments_to_research"]["items"][:10],
                    "note": "snapshot at scan time; child jobs may still be running",
                }
            self._checkpoint(job["job_id"], stage, done, result, len(stages))

    # acquisition ----------------------------------------------------------------------------
    def _acquire(self, job: dict, done: list[str], result: dict, started: float) -> None:
        if self.data_root is None:
            raise ValueError("no research data root configured for acquisition")
        cfg = job["config"]
        res = asyncio.run(
            acquire.acquire(
                self.data_root,
                self.datasets,
                cfg["symbol"],
                date.fromisoformat(cfg["start"]),
                date.fromisoformat(cfg["end"]),
                delay=float(cfg.get("delay", 1.0)),
            )
        )
        result["stages"]["acquire"] = {"status": "ok", **res}
        self._checkpoint(job["job_id"], "acquire", done, result, 1)
