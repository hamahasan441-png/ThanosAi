"""Meta-research: which discovery methods work, and how to spend the budget.

* **Method registry**: every method the engine can run, with its version,
  family, the parameters it accepts and which of those are protected.
* **Run records**: each method run is stored (kind ``method_run``) with its
  candidates, survivors, reproductions and seconds.
* **Performance**: per method, the reproduction rate with a Beta(1, 1)
  posterior and a 90% interval, and the seconds spent per reproduced result.
* **Allocation**: Thompson sampling over those posteriors proposes how to
  split the next cycle's time budget. It is a recommendation, recorded as a
  decision, beside the equal-split baseline. It changes nothing by itself.
* **Meta-experiments**: a change to a method's parameters is evaluated on a
  calibration suite with planted truth (power and false-positive rate) for
  the baseline and the candidate. It is adopted only if power does not fall
  and the false-positive rate does not rise beyond a tolerance; every
  adoption is a new version and the previous one can be restored.

Boundaries. Meta-research may only change *search* parameters. Validation
thresholds (alpha, null-run counts, sign-agreement rules, split fractions)
are protected: no meta-experiment can loosen the standard a result is judged
by. It cannot touch security policy, permissions, trading or approvals; this
module has no access to them.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np

from research.amqi_x.knowledge import KnowledgeStore

CODE_VERSION = "infinity-meta-1"


@dataclass(frozen=True)
class Method:
    id: str
    version: str
    family: str
    description: str
    tunable: tuple[str, ...]
    protected: tuple[str, ...]
    defaults: dict[str, Any]


METHODS: dict[str, Method] = {
    m.id: m
    for m in (
        Method(
            "information_scan",
            "1",
            "information-theoretic discovery",
            "MI and transfer entropy with shift nulls, BH, and one later-split re-test",
            tunable=("bins", "lags"),
            protected=("alpha", "permutations", "split"),
            defaults={"bins": 6, "lags": [1, 2], "alpha": 0.05, "permutations": 199},
        ),
        Method(
            "sparse_regression",
            "1",
            "mathematical discovery",
            "STLSQ over a dimensionally filtered term library with a pipeline null",
            tunable=("thresholds",),
            protected=("alpha", "null_runs", "min_sign_agreement", "splits"),
            defaults={"thresholds": 12, "alpha": 0.05, "null_runs": 19},
        ),
        Method(
            "genetic_programming",
            "1",
            "symbolic regression",
            "dimension-checked expression trees with parsimony and a pipeline null",
            tunable=("population", "generations", "max_depth", "parsimony"),
            protected=("alpha", "null_runs", "min_sign_agreement", "splits"),
            defaults={
                "population": 120,
                "generations": 20,
                "max_depth": 4,
                "parsimony": 0.002,
                "alpha": 0.05,
                "null_runs": 19,
            },
        ),
        Method(
            "template_test",
            "1",
            "cross-disciplinary model templates (M14)",
            "one pre-specified physics, control or game-theory model per question, with its "
            "own null, a placebo and a training/test split",
            tunable=("templates",),
            protected=("alpha", "null_runs", "split"),
            defaults={"templates": [], "alpha": 0.05, "null_runs": 99},
        ),
    )
}


class MetaError(ValueError):
    pass


def beta_interval(successes: int, trials: int, level: float = 0.9) -> tuple[float, float, float]:
    """Posterior mean and equal-tailed interval of Beta(1+s, 1+f), from
    40k draws with a fixed seed (deterministic, no SciPy)."""
    a, b = 1 + successes, 1 + max(0, trials - successes)
    draws = np.random.default_rng(12345).beta(a, b, size=40_000)
    lo, hi = np.quantile(draws, [(1 - level) / 2, 1 - (1 - level) / 2])
    return a / (a + b), float(lo), float(hi)


class MetaResearch:
    def __init__(self, store: KnowledgeStore) -> None:
        self.store = store

    # ---------------------------------------------------------- run records
    def record_run(
        self,
        *,
        method: str,
        question_key: str,
        dataset: str,
        instrument: str,
        timeframe: str,
        data_end: int,
        candidates: int,
        survivors: int,
        reproduced: int,
        seconds: float,
        parameters: dict[str, Any],
        cycle_id: str,
        parents: list[tuple[str, str]] | None = None,
    ) -> dict[str, Any]:
        if method not in METHODS:
            raise MetaError(f"unknown method {method!r}")
        if not 0 <= reproduced <= survivors <= candidates:
            raise MetaError("need 0 <= reproduced <= survivors <= candidates")
        return self.store.add(
            kind="method_run",
            source="infinity.meta",
            dataset=dataset,
            instrument=instrument,
            timeframe=timeframe,
            series="historical",
            data_end=data_end,
            code_version=CODE_VERSION,
            config={"cycle": cycle_id, "method": method, "question": question_key},
            evidence_grade="not_graded",
            confidence={"basis": "counts"},
            limitations=["counts depend on the questions asked and the data available"],
            title=f"{method} on {question_key}"[:300],
            payload={
                "epistemic": "observation",
                "method": method,
                "method_version": METHODS[method].version,
                "question": question_key,
                "candidates": candidates,
                "survivors": survivors,
                "reproduced": reproduced,
                "seconds": round(float(seconds), 3),
                "parameters": parameters,
                "cycle_id": cycle_id,
            },
            parents=parents,
        )

    def record_verification(
        self,
        *,
        method: str,
        run_id: str,
        record_id: str,
        verdict: str,
        dataset: str,
        instrument: str,
        timeframe: str,
        data_end: int,
    ) -> dict[str, Any]:
        """One M9 verification outcome for a finding produced by ``method``.
        Stored as a ``method_run`` with ``stage = verification``; it never
        counts as a discovery run."""
        if method not in METHODS:
            raise MetaError(f"unknown method {method!r}")
        return self.store.add(
            kind="method_run",
            source="infinity.meta",
            dataset=dataset,
            instrument=instrument,
            timeframe=timeframe,
            series="historical",
            data_end=data_end,
            code_version=CODE_VERSION,
            config={"verification": run_id, "method": method},
            evidence_grade="not_graded",
            confidence={"basis": "verification verdict"},
            limitations=["one verification of one finding"],
            title=f"verification of a {method} finding: {verdict}"[:300],
            payload={
                "epistemic": "observation",
                "stage": "verification",
                "method": method,
                "method_version": METHODS[method].version,
                "run_id": run_id,
                "record_id": record_id,
                "verdict": verdict,
            },
            parents=[(record_id, "tests")],
        )

    def verification_performance(self) -> dict[str, Any]:
        runs = [
            r
            for r in self.store.records(kind="method_run", limit=500)
            if r["payload"].get("stage") == "verification"
        ]
        out: dict[str, dict[str, Any]] = {}
        for m in METHODS:
            mine = [r["payload"]["verdict"] for r in runs if r["payload"]["method"] == m]
            robust = sum(v == "robust_under_stress" for v in mine)
            mean, lo, hi = beta_interval(robust, len(mine))
            out[m] = {
                "verified": len(mine),
                "by_verdict": {v: mine.count(v) for v in sorted(set(mine))},
                "robust": robust,
                "robust_rate_posterior_mean": round(mean, 4),
                "robust_rate_90": [round(lo, 4), round(hi, 4)],
            }
        return {"methods": out, "verifications_considered": len(runs)}

    def performance(self) -> dict[str, Any]:
        runs = [
            r
            for r in self.store.records(kind="method_run", limit=500)
            if r["payload"].get("stage") != "verification"
        ]
        agg: dict[str, dict[str, float]] = {
            m: {"runs": 0, "candidates": 0, "survivors": 0, "reproduced": 0, "seconds": 0.0}
            for m in METHODS
        }
        for r in runs:
            p = r["payload"]
            a = agg.setdefault(
                p["method"],
                {"runs": 0, "candidates": 0, "survivors": 0, "reproduced": 0, "seconds": 0.0},
            )
            a["runs"] += 1
            for k in ("candidates", "survivors", "reproduced", "seconds"):
                a[k] += p[k]
        out = {}
        for m, a in agg.items():
            mean, lo, hi = beta_interval(int(a["reproduced"]), int(a["candidates"]))
            out[m] = {
                **{k: (round(v, 3) if isinstance(v, float) else int(v)) for k, v in a.items()},
                "reproduction_rate_posterior_mean": round(mean, 4),
                "reproduction_rate_90": [round(lo, 4), round(hi, 4)],
                "seconds_per_reproduced": (
                    round(a["seconds"] / a["reproduced"], 3) if a["reproduced"] else None
                ),
            }
        return {
            "methods": out,
            "runs_considered": len(runs),
            "definition": "reproduction rate = reproduced / candidates; Beta(1,1) prior",
            "verification": self.verification_performance(),
        }

    def allocate(
        self, budget_seconds: float, *, seed: int = 0, draws: int = 2000
    ) -> dict[str, Any]:
        """Thompson-sampling share of the next budget, next to the equal
        baseline. Recorded as a decision; applied only by an explicit caller."""
        perf = self.performance()["methods"]
        names = sorted(METHODS)
        rng = np.random.default_rng(seed)
        wins = dict.fromkeys(names, 0)
        for _ in range(draws):
            best, best_v = names[0], -1.0
            for m in names:
                p = perf[m]
                v = rng.beta(1 + p["reproduced"], 1 + max(0, p["candidates"] - p["reproduced"]))
                # cost-aware: reproduction probability per second spent per run
                per_run = p["seconds"] / p["runs"] if p["runs"] else 1.0
                v = v / max(per_run, 1e-3)
                if v > best_v:
                    best, best_v = m, v
            wins[best] += 1
        # Every method keeps a floor of 10% so none is starved of evidence.
        floor = 0.1
        free = 1.0 - floor * len(names)
        share = {m: floor + free * wins[m] / draws for m in names}
        rec = {
            "budget_seconds": budget_seconds,
            "recommended_seconds": {m: round(budget_seconds * share[m], 2) for m in names},
            "baseline_equal_seconds": {m: round(budget_seconds / len(names), 2) for m in names},
            "policy": "Thompson sampling on reproduction rate per second; 10% floor per method",
            "status": "recommendation only",
        }
        rec["decision_id"] = self.store.decide(
            kind="meta_allocation",
            subject="next-cycle method budget",
            decision="recommended",
            reason=rec["policy"],
            scores=rec,
        )
        return rec

    # ---------------------------------------------------- meta-experiments
    def experiment(
        self,
        *,
        method: str,
        candidate: dict[str, Any],
        evaluate: Callable[[dict[str, Any]], dict[str, float]],
        fpr_tolerance: float = 0.0,
    ) -> dict[str, Any]:
        """Compare ``candidate`` parameters with the active version on a
        calibration suite. ``evaluate(params)`` returns ``power`` (share of
        planted signals recovered) and ``false_positive_rate`` (share of null
        tasks called interesting), measured on the same tasks for both."""
        if method not in METHODS:
            raise MetaError(f"unknown method {method!r}")
        spec = METHODS[method]
        bad = [k for k in candidate if k not in spec.tunable]
        protected = [k for k in candidate if k in spec.protected]
        if protected:
            raise MetaError(f"protected validation parameters cannot be changed: {protected}")
        if bad:
            raise MetaError(f"not tunable for {method}: {bad}")
        active = self.active(method)
        baseline_params = active["parameters"]
        trial_params = {**baseline_params, **candidate}
        started = time.monotonic()
        base = evaluate(baseline_params)
        cand = evaluate(trial_params)
        for r in (base, cand):
            if not {"power", "false_positive_rate"} <= set(r):
                raise MetaError("evaluate must return power and false_positive_rate")
        adopt = (
            cand["power"] >= base["power"]
            and cand["false_positive_rate"] <= base["false_positive_rate"] + fpr_tolerance
            and (
                cand["power"] > base["power"]
                or cand.get("seconds", math.inf) < base.get("seconds", math.inf)
            )
        )
        version = active["version"] + 1 if adopt else active["version"]
        rec = self.store.add(
            kind="meta_experiment",
            source="infinity.meta",
            dataset="calibration:planted-truth",
            instrument="",
            timeframe="",
            series="synthetic",
            data_end=0,
            code_version=CODE_VERSION,
            config={"method": method, "from": active["version"], "candidate": trial_params},
            evidence_grade="experimental",
            confidence={"basis": "calibration suite with known truth"},
            limitations=[
                "calibration tasks are synthetic; market power may differ",
                "only search parameters are tunable; validation thresholds are protected",
            ],
            title=f"meta-experiment {method} v{active['version']} -> candidate"[:300],
            payload={
                "epistemic": "observation",
                "method": method,
                "baseline": {"version": active["version"], "parameters": baseline_params, **base},
                "candidate": {"parameters": trial_params, **cand},
                "decision": "adopted" if adopt else "kept_baseline",
                "version": version,
                "parameters": trial_params if adopt else baseline_params,
                "previous_version": active["version"],
                "previous_parameters": baseline_params,
                "seconds": round(time.monotonic() - started, 3),
            },
            parents=[(active["record_id"], "revises")] if adopt and active["record_id"] else None,
        )
        self.store.decide(
            kind="meta_experiment",
            subject=f"{method} parameters",
            decision="adopted" if adopt else "kept_baseline",
            reason=(
                f"power {base['power']:.3g}->{cand['power']:.3g}, "
                f"FPR {base['false_positive_rate']:.3g}->{cand['false_positive_rate']:.3g}"
            ),
            scores={"baseline": base, "candidate": cand},
        )
        return rec

    def active(self, method: str) -> dict[str, Any]:
        """The newest adopted or rolled-back version, else the registry default."""
        recs = [
            r
            for r in self.store.records(kind="meta_experiment", limit=500)
            if r["payload"].get("method") == method
            and r["payload"].get("decision") in ("adopted", "rolled_back")
        ]
        if not recs:
            return {"version": 1, "parameters": dict(METHODS[method].defaults), "record_id": None}
        newest = max(recs, key=lambda r: (r["payload"]["version"], r["created_at"]))
        return {
            "version": newest["payload"]["version"],
            "parameters": newest["payload"]["parameters"],
            "record_id": newest["record_id"],
        }

    def rollback(self, method: str, reason: str) -> dict[str, Any]:
        """Restore the parameters that were active before the current version,
        as a new version (the history is not rewritten)."""
        cur = self.active(method)
        if cur["record_id"] is None:
            raise MetaError("nothing to roll back: the registry default is active")
        prev = self.store.get(cur["record_id"])["payload"]
        rec = self.store.add(
            kind="meta_experiment",
            source="infinity.meta",
            dataset="calibration:planted-truth",
            instrument="",
            timeframe="",
            series="synthetic",
            data_end=0,
            code_version=CODE_VERSION,
            config={"method": method, "rollback_of": cur["version"], "reason": reason},
            evidence_grade="not_graded",
            confidence={"basis": "operator rollback"},
            limitations=["restores parameters; does not re-run the calibration"],
            title=f"rollback {method} v{cur['version']}"[:300],
            payload={
                "epistemic": "observation",
                "method": method,
                "decision": "rolled_back",
                "version": cur["version"] + 1,
                "parameters": prev["previous_parameters"],
                "restored_from_version": prev["previous_version"],
                "reason": reason,
            },
            parents=[(cur["record_id"], "revises")],
        )
        self.store.decide(
            kind="meta_rollback",
            subject=f"{method} parameters",
            decision="rolled_back",
            reason=reason,
        )
        return rec
