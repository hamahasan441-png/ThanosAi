"""THANOS Infinity M22: verification of template ``model_test`` records.

M9 (``verification.py``) verifies equations and information relations: it
rebuilds their structure and refits it. A non-linear template result
(scaling, events, tail, levels, spread, physics) is a ``model_test`` record
whose claim is a statistic against its own null, so M9 cannot replay it.
Linear templates whose claim is the whole equation are stored as equations
and stay with M9; the nested linear test (PI feedback) is refused here too,
because it needs the cycle's state variables and a nested holdout test.

Four stages, each an immutable ``verification_stage`` record, run in the M9
step protocol (at least one stage per call, finished stages reused):

* **integrity**: the dataset version loads, the record hash verifies, the
  rows are exactly those the cycle read (its row count up to its
  ``data_end``), and a substituted later version must agree with the
  candidate's own version on those rows;
* **reproduction**: the template runs again on those rows with the cycle's
  recorded seed and null runs and the configured alpha, and must give the
  same status and parameters;
* **placebo**: the template on data with its claimed structure removed must
  not pass;
* **holdout**: the claim is tested once on untouched holdout rows through
  ``HoldoutRegistry`` (budget, access log, refusal of adaptive reuse). Every
  threshold, step, side and coefficient is fixed from the research result;
  only the test statistic and its own null are computed on the holdout. An
  earlier active holdout on the instrument refuses the evaluation and a
  later one bounds the rows (the M20 guard). The holdout is not read when an
  earlier stage failed, so its budget is kept.

Verdicts: ``out_of_sample_supported`` (every stage passed; grade
``out_of_sample_validated``), ``rejected`` (integrity failed, the placebo
passed, or the holdout rejected the claim) and ``inconclusive`` (not
reproduced, or no holdout evaluated). There is no stress suite and no cost
model, so a template is never ``robust_under_stress`` here, and nothing is
``economically_relevant``.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from research.amqi_x.knowledge import KnowledgeStore, RecordRow, _record, digest
from research.discovery.bars import Bars
from research.infinity import controls, physics
from research.infinity import templates as tp
from research.infinity.graph import KnowledgeGraph, claim
from research.infinity.holdout import HoldoutError, HoldoutRegistry
from research.infinity.mathlab import null_p
from research.infinity.meta import MetaResearch
from research.infinity.verification import VerificationError, VerifyConfig, new_run_id

VERSION = "infinity-template-verify-1"
SOURCE = "infinity.verify_template"
METHOD = "template"
STAGES = ("integrity", "reproduction", "placebo", "holdout")
VERDICTS = ("out_of_sample_supported", "rejected", "inconclusive")
GRADE = {"out_of_sample_supported": "out_of_sample_validated", "rejected": "rejected",
         "inconclusive": "inconclusive"}
MIN_HOLDOUT_ROWS = 600

Loader = Callable[[str, str], Bars]


class TemplateVerificationError(VerificationError):
    pass


def _clean(v: Any) -> Any:
    """JSON-safe and rounded to 6 decimals, so result hashes are stable."""
    if isinstance(v, (bool, np.bool_)):
        return bool(v)
    if isinstance(v, (int, np.integer)):
        return int(v)
    if isinstance(v, (float, np.floating)):
        f = float(v)
        return round(f, 6) if math.isfinite(f) else None
    if isinstance(v, dict):
        return {str(k): _clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, np.ndarray)):
        return [_clean(x) for x in v]
    return v


def is_template_record(rec: dict[str, Any] | None) -> bool:
    return bool(rec) and rec["kind"] == "model_test" and "template" in rec["payload"]


@dataclass
class _Ctx:
    record: dict[str, Any]
    result: dict[str, Any]
    template: tp.Template
    label: str  # the dataset version verified on
    bars_full: Bars
    bars: Bars  # the rows the cycle read
    seed: int
    null_runs: int
    cfg: VerifyConfig


# ------------------------------------------------------------ holdout tests
def _rel_spread_next(bars: Bars) -> np.ndarray:
    c = bars.close.astype(float)
    sp = bars.spread.astype(float) if bars.spread is not None else np.full(c.shape, np.nan)
    with np.errstate(divide="ignore", invalid="ignore"):
        rel = np.where(c > 0, sp / c, np.nan)
    y = np.full(c.shape, np.nan)
    y[:-1] = rel[1:]
    return y


def holdout_test(t: tp.Template, res: dict[str, Any], hold: Bars, research: Bars, *,
                 alpha: float, null_runs: int, seed: int) -> dict[str, Any]:
    """The template's claim on the holdout rows alone. Thresholds, the level
    step, the side of H and the fitted coefficients come from the research
    result ``res`` (or the research rows), never from the holdout. Returns
    ``passed`` (None when the rows cannot be tested), the statistic and p."""
    ok, why = t.testable(hold)
    if not ok:
        return {"passed": None, "reason": why, "rows": len(hold)}
    rng = np.random.default_rng(seed + 31_337)
    st = res.get("statistic") or {}
    par = res.get("parameters") or {}
    r = tp._returns(hold)  # noqa: SLF001 - the template's own definition of a return
    out: dict[str, Any] = {"rows": len(hold), "family": t.family}
    if t.family == "physics":
        name = t.id.split(".", 1)[1]
        s = physics.split_test(name, r[np.isfinite(r)], rng, min(null_runs, physics.RUNS))
        good = s["p"] <= alpha and not s["wrong_side"]
        if name == "low_dim_chaos":
            good = good and s["saturation"]["saturated"] and s["lambda1"] > 0
        out.update(passed=bool(good), p=s["p"], statistic=s,
                   research_value=par.get("value_train"))
    elif t.family == "scaling":
        s = tp._scaling_split(r, rng, null_runs)  # noqa: SLF001
        h0 = par.get("H_train")
        same = bool(h0 is not None and np.isfinite(s["H"])
                    and np.sign(s["H"] - 0.5) == np.sign(h0 - 0.5))
        out.update(passed=bool(s["p"] <= alpha and same), p=s["p"], statistic=s,
                   research_H=h0, same_side_as_research=same)
    elif t.family == "events":
        a = np.abs(np.nan_to_num(r, nan=0.0))
        s = tp._omori_split(a, float(st["main_shock_threshold"]),  # noqa: SLF001
                            float(st["aftershock_threshold"]), rng, null_runs)
        good = s["p"] <= alpha and np.isfinite(s["decay_p"]) and s["decay_p"] > 0
        out.update(passed=bool(good), p=s["p"], statistic=s,
                   thresholds_from_research=[st["main_shock_threshold"],
                                             st["aftershock_threshold"]])
    elif t.family == "tail":
        a = np.abs(np.nan_to_num(r, nan=0.0))
        u = float(st["threshold"])
        m = a > u
        if m.sum() < 30:
            return {"passed": None, "rows": len(hold),
                    "reason": f"{int(m.sum())} holdout exceedances of the research threshold; "
                              "30 needed"}
        d = np.zeros(a.size)
        d[m] = (tp._ll_pareto(a[m], u, float(par["tail_alpha"]))  # noqa: SLF001
                - tp._ll_gauss(a[m], u, float(par["gaussian_sigma"])))  # noqa: SLF001
        z, p = tp._vuong(d)  # noqa: SLF001
        out.update(passed=bool(p <= alpha), p=p,
                   statistic={"z_vs_gaussian": z, "exceedances": int(m.sum()),
                              "threshold_from_research": u,
                              "tail_alpha_from_research": par["tail_alpha"],
                              "gaussian_sigma_from_research": par["gaussian_sigma"]})
    elif t.family == "levels":
        s = tp._levels_split(np.concatenate((hold.high.astype(float),  # noqa: SLF001
                                             hold.low.astype(float))), float(st["step"]))
        out.update(passed=bool(s["p"] <= alpha), p=s["p"], statistic=s,
                   step_from_research=st["step"])
    elif t.family == "spread":
        y = _rel_spread_next(hold)
        pred = float(par["intercept"]) + float(par["b"]) * np.abs(r)
        base = float(np.nanmean(_rel_spread_next(research)))

        def score(yy: np.ndarray) -> float:
            m = np.isfinite(yy) & np.isfinite(pred)
            if m.sum() < 50:
                return -math.inf
            ss = float(((yy[m] - base) ** 2).sum())
            return 1.0 - float(((yy[m] - pred[m]) ** 2).sum()) / ss if ss > 0 else -math.inf

        obs = score(y)
        n = y.size
        lo = max(1, n // 10)
        null = [score(np.roll(y, int(k))) for k in rng.integers(lo, n - lo, size=null_runs)]
        p = null_p(obs, null) if np.isfinite(obs) else 1.0
        out.update(passed=bool(p <= alpha and obs > 0), p=p,
                   statistic={"holdout_r2_fixed_coefficients": obs,
                              "baseline": "research-rows mean spread",
                              "coefficients_from_research": [par["intercept"], par["b"]]})
    elif t.family == "flow":
        # lambda, the intercept and the flow unit come from the research rows.
        x, _, _ = tp.flow_columns(hold, scale=float(par["flow_scale"]))
        base = float(np.nanmean(tp._returns(research)))  # noqa: SLF001

        def fscore(xx: np.ndarray) -> float:
            pp = float(par["intercept"]) + float(par["lambda"]) * xx
            m = np.isfinite(r) & np.isfinite(pp)
            if m.sum() < 50:
                return -math.inf
            ss = float(((r[m] - base) ** 2).sum())
            return 1.0 - float(((r[m] - pp[m]) ** 2).sum()) / ss if ss > 0 else -math.inf

        obs = fscore(x)
        n = x.size
        lo = max(1, n // 10)
        null = [fscore(np.roll(x, int(k))) for k in rng.integers(lo, n - lo, size=null_runs)]
        p = null_p(obs, null) if np.isfinite(obs) else 1.0
        out.update(passed=bool(p <= alpha and obs > 0), p=p,
                   statistic={"holdout_r2_fixed_coefficients": obs,
                              "baseline": "research-rows mean return",
                              "coefficients_from_research": [par["intercept"], par["lambda"]],
                              "flow_scale_from_research": par["flow_scale"]})
    elif t.family == "breaks":
        s = tp.drift_split(r, rng, min(null_runs, tp.BREAK_RUNS),
                           penalty=float(par["penalty_train"]), phi=float(par["ar1_phi_train"]))
        out.update(passed=bool(s["p"] <= alpha), p=s["p"], statistic=s,
                   penalty_from_research=par["penalty_train"],
                   ar1_phi_from_research=par["ar1_phi_train"])
    else:
        return {"passed": None, "rows": len(hold),
                "reason": f"the {t.family} family has no holdout test"}
    return out


# ------------------------------------------------------------------ verifier
class TemplateVerifier:
    def __init__(self, store: KnowledgeStore, load: Loader) -> None:
        self.store = store
        self.load = load
        self.graph = KnowledgeGraph(store)
        self.holdouts = HoldoutRegistry(store)

    @staticmethod
    def _split(label: str) -> tuple[str, str]:
        if "@" not in label:
            raise TemplateVerificationError(f"dataset label {label!r} is not dataset_id@version")
        a, b = label.rsplit("@", 1)
        return a, b

    def _reproducibility(self, rec: dict[str, Any]) -> dict[str, Any]:
        """Seed and null runs recorded on the hypothesis the record tests."""
        for p in self.store.lineage(rec["record_id"])["parents"]:
            if p["relation"] != "tests":
                continue
            pr = self.store.get(p["id"])
            if pr and pr["kind"] == "hypothesis":
                repro = (pr["payload"].get("hypothesis") or {}).get("reproducibility") or {}
                if repro.get("seed") is not None and repro.get("null_runs") is not None:
                    return {"seed": int(repro["seed"]), "null_runs": int(repro["null_runs"])}
        raise TemplateVerificationError(
            "the hypothesis of this record does not carry its seed and null runs")

    def context(self, record_id: str, cfg: VerifyConfig) -> _Ctx:
        cfg.check()
        rec = self.store.get(record_id)
        if rec is None:
            raise TemplateVerificationError("unknown record")
        if not is_template_record(rec):
            raise TemplateVerificationError("only template model_test records are verified here")
        res = rec["payload"]["template"]
        try:
            t = tp.get(str(res.get("template", "")))
        except tp.TemplateError as exc:
            raise TemplateVerificationError(str(exc)) from exc
        if t.linear:
            raise TemplateVerificationError(
                "a linear template: a whole-equation claim is an equation record that M9 "
                "verifies; the nested test needs the cycle's state and is not verified here")
        if res.get("placebo"):
            raise TemplateVerificationError("a placebo result is not a claim")
        if res.get("status") != "statistically_interesting":
            raise TemplateVerificationError(
                f"only statistically interesting results are verified (this one: "
                f"{res.get('status')})")
        repro = self._reproducibility(rec)
        label = cfg.dataset or rec["dataset"]
        full = self.load(*self._split(label))
        if full.instrument.upper() != str(rec["instrument"]).upper() or \
                full.timeframe.upper() != str(rec["timeframe"]).upper():
            raise TemplateVerificationError(
                f"{label} is not {rec['instrument']} {rec['timeframe']}")
        k = int(np.searchsorted(full.t, int(rec["data_end"]), side="right"))
        rows = int(res.get("rows") or 0)
        if rows <= 0 or k < rows:
            raise TemplateVerificationError(
                f"{label} does not hold the {rows} rows the cycle read up to {rec['data_end']}")
        return _Ctx(record=rec, result=res, template=t, label=label, bars_full=full,
                    bars=full.slice(k - rows, k), seed=repro["seed"],
                    null_runs=repro["null_runs"], cfg=cfg)

    # ------------------------------------------------------------ stages
    def _integrity(self, c: _Ctx) -> dict[str, Any]:
        integ = controls.integrity(c.bars)
        same_rows = len(c.bars) == int(c.result["rows"]) and int(c.bars.t[-1]) == int(
            c.record["data_end"])
        version_check = None
        if c.label != c.record["dataset"]:
            own = self.load(*self._split(c.record["dataset"]))
            k = int(np.searchsorted(own.t, int(c.record["data_end"]), side="right"))
            mine = own.slice(k - len(c.bars), k) if k >= len(c.bars) else None
            theirs = c.bars
            # A later version may carry a column the candidate's version did not.
            added = [n for n in ("spread", "buy_volume")
                     if mine is not None and getattr(mine, n) is None
                     and getattr(theirs, n) is not None]
            if added:
                theirs = replace(theirs, **dict.fromkeys(added))
            same = mine is not None and mine.content_hash() == theirs.content_hash()
            version_check = {"candidate_version": c.record["dataset"], "verified_on": c.label,
                             "rows_identical": bool(same),
                             "columns_added_by_later_version": added}
        verified = self.store.verify(c.record["record_id"])
        passed = bool(integ["passed"] and same_rows and verified
                      and (version_check is None or version_check["rows_identical"]))
        return {
            "passed": passed,
            "integrity": integ,
            "rows_match_record": bool(same_rows),
            "version_substitution": version_check,
            "lineage": {
                "dataset": c.label, "source": c.bars.source, "series": c.bars.series,
                "content_hash_full_version": c.bars_full.content_hash(),
                "content_hash_research_rows": c.bars.content_hash(),
                "rows": len(c.bars), "first_bar": int(c.bars.t[0]),
                "last_bar": int(c.bars.t[-1]),
                "candidate_record": c.record["record_id"],
                "candidate_record_hash": c.record["record_hash"],
                "candidate_hash_verified": bool(verified),
            },
        }

    def _reproduction(self, c: _Ctx) -> dict[str, Any]:
        again = tp.run(c.template.id, {}, c.bars, alpha=c.cfg.alpha, null_runs=c.null_runs,
                       seed=c.seed)
        same_status = again.get("status") == c.result.get("status")
        a = _clean(again.get("parameters") or {})
        b = _clean(c.result.get("parameters") or {})
        return {"passed": bool(same_status and a == b), "status": again.get("status"),
                "same_status": bool(same_status), "same_parameters": a == b,
                "parameters": a, "primary_p": again.get("primary_p"),
                "reasons": again.get("reasons", []),
                "seed": c.seed, "null_runs": c.null_runs, "alpha": c.cfg.alpha,
                "templates_version": {"record": c.result.get("version"), "now": tp.VERSION}}

    def _placebo(self, c: _Ctx) -> dict[str, Any]:
        pl = tp.run(c.template.id, {}, c.bars, alpha=c.cfg.alpha, null_runs=c.null_runs,
                    seed=c.seed, placebo=True)
        return {"passed": pl.get("status") != "statistically_interesting",
                "status": pl.get("status"), "primary_p": pl.get("primary_p"),
                "placebo": c.template.placebo}

    def _holdout(self, c: _Ctx, actor: str) -> dict[str, Any]:
        regs = [x for x in self.holdouts.list(instrument=c.bars.instrument)
                if x["timeframe"] == c.bars.timeframe.upper() and x["status"] == "active"]
        if c.cfg.holdout_id:
            h = next((x for x in regs if x["record_id"] == c.cfg.holdout_id), None)
            if h is None:
                return {"passed": None, "status": "not_available",
                        "reason": f"holdout {c.cfg.holdout_id} is not an active holdout of "
                                  f"{c.bars.instrument} {c.bars.timeframe}"}
        else:
            own = [x for x in regs if x["dataset"] == c.label]
            h = own[0] if own else None
        if h is None:
            return {"passed": None, "status": "not_available",
                    "reason": "no registered, untouched holdout for this dataset version"}
        if h["dataset"] != c.label:
            return {"passed": None, "status": "not_available",
                    "reason": f"holdout {h['record_id']} is on {h['dataset']}, not {c.label}"}
        start = int(h["payload"]["holdout_start"])
        if start <= int(c.bars.t[-1]):
            return {"passed": None, "status": "not_available", "holdout": h["record_id"],
                    "reason": "the holdout starts inside the rows the cycle read"}
        others = [x for x in regs if x["record_id"] != h["record_id"]]
        earlier = [x for x in others if int(x["payload"]["holdout_start"]) < start]
        if earlier:
            x = min(earlier, key=lambda r: r["payload"]["holdout_start"])
            return {"passed": None, "status": "not_run_earlier_holdout_active",
                    "holdout": h["record_id"],
                    "reason": f"holdout {x['record_id']} on {x['dataset']} starts earlier and "
                              "is still active; evaluating this one would read its rows. "
                              "Verify against it, or retire it with a recorded reason first"}
        later = sorted(s for s in (int(x["payload"]["holdout_start"]) for x in others)
                       if s > start)

        def evaluate(bars: Bars, i0: int) -> dict[str, Any]:
            i1 = len(bars)
            if later:
                i1 = min(i1, int(np.searchsorted(bars.t, later[0])))
            hold = bars.slice(i0, i1)
            if len(hold) < MIN_HOLDOUT_ROWS:
                return {"passed": None, "rows": len(hold),
                        "reason": f"{len(hold)} holdout rows; {MIN_HOLDOUT_ROWS} needed"}
            out = holdout_test(c.template, c.result, hold, c.bars, alpha=c.cfg.alpha,
                               null_runs=c.null_runs, seed=c.seed)
            return _clean({**out, "first_bar": int(hold.t[0]), "last_bar": int(hold.t[-1]),
                           **({"stops_before_later_holdouts": len(later)} if later else {})})

        query = {"template": c.template.id, "record": c.record["record_id"],
                 "research_parameters": _clean(c.result.get("parameters")),
                 "seed": c.seed, "null_runs": c.null_runs, "alpha": c.cfg.alpha,
                 "verifier": VERSION}
        try:
            out = self.holdouts.evaluate(h["record_id"], config=query, bars=c.bars_full,
                                         fn=evaluate, parent=c.record["record_id"], actor=actor)
        except HoldoutError as exc:
            # As in M9: a refused evaluation fails the stage, except an exhausted budget.
            return {"passed": False if exc.code != "holdout_budget" else None,
                    "status": exc.code, "reason": str(exc), "holdout": h["record_id"]}
        res = out["result"]
        return {"passed": res.get("passed"),
                "status": "evaluated" if not out["repeated"] else "repeat_served_from_record",
                "holdout": h["record_id"], "result": res}

    # ----------------------------------------------------------- driving
    def stage_records(self, run_id: str) -> dict[str, dict[str, Any]]:
        out = {}
        for r in self.graph.claims(f"verification-run:{run_id}"):
            if r["kind"] == "verification_stage":
                out[r["payload"]["stage"]] = r
        return out

    def owns(self, run_id: str) -> bool:
        """Whether ``run_id`` is a template verification (its stages or report)."""
        rep = self.report(run_id)
        if rep is not None:
            return rep["payload"].get("method") == METHOD
        return any(r["payload"].get("verifier") == VERSION
                   for r in self.stage_records(run_id).values())

    def _write_stage(self, c: _Ctx, run_id: str, name: str, result: dict[str, Any],
                     seconds: float, actor: str) -> dict[str, Any]:
        res = _clean(result)
        return self.graph.add(
            kind="verification_stage",
            epistemic="observation",
            title=f"{name} for template:{c.template.id}"[:300],
            payload={"run_id": run_id, "stage": name, "record_id": c.record["record_id"],
                     "passed": res.get("passed"), "result": res, "result_hash": digest(res),
                     "seconds": round(seconds, 3), "actor": actor[:120],
                     "config": c.cfg.as_dict(), "verifier": VERSION},
            claim_key={"subject": f"verification-run:{run_id}", "scope": name,
                       "conclusion": "inconclusive", "sign": None},
            source=SOURCE if name != "holdout" else "infinity.holdout",
            dataset=c.label, instrument=c.bars.instrument, timeframe=c.bars.timeframe,
            series=c.bars.series, data_end=int(c.bars.t[-1]), code_version=VERSION,
            config={"run": run_id, "stage": name}, evidence_grade="not_graded",
            confidence={"passed": res.get("passed")},
            limitations=["one stage of a verification run; the verdict is in the report"],
            parents=[(c.record["record_id"], "tests")],
        )

    def step(self, run_id: str, record_id: str, cfg: VerifyConfig, *,
             budget_seconds: float = 60.0, actor: str = "system",
             stop: Callable[[], bool] | None = None) -> dict[str, Any]:
        """Run the next missing stages until ``budget_seconds`` is spent (at
        least one per call). Writes the report when every stage is done."""
        existing = self.report(run_id)
        if existing is not None:
            return {"done": True, "run_id": run_id, "stages_done": list(STAGES),
                    "report": existing}
        c = self.context(record_id, cfg)
        started = time.monotonic()
        done = {k: v["payload"]["result"] for k, v in self.stage_records(run_id).items()}
        ran = 0
        for name in STAGES:
            if name in done:
                continue
            if stop is not None and stop():
                break
            if ran and time.monotonic() - started > budget_seconds:
                break
            ran += 1
            t0 = time.monotonic()
            if name == "integrity":
                res = self._integrity(c)
            elif name == "reproduction":
                res = self._reproduction(c)
            elif name == "placebo":
                res = self._placebo(c)
            elif not all(done[s]["passed"] for s in ("integrity", "reproduction", "placebo")):
                res = {"passed": None, "status": "not_run",
                       "reason": "an earlier stage failed; the holdout was not read"}
            else:
                res = self._holdout(c, actor)
            self._write_stage(c, run_id, name, res, time.monotonic() - t0, actor)
            done[name] = _clean(res)
        if all(s in done for s in STAGES):
            return {"done": True, "run_id": run_id, "stages_done": list(STAGES),
                    "report": self._finish(c, run_id, done, actor)}
        return {"done": False, "run_id": run_id,
                "stages_done": [s for s in STAGES if s in done],
                "next_stage": next(s for s in STAGES if s not in done)}

    def run(self, record_id: str, cfg: VerifyConfig | None = None, *, actor: str = "system",
            run_id: str | None = None) -> dict[str, Any]:
        cfg = cfg or VerifyConfig()
        rid = run_id or new_run_id()
        while True:
            out = self.step(rid, record_id, cfg, budget_seconds=1e9, actor=actor)
            if out["done"]:
                return out["report"]

    # ------------------------------------------------------------ verdict
    @staticmethod
    def verdict(done: dict[str, dict[str, Any]]) -> tuple[str, list[str]]:
        if not done["integrity"]["passed"]:
            return "rejected", ["data integrity failed: the rows, their version or the "
                                "record hash differ from what the cycle read"]
        if not done["reproduction"]["passed"]:
            return "inconclusive", ["the cycle result was not reproduced (status "
                                    f"{done['reproduction']['status']})"]
        if not done["placebo"]["passed"]:
            return "rejected", ["the placebo passed: the test finds structure that was removed"]
        hold = done["holdout"]
        res = hold.get("result") or {}
        if hold.get("passed") is True:
            return "out_of_sample_supported", [
                f"reproduced, placebo rejected, and confirmed on {res.get('rows')} untouched "
                f"holdout rows (p={res.get('p')})"]
        if hold.get("passed") is False:
            if res:
                return "rejected", [f"not confirmed on {res.get('rows')} untouched holdout "
                                    f"rows (p={res.get('p')})"]
            return "rejected", [f"holdout refused: {hold.get('reason')}"]
        return "inconclusive", ["no holdout evaluated: "
                                + str(hold.get("reason") or res.get("reason"))]

    def _finish(self, c: _Ctx, run_id: str, done: dict[str, dict[str, Any]],
                actor: str) -> dict[str, Any]:
        verdict, reasons = self.verdict(done)
        stages = self.stage_records(run_id)
        stored = {k: stages[k]["payload"]["result"] for k in STAGES if k in stages}
        hold = dict(stored.get("holdout") or {})
        # As in M9: a holdout query served from its record is the same result as the
        # original evaluation, so a reproduction compares equal.
        if hold.get("status") == "repeat_served_from_record":
            hold["status"] = "evaluated"
        result_hash = digest({"stages": {**stored, "holdout": hold}, "verdict": verdict})
        subject = c.record["payload"].get("subject") or f"template:{c.template.id}"
        scope = f"{c.bars.instrument} {c.bars.timeframe}"
        report = self.store.add(
            kind="verification_report",
            source=SOURCE,
            dataset=c.label, instrument=c.bars.instrument, timeframe=c.bars.timeframe,
            series=c.bars.series, data_end=int(c.bars.t[-1]), code_version=VERSION,
            config={"run": run_id},
            evidence_grade=GRADE[verdict],
            confidence={"verdict": verdict, "result_hash": result_hash},
            limitations=[
                "a template test describes these data against its own null; the mapping to "
                "a physical or economic mechanism is an analogy, not a claim",
                "no stress suite and no cost model: never robust_under_stress or "
                "economically_relevant",
                "the holdout test fixes thresholds, sides and coefficients from the research "
                "result and runs once per configuration",
            ],
            title=f"verification of {subject}: {verdict}"[:300],
            payload={
                "epistemic": "rejected_claim" if verdict == "rejected" else "observation",
                "run_id": run_id, "record_id": c.record["record_id"], "subject": subject,
                "method": METHOD, "verifier": VERSION, "verdict": verdict,
                "reasons": reasons,
                "classifications": {"rejected": ["rejected"], "inconclusive": ["inconclusive"],
                                    "out_of_sample_supported": []}[verdict],
                "never_assigned": ["robust_under_stress", "economically_relevant"],
                "stages": {k: {"passed": done[k].get("passed")} for k in STAGES},
                "evidence": {
                    "configuration": c.cfg.as_dict(),
                    "template": c.template.describe(),
                    "research_result": _clean({k: c.result.get(k) for k in (
                        "status", "primary_p", "parameters", "rows")}),
                    "cycle": {"seed": c.seed, "null_runs": c.null_runs},
                    "dataset_lineage": done["integrity"]["lineage"],
                    "holdout": done["holdout"],
                    "stage_records": {k: v["record_id"] for k, v in stages.items()},
                },
                "result_hash": result_hash,
                "actor": actor[:120],
                "trading": "research only; never promoted, never traded",
            },
            parents=[(c.record["record_id"], "validates")]
            + [(v["record_id"], "derived_from") for v in stages.values()],
        )
        conclusion = {"out_of_sample_supported": "supported", "rejected": "rejected"}.get(
            verdict, "inconclusive")
        self.graph.add(
            kind="validation_evidence",
            epistemic="observation" if conclusion != "rejected" else "rejected_claim",
            title=f"template verification of {subject} on {scope}: {verdict}"[:300],
            payload={"verification_report": report["record_id"], "verdict": verdict,
                     "of": c.record["record_id"], "run_id": run_id, "method": METHOD},
            claim_key=claim(subject, scope, conclusion, None),
            source=SOURCE, dataset=c.label, instrument=c.bars.instrument,
            timeframe=c.bars.timeframe, series=c.bars.series, data_end=int(c.bars.t[-1]),
            code_version=VERSION, config={"run": run_id, "evidence": "verdict"},
            evidence_grade=GRADE[verdict], confidence={"verdict": verdict},
            limitations=["one verification run; see the report for every stage"],
            parents=[(c.record["record_id"], "validates"), (report["record_id"], "derived_from")],
        )
        MetaResearch(self.store).record_verification(
            method="template_test", run_id=run_id, record_id=c.record["record_id"],
            verdict=verdict, dataset=c.label, instrument=c.bars.instrument,
            timeframe=c.bars.timeframe, data_end=int(c.bars.t[-1]))
        return self.store.get(report["record_id"]) or report

    # ------------------------------------------------------------ reading
    def report(self, run_id: str) -> dict[str, Any] | None:
        like = f'%"run_id":"{run_id}"%'
        q = select(RecordRow).where(RecordRow.kind == "verification_report",
                                    RecordRow.payload.like(like))
        with Session(self.store.engine) as s:
            rows = [_record(r) for r in s.scalars(q.limit(5)).all()]
        rows = [r for r in rows if r["payload"].get("run_id") == run_id]
        return rows[0] if rows else None

    def progress(self, run_id: str) -> dict[str, Any]:
        st = self.stage_records(run_id)
        rep = self.report(run_id)
        return {
            "run_id": run_id,
            "method": METHOD,
            "stages": [{"stage": s, "done": s in st,
                        "passed": st[s]["payload"]["passed"] if s in st else None,
                        "record_id": st[s]["record_id"] if s in st else None}
                       for s in STAGES],
            "done": rep is not None,
            "report_id": rep["record_id"] if rep else None,
            "verdict": rep["payload"]["verdict"] if rep else None,
        }

    def reproduce(self, report_id: str, *, actor: str = "system") -> dict[str, Any]:
        """Run the same verification again and compare result hashes. The
        holdout stage is served from its access record (same configuration),
        so a reproduction never reads the holdout a second time."""
        rep = self.store.get(report_id)
        if rep is None or rep["kind"] != "verification_report" or \
                rep["payload"].get("method") != METHOD:
            raise TemplateVerificationError("unknown template verification report")
        p = rep["payload"]
        cfg = VerifyConfig(**p["evidence"]["configuration"])
        again = self.run(p["record_id"], cfg, actor=actor)
        a, b = p["result_hash"], again["payload"]["result_hash"]
        if a == b:
            verdict = "reproduced"
        elif p["evidence"]["dataset_lineage"]["content_hash_full_version"] != again["payload"][
                "evidence"]["dataset_lineage"]["content_hash_full_version"]:
            verdict = "data_changed"
        else:
            verdict = "not_reproduced"
        changed = [s for s in STAGES if p["stages"].get(s) != again["payload"]["stages"].get(s)]
        rec = self.store.add(
            kind="verification_reproduction",
            source=SOURCE, dataset=rep["dataset"], instrument=rep["instrument"],
            timeframe=rep["timeframe"], series=rep["series"], data_end=rep["data_end"],
            code_version=VERSION, config={"of": report_id, "again": again["record_id"]},
            evidence_grade="not_graded", confidence={"verdict": verdict},
            limitations=["compares rounded stage results (6 decimals)"],
            title=f"reproduction of {report_id}: {verdict}",
            payload={"epistemic": "observation", "of": report_id, "again": again["record_id"],
                     "verdict": verdict, "original_hash": a, "new_hash": b,
                     "stages_with_changed_pass_state": changed, "actor": actor[:120]},
            parents=[(report_id, "replicates"), (again["record_id"], "derived_from")],
        )
        return {"verdict": verdict, "record_id": rec["record_id"], "original": report_id,
                "again": again["record_id"], "original_hash": a, "new_hash": b}
