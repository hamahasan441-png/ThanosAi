"""Strategy eligibility service (Phase 13 section 2).

Registers packages against the Phase 08 strategy registry, reserves the
final holdout before anything is tuned, runs the gates in
``validation.py``, records every run (passed, failed, rejected for data,
refused, interrupted) as an immutable Phase 08 experiment, mirrors
failures into Phase 08 negative knowledge, and replays experiments.

The ladder ends at ``human_review_required``. No state is a permission to
trade, and nothing here can reach a live state: live trading is
hard-disabled in this build.
"""

from __future__ import annotations

import copy
import time
from collections.abc import Callable
from typing import Any

import numpy as np

from research.discovery.bars import Bars, dataset_label
from research.discovery.strategy import complexity, fingerprint
from research.trading import VERSION, validation
from research.trading.contracts import (
    SymbolSpec,
    package_version,
    rule_fingerprint,
    validate_package,
)
from research.trading.store import TradingError, TradingStore, sha

EXPERIMENT_KIND = "trading.validation"
REPLAY_KIND = "trading.replay"
PAPER_KIND = "trading.paper"

Loader = Callable[[str], tuple[Bars, list[str] | None]]  # label -> bars, declared types
SpecFor = Callable[[str], SymbolSpec | None]
EndOf = Callable[[str], int | None]  # dataset label -> last bar time (None = unknown)


def structure(rule: dict[str, Any]) -> str:
    """Fingerprint of a rule's shape with every number removed and the exit
    ignored. Two rules that differ only in parameters share it, so a failed
    holdout cannot be retried by changing parameters."""

    def strip(v: Any) -> Any:
        if isinstance(v, bool):
            return v
        if isinstance(v, (int, float)):
            return "#"
        if isinstance(v, dict):
            return {k: strip(x) for k, x in v.items()}
        if isinstance(v, list):
            return [strip(x) for x in v]
        return v

    body = {k: strip(v) for k, v in rule.items() if k not in ("exit", "name", "notes")}
    return sha(body)[:24]


class Eligibility:
    def __init__(
        self,
        store: TradingStore,
        research: Any,  # Phase 08 ResearchStore
        *,
        load: Loader,
        spec_for: SpecFor,
        end_of: EndOf,
        code_version: Callable[[], str],
    ) -> None:
        self.store = store
        self.research = research
        self.load = load
        self.spec_for = spec_for
        self.end_of = end_of
        self.code_version = code_version

    # --------------------------------------------------------- register
    def register(self, body: dict[str, Any], actor: str) -> tuple[dict[str, Any], bool]:
        validate_package(body)
        parent_sid = None
        if body.get("parent_version"):
            parent = self.store.package(body["parent_version"])
            if parent is None:
                raise TradingError("unknown parent version")
            parent_sid = parent["research_version_id"]
        rv = rule_fingerprint(body)
        reg = self.research.register_strategy(
            genome=body["rule"],
            version_id=rv,
            method="trading_package",
            seed=int(body["provenance"]["seed"]),
            complexity=complexity(body["rule"]),
            parents=[parent_sid] if parent_sid else [],
            created_by=actor[:64],
        )
        strategy_id = reg["strategy_id"]
        if body.get("parent_version"):
            strategy_id = self.store.package(body["parent_version"])["strategy_id"]
        pkg, created = self.store.add_package(
            body, strategy_id=strategy_id, research_version_id=rv, actor=actor
        )
        return pkg, created

    # ---------------------------------------------------------- holdout
    def _reservation(self, bars: Bars, discovery_end: int) -> dict[str, Any] | None:
        label, h = dataset_label(bars), bars.content_hash()
        start = int(np.searchsorted(bars.t, discovery_end, side="right"))
        need = max(validation.HOLDOUT_MIN_BARS, int(0.15 * len(bars)))
        existing = [
            r
            for r in self.store.reservations(500)
            if r["dataset"] == label and r["dataset_hash"] == h
        ]
        if existing:
            r = existing[0]
            # A reservation made for older discovery data may start before this
            # strategy's discovery end: then it is not independent for it.
            return r if r["start_index"] >= start else None
        if len(bars) - start < need:
            return None
        return self.store.reserve_holdout(
            dataset=label,
            dataset_hash=h,
            start_index=start,
            end_index=len(bars),
            start_time=int(bars.t[start]),
            end_time=int(bars.t[-1]),
            budget=validation.HOLDOUT_BUDGET,
            actor="system:trading",
        )

    def _reader(self, pkg: dict[str, Any], log: list[dict[str, Any]], replay: bool) -> Any:
        struct = structure(pkg["body"]["rule"])

        def read(res: dict[str, Any], purpose: str) -> str | None:
            cur = self.store.reservation(res["id"]) or res
            sid = pkg["strategy_id"]
            seen = any(
                a["strategy_id"] == sid for a in cur["accesses"] if a["outcome"] != "refused"
            )
            reason = None
            if cur["status"] == "compromised":
                reason = "the holdout is compromised; a newly reserved dataset is required"
            elif not replay and sid in cur["failed_strategies"]:
                reason = (
                    "this strategy already failed this holdout; a new reserved dataset is required"
                )
            elif not replay and struct in cur["failed_structures"]:
                reason = (
                    "a rule with the same structure failed this holdout; changing parameters "
                    "does not earn a new final evaluation"
                )
            elif not replay and not seen and cur["strategies_read"] >= cur["budget"]:
                reason = f"holdout budget of {cur['budget']} strategies is spent"
            elif replay and not seen:
                reason = "a replay may only re-read a holdout its strategy already read"
            outcome = "refused" if reason else ("replay" if replay else "opened")
            self.store.record_holdout_access(
                res["id"],
                version=pkg["version"],
                strategy_id=sid,
                purpose=purpose,
                outcome=outcome,
                detail={"structure": struct, "reason": reason},
            )
            log.append({"reservation": res["id"], "outcome": outcome, "reason": reason})
            return reason

        return read

    # --------------------------------------------------------- evaluate
    def evaluate(
        self,
        version: str,
        datasets: list[str],
        *,
        actor: str,
        replay_of: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Run the gates on the named datasets (labels) and record the run."""
        pkg = self.store.package(version)
        if pkg is None:
            raise TradingError(f"unknown package version {version}")
        body = pkg["body"]
        state = self.store.eligibility_state(version)
        if replay_of is None and state != "research_candidate":
            # A version is graded once; a change is a new version and a new experiment.
            raise TradingError(
                f"version is {state}; a material change must be registered as a new version"
            )
        started = time.time()
        sid = pkg["strategy_id"]
        trials = len(self.store.packages(strategy_id=sid, limit=500)) * max(
            1, len(validation.combos(body["rule"], body.get("tuning")))
        )
        log: list[dict[str, Any]] = []
        per: list[dict[str, Any]] = []
        verdict, reasons = "completed", []
        prov = body["provenance"]
        try:
            if body["provenance"]["discovery_series"] != "historical":
                raise _Reject("data_rejected", "discovered on synthetic data: never paper-eligible")
            disc_end = []
            for d in prov["datasets"]:
                end = self.end_of(d["label"])
                if end is None:
                    raise _Reject("invalid", f"provenance dataset {d['label']} cannot be resolved")
                disc_end.append(end)
                bars_p, _ = self.load(d["label"])
                if bars_p.content_hash() != d["hash"]:
                    raise _Reject("invalid", f"provenance dataset {d['label']} hash differs")
            if not datasets:
                raise _Reject("invalid", "name at least one validation dataset")
            for label in datasets:
                bars, declared = self.load(label)
                if replay_of is not None:
                    want = replay_of["params"]["datasets"].get(label)
                    if want != bars.content_hash():
                        raise _Reject("data_changed", f"{label} differs from the recorded run")
                spec = self.spec_for(bars.instrument)
                if spec is None:
                    per.append(
                        {
                            "dataset": label,
                            "verdict": "data_rejected",
                            "reasons": [f"no symbol specification for {bars.instrument}"],
                            "gates": [],
                        }
                    )
                    continue
                res = self._reservation(bars, max(disc_end))
                per.append(
                    validation.assess_dataset(
                        body,
                        validation.DatasetInput(bars, spec, res, declared),
                        strategy_id=sid,
                        trials=trials,
                        seed=int(prov["seed"]),
                        read_holdout=self._reader(pkg, log, replay=replay_of is not None),
                    )
                )
                hold = next(
                    (
                        g
                        for g in per[-1].get("gates", [])
                        if g["state"] == "untouched_holdout_validated"
                    ),
                    None,
                )
                if res is not None and hold is not None and replay_of is None:
                    # The result is what later refusals are based on: a failed
                    # strategy, or any rule of the same structure, is not
                    # evaluated on this holdout again.
                    outcome = "passed" if hold["passed"] else "failed"
                    self.store.record_holdout_access(
                        res["id"],
                        version=version,
                        strategy_id=sid,
                        purpose="final evaluation result",
                        outcome=outcome,
                        detail={"structure": structure(body["rule"])},
                    )
                    log.append({"reservation": res["id"], "outcome": outcome, "reason": None})
        except _Reject as exc:
            verdict, reasons = exc.verdict, [str(exc)]
        except Exception as exc:  # noqa: BLE001 - an interrupted run is recorded too
            verdict, reasons = "interrupted", [f"{type(exc).__name__}: {exc}"[:500]]
        summary = (
            validation.summarise(per) if per else {"state": "research_candidate", "failed": []}
        )
        if verdict == "completed":
            reasons = [
                f"{f['dataset']}: {f['state']} ({f.get('verdict')})" for f in summary["failed"]
            ]
        out = {
            "version": version,
            "strategy_id": sid,
            "verdict": verdict,
            "reached": summary["state"],
            "reasons": reasons,
            "datasets": per,
            "holdout_access": log,
            "seconds": round(time.time() - started, 2),
        }
        out["result_hash"] = sha(
            {
                "verdict": verdict,
                "reached": summary["state"],
                "datasets": [
                    {k: d.get(k) for k in ("dataset", "verdict", "gates", "final_params")}
                    for d in per
                ],
            }
        )
        exp = self._record(pkg, out, datasets, started, replay_of)
        out["experiment_id"] = exp
        if replay_of is None:
            self._apply(pkg, out, actor, exp)
        return out

    def _record(
        self,
        pkg: dict[str, Any],
        out: dict[str, Any],
        datasets: list[str],
        started: float,
        replay_of: dict[str, Any] | None,
    ) -> str:
        hashes = {d["dataset"]: d.get("dataset_hash") for d in out["datasets"]}
        for label in datasets:
            hashes.setdefault(label, None)
        parent_exp = None
        if pkg["parent_version"]:
            prev = self.research.experiments(kind=EXPERIMENT_KIND, limit=500)
            parent_exp = next(
                (
                    e["id"]
                    for e in prev
                    if e["params"].get("package_version") == pkg["parent_version"]
                ),
                None,
            )
        rec = self.research.record_experiment(
            kind=REPLAY_KIND if replay_of else EXPERIMENT_KIND,
            subject=f"{pkg['strategy_id']}:{pkg['version'][:16]}"[:64],
            dataset=",".join(datasets)[:160],
            dataset_hash=sha(sorted((k, v or "") for k, v in hashes.items())),
            series="historical",
            split={
                d["dataset"]: {
                    "research": [0, d.get("research_bars")],
                    "holdout": (d.get("holdout") or {}).get("bars"),
                    "embargo": d.get("embargo"),
                }
                for d in out["datasets"]
            },
            params={
                "package_version": pkg["version"],
                "strategy_id": pkg["strategy_id"],
                "parent_version": pkg["parent_version"],
                "parent_experiment": parent_exp,
                "replay_of": replay_of["id"] if replay_of else None,
                "datasets": hashes,
                "costs": pkg["body"]["costs"],
                "tuning": pkg["body"].get("tuning"),
                "folds": {
                    "cv_folds": validation.CV_FOLDS,
                    "wf_segments": validation.WF_SEGMENTS,
                    "purge": "trade information interval [signal, exit]",
                    "embargo": "max(20, max_bars + entry delay)",
                },
                "holdout_access": out["holdout_access"],
                "algorithm_versions": {
                    "trading": VERSION,
                    "rule": fingerprint(pkg["body"]["rule"]),
                },
                "code_version": self.code_version(),
                "started_at": started,
            },
            seed=int(pkg["body"]["provenance"]["seed"]),
            metrics={
                "reached": out["reached"],
                "verdict": out["verdict"],
                "result_hash": out["result_hash"],
                "seconds": out["seconds"],
                "datasets": [
                    {
                        "dataset": d["dataset"],
                        "verdict": d.get("verdict"),
                        "gates": [
                            {"state": g["state"], "passed": g["passed"]} for g in d.get("gates", [])
                        ],
                    }
                    for d in out["datasets"]
                ],
            },
            # A completed run passed only if it reached paper_eligible; how far
            # it got is in metrics["reached"].
            verdict=out["verdict"]
            if out["verdict"] != "completed"
            else ("passed" if out["reached"] == "paper_eligible" else "rejected"),
            reasons=out["reasons"],
            agent="trading",
        )
        return rec["id"]

    def _apply(self, pkg: dict[str, Any], out: dict[str, Any], actor: str, exp: str) -> None:
        version = pkg["version"]
        reached = out["reached"]
        gate_failed = any(not g["passed"] for d in out["datasets"] for g in d.get("gates", []))
        passed = validation.LADDER.index(reached)
        for state in validation.LADDER[1 : passed + 1]:
            self.store.add_eligibility(
                version, state, {"experiment_id": exp, "source": "validation"}, actor, exp
            )
        if reached != "paper_eligible" and not gate_failed:
            # Nothing was graded (bad input, missing data or spec, interruption):
            # the experiment is recorded and the version stays a candidate.
            return
        if reached != "paper_eligible":
            self.store.add_eligibility(
                version,
                validation.REJECTED,
                {"reached": reached, "reasons": out["reasons"], "verdict": out["verdict"]},
                actor,
                exp,
            )
            body = pkg["body"]
            first = (out["datasets"] or [{}])[0]
            self.research.add_negative(
                fingerprint=rule_fingerprint(body),
                kind="strategy",
                hypothesis=f"trading package {body['name']}",
                method="trading.eligibility",
                instrument=",".join(body["instruments"])[:32],
                timeframe=",".join(body["timeframes"])[:8],
                dataset=str(first.get("dataset", ""))[:160],
                data_end=0,
                failure_reason=("; ".join(out["reasons"]) or out["verdict"])[:2000],
                failed_tests=[f["state"] for f in validation.summarise(out["datasets"])["failed"]]
                if out["datasets"]
                else [out["verdict"]],
                metrics={"reached": reached, "experiment_id": exp},
                conditions={"package_version": version},
                agent="trading",
                tags=["trading", "eligibility"],
            )

    # ----------------------------------------------------------- replay
    def replay(self, experiment_id: str, actor: str) -> dict[str, Any]:
        exp = self.research.experiment(experiment_id)
        if exp is None or exp["kind"] != EXPERIMENT_KIND:
            raise TradingError(f"unknown validation experiment {experiment_id}")
        p = exp["params"]
        out: dict[str, Any] = {
            "experiment_id": experiment_id,
            "original": exp["metrics"].get("result_hash"),
            "integrity": self.research.verify_experiment(experiment_id),
        }
        if (
            p.get("code_version") != self.code_version()
            or p.get("algorithm_versions", {}).get("trading") != VERSION
        ):
            out |= {"verdict": "code_changed", "replayed": None}
        else:
            labels = list(p["datasets"])
            res = self.evaluate(p["package_version"], labels, actor=actor, replay_of=exp)
            out["replayed"] = res["result_hash"]
            out["replay_experiment_id"] = res["experiment_id"]
            if res["verdict"] == "data_changed":
                out["verdict"] = "data_changed"
            else:
                out["verdict"] = (
                    "reproduced" if res["result_hash"] == out["original"] else "not_reproduced"
                )
        self.store.journal("experiment.replay", experiment_id, {"verdict": out["verdict"]}, actor)
        return out

    # ------------------------------------------------------------ paper
    def start_paper(self, version: str, actor: str) -> None:
        st = self.store.eligibility_state(version)
        if st == "paper_eligible":
            self.store.add_eligibility(
                version, "paper_testing", {"note": "paper account started"}, actor
            )
        elif st not in ("paper_testing", "paper_validated", "human_review_required"):
            raise TradingError(f"version is {st}; paper trading needs paper_eligible")

    def review_paper(
        self, account: dict[str, Any], trades: list[dict[str, Any]], actor: str
    ) -> dict:
        """Paper results against the package's failure conditions. Passing
        moves the version to ``human_review_required``, which grants nothing."""
        pkg = self.store.package(account["package_version"])
        assert pkg is not None
        fc = pkg["body"]["failure_conditions"]
        closed = [t for t in trades if t["state"] == "closed"]
        rs = np.array([float(t["detail"].get("r_multiple", 0.0)) for t in closed])
        st = account["state"]
        min_trades = int(fc.get("min_trades", validation.DEFAULT_MIN_HOLDOUT_TRADES))
        dd = float(st.get("max_drawdown", 0.0))
        problems = []
        if len(rs) < min_trades:
            problems.append(f"{len(rs)} closed paper trades; {min_trades} needed")
        if len(rs) and rs.mean() <= float(fc.get("min_expectancy_r", 0.0)):
            problems.append(f"paper expectancy {rs.mean():.4f} R is not above the minimum")
        if "max_drawdown" in fc and dd >= float(fc["max_drawdown"]):
            problems.append(f"paper drawdown {dd:.4f} reached the failure limit")
        if st.get("halted_reason"):
            problems.append(f"the account was halted: {st['halted_reason']}")
        first = st.get("first_bar_time")
        if first is None or float(first) < float(pkg["created_at"]):
            # Bars older than the package could have shaped it: a replay is
            # useful, but it is not forward paper evidence.
            problems.append(
                "paper bars start before the package was registered: replay, not forward evidence"
            )
        verdict = "paper_validated" if not problems else "paper_not_validated"
        rec = self.research.record_experiment(
            kind=PAPER_KIND,
            subject=f"{pkg['strategy_id']}:{account['account_id'][:16]}"[:64],
            dataset=str(account["feed"].get("label", ""))[:160],
            dataset_hash=str(account["feed"].get("hash", "")),
            series=str(account["feed"].get("series", "historical"))[:16],
            split={"cursor": st.get("cursor")},
            params={"package_version": pkg["version"], "account_id": account["account_id"]},
            seed=int(account["seed"]),
            metrics={
                "closed_trades": int(len(rs)),
                "mean_r": float(rs.mean()) if len(rs) else None,
                "max_drawdown": dd,
                "equity": st.get("equity"),
            },
            verdict=verdict,
            reasons=problems,
            agent="trading",
        )
        cur = self.store.eligibility_state(pkg["version"])
        if verdict == "paper_validated" and cur == "paper_testing":
            self.store.add_eligibility(
                pkg["version"], "paper_validated", {"experiment_id": rec["id"]}, actor, rec["id"]
            )
            self.store.add_eligibility(
                pkg["version"],
                "human_review_required",
                {"note": "a person must review; this state grants no permission to trade live"},
                actor,
                rec["id"],
            )
        return {"verdict": verdict, "problems": problems, "experiment_id": rec["id"]}


class _Reject(Exception):
    def __init__(self, verdict: str, message: str) -> None:
        super().__init__(message)
        self.verdict = verdict


def new_version(body: dict[str, Any], parent: str, **changes: Any) -> dict[str, Any]:
    """A modified copy of a package with ``parent_version`` set."""
    nb = copy.deepcopy(body)
    nb.update(changes)
    nb["parent_version"] = parent

    def core(b: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in b.items() if k != "parent_version"}

    if package_version(core(nb)) == package_version(core(body)):
        raise TradingError("no material change")
    return nb
