"""Verification of one Infinity finding (M9): from candidate to evidence.

A finding (an ``information_relation`` or ``equation`` record from a
discovery cycle) is re-tested in fixed stages. Each stage writes one
immutable ``verification_stage`` record, so a run interrupted by a worker
restart resumes at the next missing stage:

1. ``integrity``  -- bar structure (duplicates, order, OHLC, gaps) and the
   dataset lineage: id, version, source and content hash;
2. ``leakage``    -- every input recomputed on truncated data, label
   identity scan, purge width and fold boundaries;
3. ``sign``       -- direction versus magnitude on the home dataset, its
   replication datasets and the next coarser timeframe;
4. ``sensitivity``-- the pre-declared grid in :mod:`sensitivity`;
5. ``purged_cv``  -- purged K-fold and walk-forward with fold-specific
   preprocessing, selection and fitting;
6. ``reliability``-- block-bootstrap intervals, power and MDE, sample
   adequacy, replication uncertainty, BH over the verification family;
7. ``adversarial``-- placebo, shuffled target and time shift on its data;
8. ``holdout``    -- only through :class:`holdout.HoldoutRegistry`, and only
   when an untouched, registered holdout exists for the dataset.

Every stage except ``holdout`` reads only bars before any active holdout.

The **verdict** is never stronger than the weakest required stage:

* ``rejected``: integrity or leakage fails, the base test fails, or a
  registered holdout rejects it;
* ``rejected_directional``: the target is directional and only magnitude
  dependence was found (a magnitude finding never yields a direction);
* ``robust_under_stress``: sensitivity ``stable``, purged CV and
  walk-forward passed, reliability adequate, adversarial checks passed;
* ``fragile``: sensitivity ``fragile`` or ``parameter_dependent``;
* ``supported_not_robust``: the rest of the supported cases;
* ``inconclusive``: not enough evidence either way.

The verdict is written as a *new* ``validation_evidence`` record through the
knowledge graph; nothing is overwritten, and a disagreement with earlier
claims creates a contradiction record that keeps both. Records say
"information about", never "causes". ``economically_relevant`` is never
assigned: there is no cost model here, and trading eligibility belongs to
Phase 13 alone.
"""

from __future__ import annotations

import math
import subprocess
import time
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from research.amqi_x.knowledge import KnowledgeStore, RecordRow, _record, digest
from research.discovery.bars import TIMEFRAMES, Bars, resample
from research.infinity import controls, reliability, sensitivity, temporal
from research.infinity import features as fx
from research.infinity.finding import (
    Finding,
    FindingError,
    chronological,
    fit_edges_by,
    from_record,
    retest,
)
from research.infinity.graph import KnowledgeGraph, claim
from research.infinity.holdout import HoldoutError, HoldoutRegistry
from research.infinity.information import discretize, mutual_information
from research.infinity.mathlab import r2
from research.infinity.meta import MetaResearch
from research.infinity.sign import (
    consistency,
    feature_series,
    replication_verdict,
    shifted,
    verify_sign,
)

CODE_VERSION = "infinity-verify-1"
SOURCE = "infinity.verify"
STAGES = (
    "integrity",
    "leakage",
    "sign",
    "sensitivity",
    "purged_cv",
    "reliability",
    "adversarial",
    "holdout",
)
VERDICTS = (
    "robust_under_stress",
    "supported_not_robust",
    "fragile",
    "rejected",
    "rejected_directional",
    "inconclusive",
)
_GRADE = {
    "robust_under_stress": "robust_under_adversarial_testing",
    "supported_not_robust": "out_of_sample_validated",
    "fragile": "inconclusive",
    "rejected": "rejected",
    "rejected_directional": "rejected",
    "inconclusive": "inconclusive",
}


class VerificationError(ValueError):
    pass


@dataclass(frozen=True)
class VerifyConfig:
    alpha: float = 0.05
    permutations: int = 99
    cv_folds: int = 5
    cv_permutations: int = 49
    max_rows: int | None = 20000
    window: int = 20
    seed: int = 0
    holdout_id: str | None = None
    # Verify on another version of the same instrument and timeframe (for
    # example one extended with newer bars for a holdout). The integrity
    # stage checks that it agrees with the candidate's own version.
    dataset: str | None = None

    def check(self) -> None:
        if not 0 < self.alpha <= 0.1:
            raise VerificationError("alpha must be in (0, 0.1]")
        if not 49 <= self.permutations <= 999:
            raise VerificationError("permutations must be 49..999")
        if not 3 <= self.cv_folds <= 10:
            raise VerificationError("cv_folds must be 3..10")
        if not 30 <= self.cv_permutations <= 499:
            raise VerificationError("cv_permutations must be 30..499 (tail refinement needs 30)")
        if self.max_rows is not None and not 1000 <= self.max_rows <= 200_000:
            raise VerificationError("max_rows must be 1000..200000")
        if self.dataset is not None and (len(self.dataset) > 200 or "@" not in self.dataset):
            raise VerificationError("dataset must be dataset_id@version")

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def code_commit() -> str | None:
    """The git commit of this code, when the checkout has one."""
    root = Path(__file__).resolve().parents[2]
    try:
        out = subprocess.run(  # noqa: S603 - fixed argv, no shell
            ["git", "rev-parse", "HEAD"],  # noqa: S607
            cwd=root,
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    sha = out.stdout.strip()
    return sha if out.returncode == 0 and len(sha) == 40 else None


def _rounded(v: Any) -> Any:
    if isinstance(v, float):
        return None if not math.isfinite(v) else round(v, 6)
    if isinstance(v, dict):
        return {k: _rounded(x) for k, x in v.items()}
    if isinstance(v, list | tuple):
        return [_rounded(x) for x in v]
    if isinstance(v, np.generic):
        return _rounded(v.item())
    return v


def _clean(v: Any) -> Any:
    """JSON-safe copy: numpy scalars to Python, non-finite floats to None."""
    if isinstance(v, dict):
        return {str(k): _clean(x) for k, x in v.items()}
    if isinstance(v, list | tuple):
        return [_clean(x) for x in v]
    if isinstance(v, np.ndarray):
        return _clean(v.tolist())
    if isinstance(v, np.generic):
        v = v.item()
    if isinstance(v, float) and not math.isfinite(v):
        return None
    return v


@dataclass
class _Ctx:
    record: dict[str, Any]
    finding: Finding
    label: str
    bars_full: Bars
    bars: Bars  # research region: before any active holdout, last max_rows
    st: dict[str, Any]
    others: list[tuple[str, Bars]]
    holdout: dict[str, Any] | None
    cfg: VerifyConfig
    # state() plus the finding's derived features (M10); ``build_full`` sees
    # the partner instrument's full version, for the holdout stage only.
    build: fx.Builder
    build_full: fx.Builder
    partner: dict[str, Any] | None = None


Loader = Callable[[str, str], Bars]


class Verifier:
    def __init__(self, store: KnowledgeStore, load: Loader, *, experiments: Any = None) -> None:
        self.store = store
        self.load = load
        self.graph = KnowledgeGraph(store)
        self.holdouts = HoldoutRegistry(store)
        self.experiments = experiments
        if self.experiments is None:
            neg = getattr(store, "negative", None)
            self.experiments = neg if hasattr(neg, "record_experiment") else None

    # ----------------------------------------------------------- context
    def _split(self, label: str) -> tuple[str, str]:
        if "@" not in label:
            raise VerificationError(f"dataset label {label!r} is not dataset_id@version")
        a, b = label.rsplit("@", 1)
        return a, b

    def _research_bars(self, bars: Bars, cfg: VerifyConfig) -> tuple[Bars, dict[str, Any] | None]:
        holdout = None
        cut = self.holdouts.active_cut(bars.instrument, bars.timeframe)
        if cfg.holdout_id:
            holdout = self.holdouts.get(cfg.holdout_id)
            # M20 guard: research stops before the chosen holdout and before every other
            # active one, so naming a later holdout never opens an earlier one.
            start = int(holdout["payload"]["holdout_start"])
            cut = start if cut is None else min(cut, start)
        if cut is not None:
            bars = bars.slice(0, int(np.searchsorted(bars.t, cut)))
        if cfg.max_rows and len(bars) > cfg.max_rows:
            bars = bars.slice(len(bars) - cfg.max_rows, len(bars))
        return bars, holdout

    def _builders(self, f: Finding, bars: Bars, cfg: VerifyConfig
                  ) -> tuple[fx.Builder, fx.Builder, dict[str, Any] | None]:
        """Builders for a finding's derived features. A cross-asset partner is
        cut before its own active holdout for the research stages; its full
        version is used only by the holdout stage."""
        specs = [f.feature_spec] if f.feature_spec else []
        partner = None
        research_others: dict[str, Bars] = {}
        full_others: dict[str, Bars] = {}
        try:
            for spec in specs:
                spec = fx.check_spec(spec)
                if spec["family"] != "cross_asset":
                    continue
                a, b = self._split(spec["dataset"])
                full = self.load(a, b)
                cut = self.holdouts.active_cut(full.instrument, full.timeframe)
                research = full if cut is None else full.slice(
                    0, int(np.searchsorted(full.t, cut)))
                full_others[spec["dataset"]] = full
                research_others[spec["dataset"]] = research
                partner = {
                    "dataset": spec["dataset"],
                    "instrument": full.instrument,
                    "timeframe": full.timeframe,
                    "source": full.source,
                    "content_hash_full_version": full.content_hash(),
                    "content_hash_research_region": research.content_hash(),
                    "rows_research_region": len(research),
                    "holdout_cut": cut,
                }
            build = fx.Builder(specs, research_others, condition=f.condition, target=f.target,
                               seed=cfg.seed)
            build_full = build.with_others(full_others)
            build(bars, window=cfg.window)
        except (fx.FeatureError, KeyError) as exc:
            raise VerificationError(f"derived feature cannot be rebuilt: {exc}") from exc
        return build, build_full, partner

    def context(self, record_id: str, cfg: VerifyConfig) -> _Ctx:
        rec = self.store.get(record_id)
        if rec is None:
            raise VerificationError("unknown record")
        try:
            f = from_record(rec)
        except FindingError as exc:
            raise VerificationError(str(exc)) from exc
        label = cfg.dataset or rec["dataset"]
        ds, ver = self._split(label)
        full = self.load(ds, ver)
        if cfg.dataset and (full.instrument.upper() != rec["instrument"].upper()
                            or full.timeframe.upper() != rec["timeframe"].upper()):
            raise VerificationError(
                f"{label} is {full.instrument} {full.timeframe}; the finding is on "
                f"{rec['instrument']} {rec['timeframe']}"
            )
        bars, holdout = self._research_bars(full, cfg)
        if len(bars) < 1000:
            raise VerificationError(f"only {len(bars)} research bars before the holdout")
        others = []
        for r in rec["payload"].get("replications", []) or []:
            other = r.get("dataset")
            if not other or other in (rec["dataset"], cfg.dataset):
                continue
            try:
                a, b = self._split(other)
                ob, _ = self._research_bars(self.load(a, b), cfg)
            except Exception:  # noqa: BLE001 - a missing replication set is reported, not fatal
                continue
            others.append((other, ob))
        build, build_full, partner = self._builders(f, bars, cfg)
        return _Ctx(
            record=rec,
            finding=f,
            label=label,
            bars_full=full,
            bars=bars,
            st=build(bars, window=cfg.window),
            others=others,
            holdout=holdout,
            cfg=cfg,
            build=build,
            build_full=build_full,
            partner=partner,
        )

    # ------------------------------------------------------------ stages
    def _integrity(self, c: _Ctx) -> dict[str, Any]:
        integ = controls.integrity(c.bars)
        version_check = None
        if c.label != c.record["dataset"]:
            # The candidate's own version must be a prefix of the version used.
            a, b = self._split(c.record["dataset"])
            own = self.load(a, b)
            k = int(np.searchsorted(c.bars_full.t, own.t[-1], side="right"))
            prefix = c.bars_full.slice(0, k)
            # A later version may carry a column the candidate's own version did not
            # (an observed spread, M20 taker-buy volume). The candidate was never
            # tested on it, so the prefix is compared on the columns it did carry.
            added = [name for name in ("spread", "buy_volume")
                     if getattr(own, name) is None and getattr(prefix, name) is not None]
            if added:
                prefix = replace(prefix, **dict.fromkeys(added))
            same = k == len(own) and prefix.content_hash() == own.content_hash()
            version_check = {"candidate_version": c.record["dataset"], "verified_on": c.label,
                             "candidate_version_is_prefix": bool(same),
                             "columns_added_by_later_version": added}
        passed = integ["passed"] and (version_check is None
                                      or version_check["candidate_version_is_prefix"])
        return {
            "passed": passed,
            "version_substitution": version_check,
            "integrity": integ,
            "lineage": {
                "dataset": c.label,
                "source": c.bars.source,
                "series": c.bars.series,
                "content_hash_full_version": c.bars_full.content_hash(),
                "content_hash_research_region": c.bars.content_hash(),
                "rows_research_region": len(c.bars),
                "first_bar": int(c.bars.t[0]),
                "last_bar": int(c.bars.t[-1]),
                "candidate_record": c.record["record_id"],
                "candidate_record_hash": c.record["record_hash"],
                "candidate_hash_verified": self.store.verify(c.record["record_id"]),
                "cross_asset_partner": c.partner,
                "derived_feature": c.finding.feature_spec,
                "condition": c.finding.condition,
            },
        }

    def _leakage(self, c: _Ctx) -> dict[str, Any]:
        f, cfg = c.finding, c.cfg
        aud = temporal.audit(c.bars, c.st, build=c.build)
        clock = None
        if c.partner is not None:
            # A partner whose timestamps are offset leaks the next bar.
            other = c.build.others[c.partner["dataset"]]
            clock = fx.clock_check(c.bars, other)
        w = temporal.purge_width(f, c.st)
        emb = w["width"]
        try:
            temporal.folds(int(c.st["rows"]), cfg.cv_folds, emb, horizon=w["horizon"],
                           lookback=w["lookback"])
            folds_ok, fold_error = True, None
        except temporal.LeakageError as exc:
            folds_ok, fold_error = False, str(exc)
        return {
            "passed": bool(aud["passed"] and folds_ok and not (clock or {}).get("flagged")),
            "audit": aud,
            "clock": clock,
            "purge": w,
            "folds_checked": folds_ok,
            "fold_error": fold_error,
            "feature_availability": {
                v: {"lookback_bars": int(c.st["lookback"].get(v, 0)), "available_at": "close of t"}
                for v in temporal.inputs_of(f)
            },
            "target_horizon_bars": w["horizon"],
        }

    def _sign(self, c: _Ctx) -> dict[str, Any]:
        f, cfg = c.finding, c.cfg
        fit, test = chronological(c.st["rows"])
        home = verify_sign(f, c.st, c.bars, fit=fit, test=test, alpha=cfg.alpha,
                           permutations=cfg.permutations, seed=cfg.seed)
        scopes = [{"scope": f"{c.bars.instrument} {c.bars.timeframe}", **_slim_sign(home)}]
        reps = []
        for label, ob in c.others:
            ost = c.build(ob, window=cfg.window)
            ofit, otest = chronological(ost["rows"])
            o = verify_sign(f, ost, ob, fit=ofit, test=otest, alpha=cfg.alpha,
                            permutations=cfg.permutations, seed=cfg.seed)
            scopes.append({"scope": f"{ob.instrument} {ob.timeframe}", "dataset": label,
                           **_slim_sign(o)})
            reps.append({"dataset": label, "verdict": replication_verdict(home, o)})
        step = TIMEFRAMES.get(c.bars.timeframe.upper(), 0)
        coarser = [tf for tf, s in sorted(TIMEFRAMES.items(), key=lambda kv: kv[1])
                   if step and s > step and s % step == 0 and len(c.bars) * step / s >= 1500]
        if coarser and f.directional_target:
            hb = resample(c.bars, coarser[0])
            hst = c.build(hb, window=cfg.window)
            hfit, htest = chronological(hst["rows"])
            h = verify_sign(f, hst, hb, fit=hfit, test=htest, alpha=cfg.alpha,
                            permutations=cfg.permutations, seed=cfg.seed)
            scopes.append({"scope": f"{hb.instrument} {hb.timeframe}", **_slim_sign(h)})
        cons = consistency(scopes)
        if not home.get("applicable"):
            passed = None
        else:
            passed = bool(
                home["direction"] in ("positive", "negative")
                and cons["status"] != "contradictory"
                and not any(r["verdict"] in ("rejected_directional", "direction_reversed")
                            for r in reps)
            )
        return {
            "passed": passed,
            "home": home,
            "scopes": scopes,
            "consistency": cons,
            "replications": reps,
            "magnitude_only": bool(home.get("magnitude_only")),
        }

    def _sensitivity(self, c: _Ctx) -> dict[str, Any]:
        cfg = c.cfg
        out = sensitivity.analyse(c.finding, c.bars, window=cfg.window, alpha=cfg.alpha,
                                  permutations=cfg.permutations, seed=cfg.seed, build=c.build,
                                  extra=_regime_method_variant(c.finding, c.build))
        return {"passed": out["classification"] == "stable", **out}

    def _cv(self, c: _Ctx) -> dict[str, Any]:
        cfg = c.cfg
        out = temporal.purged_cv(c.finding, c.st, k=cfg.cv_folds, alpha=cfg.alpha,
                                 permutations=cfg.cv_permutations, seed=cfg.seed)
        return {**out}

    def _effect(self, f: Finding, st: dict[str, Any]) -> tuple[Callable[..., float],
                                                              tuple[np.ndarray, ...], str] | None:
        """The finding's own effect measure on the test region, with every
        fitted quantity (bin edges, coefficients, baseline) from the fitting
        rows: MI in nats for a relation, R² for an equation."""
        fit, test = chronological(st["rows"])
        if f.kind == "relation":
            x = st["info_features"].get(f.source)
            y = st["targets"][f.target].values
            if x is None:
                return None
            if f.measure == "te":
                x = shifted(x, f.lag)
            try:
                dx = discretize(x, fit_edges_by(np.where(fit, x, np.nan), f.bins))
                dy = discretize(y, fit_edges_by(np.where(fit, y, np.nan), f.bins))
            except ValueError:
                return None
            return mutual_information, (dx[test], dy[test]), "mutual information (nats)"
        pred = feature_series(f, st, fit)
        if pred is None:
            return None
        y = st["targets"][f.target].values
        base = float(np.nanmean(y[fit]))
        return (lambda p_, y_: r2(y_, p_, base)), (pred[test], y[test]), "test R²"

    def _reliability(self, c: _Ctx, done: dict[str, dict[str, Any]]) -> dict[str, Any]:
        f, cfg, st = c.finding, c.cfg, c.st
        fit, test = chronological(st["rows"])
        base = retest(f, st, fit=fit, test=test, permutations=cfg.permutations,
                      alpha=cfg.alpha, seed=cfg.seed)
        if f.kind == "relation":
            excess, null_sd = base.get("excess_nats"), base.get("null_sd_nats")
            null_level = base.get("null_mean_nats")
        else:
            excess = (base.get("test_r2") or float("nan")) - (base.get("null_mean_r2") or 0.0)
            null_sd = base.get("null_sd_r2")
            null_level = base.get("null_mean_r2")
        eff = self._effect(f, st)
        if eff is None:
            return {"passed": False, "reason": "effect measure not computable"}
        stat, arrays, measure = eff
        ci = reliability.block_bootstrap_ci(stat, arrays, seed=cfg.seed)
        pw = reliability.power_mde(float(excess if excess is not None else float("nan")),
                                   float(null_sd if null_sd is not None else float("nan")),
                                   alpha=cfg.alpha)
        n_eff = reliability.effective_n(st["targets"][f.target].values[test])
        mde = pw.get("mde")
        n_test = int(test.stop - test.start)
        # The null spread of MI and of R² falls roughly as 1/n, so the rows
        # needed for the observed effect to reach the MDE scale linearly.
        required = (
            int(math.ceil(n_test * mde / excess))
            if mde and excess and np.isfinite(excess) and excess > 0
            else None
        )
        adequacy = reliability.sample_adequacy(n_test, n_eff, required)
        cv = done.get("purged_cv", {})
        fold_scores = [fl["score"] for fl in cv.get("cv", {}).get("folds", [])
                       if fl.get("score") is not None]
        stability = reliability.effect_stability(fold_scores, cv.get("cv", {}).get("mean_score")
                                                 or 0.0)
        reps = []
        for label, ob in c.others:
            oeff = self._effect(f, c.build(ob, window=cfg.window))
            if oeff is None:
                continue
            oci = reliability.block_bootstrap_ci(oeff[0], oeff[1], seed=cfg.seed)
            reps.append({
                "dataset": label, "estimate": oci["estimate"], "ci": [oci["lo"], oci["hi"]],
                **reliability.replication_uncertainty(ci["estimate"], ci.get("se"),
                                                      oci["estimate"], oci.get("se")),
            })
        fam = [base.get("p")]
        fam += [done.get("purged_cv", {}).get("cv", {}).get("fisher_p")]
        home_sign = done.get("sign", {}).get("home", {})
        fam += [home_sign.get("p_abs_rho"), home_sign.get("p_hit_rate")]
        fam += [v.get("p") for v in done.get("sensitivity", {}).get("variants", [])]
        fam = [float(p) for p in fam if p is not None]
        lo, hi = ci.get("lo"), ci.get("hi")
        nl = float(null_level) if null_level is not None and np.isfinite(null_level) else 0.0
        excludes = lo is not None and hi is not None and lo > nl
        powered = (pw.get("power_at_observed") or 0) >= 0.8
        return {
            "passed": bool(excludes and powered and adequacy["adequate"]),
            "effect": {"measure": measure, "null_level": nl, **ci},
            "effect_ci_above_null": bool(excludes),
            "power": pw,
            "sample": adequacy,
            "fold_stability": stability,
            "replication_uncertainty": reps,
            "fdr": reliability.fdr_summary(fam, cfg.alpha),
        }

    def _adversarial(self, c: _Ctx) -> dict[str, Any]:
        cfg = c.cfg
        f = c.finding
        out = controls.candidate_checks(f, c.st, alpha=cfg.alpha,
                                        permutations=cfg.permutations, seed=cfg.seed)
        res: dict[str, Any] = {"passed": out["passed"], "checks": out["checks"]}
        n = int(c.st["rows"])
        fit, test = chronological(n)
        own = fx.own_variable(f.feature_spec)
        if own is not None:
            # Common-shock control: B must add information beyond A's own
            # variable and be more informative than it.
            bo = fx.beyond_own(
                c.st["info_features"][f.source], c.st["info_features"][own],
                c.st["targets"][f.target].values, measure=f.measure or "mi", lag=f.lag,
                bins=f.bins, fit=fit, test=test, permutations=cfg.permutations,
                alpha=cfg.alpha, seed=cfg.seed,
            )
            res["beyond_own"] = bo
            res["passed"] = bool(res["passed"] and bo["passed"])
        if f.condition is not None:
            feat = f.condition["feature"]
            levels = c.st["derived"][feat]["levels"]
            raw = fx.Builder([f.feature_spec] if f.feature_spec else [],
                             c.build.others, seed=cfg.seed)(c.bars, window=cfg.window)
            raw = fx.extend(raw, c.bars, [f.condition["spec"]], window=cfg.window,
                            seed=cfg.seed)
            het = fx.heterogeneity(
                raw["info_features"][f.source], raw["targets"][f.target].values,
                raw["info_features"][feat], levels.index(f.condition["level"]), bins=f.bins,
                fit=fit, test=test, permutations=cfg.permutations, seed=cfg.seed,
                scale=raw["info_features"]["rv20"], scale_x=f.source in fx.SCALE_FREE,
            )
            hp = het.get("p")
            het["passed"] = bool(hp is not None and np.isfinite(hp) and hp <= cfg.alpha
                                 and (het.get("difference_nats") or 0) > 0)
            res["regime_specific"] = het
            res["passed"] = bool(res["passed"] and het["passed"])
        return res

    def _holdout(self, c: _Ctx, actor: str) -> dict[str, Any]:
        f, cfg = c.finding, c.cfg
        h = c.holdout
        if h is None:
            hs = [x for x in self.holdouts.list(instrument=c.bars.instrument)
                  if x["dataset"] == c.label and x["status"] == "active"]
            h = hs[0] if hs else None
        if h is None:
            return {"passed": None, "status": "not_available",
                    "reason": "no registered, untouched holdout for this dataset version"}
        if h["dataset"] != c.label:
            return {"passed": None, "status": "not_available",
                    "reason": f"holdout {h['record_id']} is on {h['dataset']}, not {c.label}"}
        w = temporal.purge_width(f, c.st)
        chosen_start = int(h["payload"]["holdout_start"])
        # M20 guard. Other active holdouts on this instrument and timeframe, on any
        # dataset version. One that starts earlier covers rows this evaluation would read
        # (its fit rows, the lags of its first test rows, or the test rows themselves,
        # since a holdout runs to the end of its version): the evaluation is refused and
        # the earlier holdout keeps its budget. One that starts later bounds the test rows.
        others = [
            x for x in self.holdouts.list(instrument=c.bars.instrument)
            if x["timeframe"] == c.bars.timeframe.upper() and x["status"] == "active"
            and x["record_id"] != h["record_id"]
        ]
        earlier = [x for x in others if int(x["payload"]["holdout_start"]) < chosen_start]
        if earlier:
            x = min(earlier, key=lambda r: r["payload"]["holdout_start"])
            return {"passed": None, "status": "not_run_earlier_holdout_active",
                    "holdout": h["record_id"],
                    "reason": f"holdout {x['record_id']} on {x['dataset']} starts earlier and "
                              "is still active; evaluating this one would read its rows. "
                              "Verify against it, or retire it with a recorded reason first"}
        # A holdout with the same start (another dataset of the same instrument) is
        # neither earlier nor later: it bounds nothing.
        later = sorted(s for s in (int(x["payload"]["holdout_start"]) for x in others)
                       if s > chosen_start)

        def evaluate(bars: Bars, start: int) -> dict[str, Any]:
            st = c.build_full(bars, window=cfg.window)
            n = int(st["rows"])
            fit = np.zeros(n, dtype=bool)
            lo = max(0, start - (cfg.max_rows or start))
            test_hi = n
            for s in later:
                idx = int(np.searchsorted(bars.t, s))
                test_hi = min(test_hi, max(start, idx - w["width"]))
            fit[lo : max(lo, start - w["width"])] = True
            res = retest(f, st, fit=fit, test=slice(start, test_hi),
                         permutations=cfg.permutations, alpha=cfg.alpha, seed=cfg.seed)
            return _clean({k: v for k, v in res.items() if k != "reasons"} | {
                "reasons": res.get("reasons", []),
                "fit_rows": int(fit.sum()),
                "holdout_rows": test_hi - start,
                **({"stops_before_later_holdouts": len(later)} if later else {}),
            })

        query = {
            "finding": f.subject,
            "record": c.record["record_id"],
            "structure": f.spec,
            "relation": [f.source, f.target, f.measure, f.lag, f.bins] if f.kind == "relation"
            else None,
            "config": {k: v for k, v in cfg.as_dict().items() if k != "holdout_id"},
        }
        if f.feature_spec or f.condition:
            # Only for M10 findings, so an M9 query hashes exactly as before.
            query["derived"] = {"feature": f.feature_spec, "condition": f.condition}
        partner_h = None
        if c.partner is not None:
            ph = [x for x in self.holdouts.list(instrument=c.partner["instrument"])
                  if x["dataset"] == c.partner["dataset"] and x["timeframe"]
                  == c.partner["timeframe"] and x["status"] == "active"]
            partner_h = ph[0] if ph else None
            if partner_h is None and c.partner["holdout_cut"] is not None:
                # The partner's holdout rows would be read without a logged
                # access on its own registration.
                return {"passed": None, "status": "not_run_partner_holdout_unmatched",
                        "holdout": h["record_id"],
                        "reason": "the cross-asset partner has an active holdout on another "
                                  "dataset version; its rows cannot be read here"}
        try:
            if partner_h is not None:
                out = self.holdouts.evaluate_joint(
                    h["record_id"], partner_h["record_id"], config=query, bars=c.bars_full,
                    partner_bars=c.build_full.others[c.partner["dataset"]], fn=evaluate,
                    parent=c.record["record_id"], actor=actor)
            else:
                out = self.holdouts.evaluate(h["record_id"], config=query, bars=c.bars_full,
                                             fn=evaluate, parent=c.record["record_id"],
                                             actor=actor)
        except HoldoutError as exc:
            return {"passed": False if exc.code != "holdout_budget" else None,
                    "status": exc.code, "reason": str(exc), "holdout": h["record_id"]}
        res = out["result"]
        return {
            "passed": res.get("status") == "supported",
            "status": "evaluated" if not out["repeated"] else "repeat_served_from_record",
            "holdout": h["record_id"],
            "partner_holdout": partner_h["record_id"] if partner_h else None,
            "result": res,
        }

    # ------------------------------------------------------------ driving
    def stage_records(self, run_id: str) -> dict[str, dict[str, Any]]:
        out = {}
        for r in self.graph.claims(f"verification-run:{run_id}"):
            if r["kind"] == "verification_stage":
                out[r["payload"]["stage"]] = r
        return out

    def _write_stage(self, c: _Ctx, run_id: str, name: str, result: dict[str, Any],
                     seconds: float, actor: str) -> dict[str, Any]:
        passed = result.get("passed")
        res = _clean(result)
        return self.graph.add(
            kind="verification_stage",
            epistemic="observation",
            title=f"{name} for {c.finding.subject}"[:300],
            payload={
                "run_id": run_id,
                "stage": name,
                "record_id": c.record["record_id"],
                "passed": passed,
                "result": res,
                "result_hash": digest(_rounded(res)),
                "seconds": round(seconds, 3),
                "actor": actor[:120],
                "config": c.cfg.as_dict(),
            },
            claim_key={"subject": f"verification-run:{run_id}", "scope": name,
                       "conclusion": "inconclusive", "sign": None},
            source=SOURCE if name != "holdout" else "infinity.holdout",
            dataset=c.label,
            instrument=c.bars.instrument,
            timeframe=c.bars.timeframe,
            series=c.bars.series,
            data_end=int(c.bars.t[-1]),
            code_version=CODE_VERSION,
            config={"run": run_id, "stage": name},
            evidence_grade="not_graded",
            confidence={"passed": passed},
            limitations=["one stage of a verification run; the verdict is in the report"],
            parents=[(c.record["record_id"], "tests")],
        )

    def step(
        self,
        run_id: str,
        record_id: str,
        cfg: VerifyConfig,
        *,
        budget_seconds: float = 60.0,
        actor: str = "system",
        stop: Callable[[], bool] | None = None,
    ) -> dict[str, Any]:
        """Run the next missing stages until ``budget_seconds`` is spent (at
        least one stage per call). Returns progress; writes the report when
        every stage is done."""
        cfg.check()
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
            # At least one stage per call, so a resumed run always progresses.
            if ran and time.monotonic() - started > budget_seconds:
                break
            ran += 1
            t0 = time.monotonic()
            if name == "integrity":
                res = self._integrity(c)
            elif name == "leakage":
                res = self._leakage(c)
            elif name == "sign":
                res = self._sign(c)
            elif name == "sensitivity":
                res = self._sensitivity(c)
            elif name == "purged_cv":
                res = self._cv(c)
            elif name == "reliability":
                res = self._reliability(c, done)
            elif name == "adversarial":
                res = self._adversarial(c)
            else:
                res = self._holdout(c, actor)
            self._write_stage(c, run_id, name, res, time.monotonic() - t0, actor)
            done[name] = _clean(res)
        if all(s in done for s in STAGES):
            rep = self._finish(c, run_id, done, actor)
            return {"done": True, "run_id": run_id, "stages_done": list(STAGES), "report": rep}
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
    def verdict(f: Finding, done: dict[str, dict[str, Any]]) -> tuple[str, list[str]]:
        reasons: list[str] = []
        if not done["integrity"]["passed"]:
            # Gaps are reported but never fail the stage, so they are not a reason.
            why = [x for x in done["integrity"]["integrity"]["flags"] if x != "gaps"]
            vc = done["integrity"].get("version_substitution")
            if vc and not vc["candidate_version_is_prefix"]:
                why.append(f"{vc['candidate_version']} is not a prefix of {vc['verified_on']}")
            return "rejected", ["data integrity failed: " + ", ".join(why)]
        if not done["leakage"]["passed"]:
            return "rejected", ["leakage audit failed"]
        sens = done["sensitivity"]
        if sens["classification"] == "failed":
            return "rejected", ["the base test does not pass on the research region"]
        # A repeated holdout query is served from its record: same result.
        hold = _hashable(done)["holdout"]
        if hold.get("status") == "evaluated" and hold.get("passed") is False:
            return "rejected", ["rejected on the untouched holdout"]
        sign = done["sign"]
        if f.directional_target and sign["passed"] is not True:
            if sign.get("magnitude_only"):
                return "rejected_directional", [
                    "only magnitude dependence: no direction can be claimed",
                    *sign["home"].get("reasons", []),
                ]
            return "inconclusive", ["direction not established", *sign["home"].get("reasons", [])]
        flags = sign.get("home", {}).get("flags") or []
        adv = done["adversarial"]
        gates = {
            # A reversal that may be bid-ask bounce is never a robust direction.
            "no_bounce_flag": not (f.directional_target and flags),
            # M10: a cross-asset source must beat the home instrument's own
            # variable; a regime-conditional relation must be regime-specific.
            "cross_asset_beyond_own": "beyond_own" not in adv
            or bool(adv["beyond_own"].get("passed")),
            "regime_specific": "regime_specific" not in adv
            or bool(adv["regime_specific"].get("passed")),
            "sensitivity_stable": sens["classification"] == "stable",
            "purged_cv": bool(done["purged_cv"]["passed"]),
            "reliability": bool(done["reliability"]["passed"]),
            "adversarial": bool(done["adversarial"]["passed"]),
        }
        failed = [k for k, v in gates.items() if not v]
        if not failed:
            return "robust_under_stress", ["every required stage passed"]
        reasons = [f"{k} not passed" for k in failed] + list(flags if f.directional_target else [])
        if sens["classification"] in ("fragile", "parameter_dependent"):
            return "fragile", [f"sensitivity: {sens['classification']}", *reasons]
        if sens["classification"] == "inconclusive":
            return "inconclusive", ["too few sensitivity variants computable", *reasons]
        return "supported_not_robust", reasons

    def _finish(self, c: _Ctx, run_id: str, done: dict[str, dict[str, Any]],
                actor: str) -> dict[str, Any]:
        f, cfg = c.finding, c.cfg
        verdict, reasons = self.verdict(f, done)
        stages = self.stage_records(run_id)
        commit = code_commit()
        n = int(c.st["rows"])
        fit, test = chronological(n)
        t = c.st["t"]
        hyp = None
        for p in self.store.lineage(c.record["record_id"])["parents"]:
            pr = self.store.get(p["id"])
            if pr and pr["kind"] == "hypothesis":
                hyp = pr["payload"].get("hypothesis")
        evidence = {
            "finding": f.as_dict() | {"spec": f.spec},
            "hypothesis": hyp,
            "dataset_lineage": done["integrity"]["lineage"],
            "version_substitution": done["integrity"].get("version_substitution"),
            "feature_definitions": {
                **{v.name: v.definition for v in c.st["variables"]
                   if v.name in temporal.inputs_of(f)},
                **({f.source: (c.st.get("derived", {}).get(f.source, {}).get("definition")
                               or "state feature known at the close of bar t")}
                   if f.kind == "relation" else {}),
                f.target: c.st["targets"][f.target].definition,
            },
            "feature_availability": done["leakage"]["feature_availability"],
            "configuration": cfg.as_dict(),
            "configuration_hash": digest(cfg.as_dict()),
            "code": {"verification": CODE_VERSION, "commit": commit},
            "intervals": {
                "fit": [int(t[0]), int(t[fit.sum() - 1])],
                "test": [int(t[test.start]), int(t[-1])],
                "cv": "purged K-fold and walk-forward; see the purged_cv stage",
                "holdout": done["holdout"].get("holdout"),
            },
            "statistics": {
                "reliability": done["reliability"],
                "purged_cv_passed": done["purged_cv"]["passed"],
            },
            "sensitivity": {k: done["sensitivity"][k] for k in
                            ("classification", "supported_share", "computed_share",
                             "failing_dimensions")},
            "adversarial": done["adversarial"],
            "sign": {k: done["sign"][k] for k in ("passed", "consistency", "replications",
                                                  "magnitude_only")},
            "replication": c.record["payload"].get("replications", []),
            "holdout": done["holdout"],
            "stage_records": {k: v["record_id"] for k, v in stages.items()},
        }
        limitations = [
            "observational dependence, not causation: the finding carries information about "
            "the target; it does not cause it",
            "no transaction-cost model: nothing here is economically relevant or tradable",
            "verification uses the research region only; bars inside an active holdout are "
            "read solely by the holdout stage through the registry",
            "synthetic series are calibration material and are graded experimental at most",
        ]
        if done["holdout"].get("passed") is None:
            limitations.append("no untouched holdout was evaluated")
        # Hash the stored stage results, not the in-memory ones: a database
        # round trip (PostgreSQL JSON) must not change what a reproduction sees.
        stored = {k: stages[k]["payload"]["result"] for k in STAGES if k in stages}
        result_hash = digest(_rounded(_hashable(stored if len(stored) == len(STAGES) else done)
                                      | {"verdict": verdict}))
        classifications = {
            "robust_under_stress": ["robust_under_stress"],
            "rejected": ["rejected"],
            "rejected_directional": ["rejected"],
            "inconclusive": ["inconclusive"],
            "fragile": ["inconclusive"],
            "supported_not_robust": [],
        }[verdict]
        report = self.store.add(
            kind="verification_report",
            source=SOURCE,
            dataset=c.label,
            instrument=c.bars.instrument,
            timeframe=c.bars.timeframe,
            series=c.bars.series,
            data_end=int(c.bars.t[-1]),
            code_version=CODE_VERSION,
            config={"run": run_id},
            evidence_grade=_GRADE[verdict],
            confidence={"verdict": verdict, "result_hash": result_hash},
            limitations=limitations,
            title=f"verification of {f.subject}: {verdict}"[:300],
            payload=_clean({
                "epistemic": "observation" if verdict not in ("rejected", "rejected_directional")
                else "rejected_claim",
                "run_id": run_id,
                "record_id": c.record["record_id"],
                "subject": f.subject,
                "verdict": verdict,
                "reasons": reasons,
                "classifications": classifications,
                "never_assigned": ["economically_relevant"],
                "stages": {k: {"passed": done[k].get("passed")} for k in STAGES},
                "evidence": evidence,
                "result_hash": result_hash,
                "actor": actor[:120],
                "trading": "research only; Phase 13 eligibility applies independently",
            }),
            parents=[(c.record["record_id"], "validates")]
            + [(v["record_id"], "derived_from") for v in stages.values()],
        )
        conclusion = {"robust_under_stress": "supported", "supported_not_robust": "supported",
                      "rejected": "rejected", "rejected_directional": "rejected"}.get(
            verdict, "inconclusive")
        sign = None
        if f.directional_target and done["sign"]["home"].get("direction") in ("positive",
                                                                               "negative"):
            sign = 1 if done["sign"]["home"]["direction"] == "positive" else -1
        scope = f"{c.bars.instrument} {c.bars.timeframe}"
        ev = self.graph.add(
            kind="validation_evidence",
            epistemic="observation" if conclusion != "rejected" else "rejected_claim",
            title=f"M9 verification of {f.subject} on {scope}: {verdict}"[:300],
            payload={"verification_report": report["record_id"], "verdict": verdict,
                     "of": c.record["record_id"], "run_id": run_id},
            claim_key=claim(f.subject, scope, conclusion, sign),
            source=SOURCE,
            dataset=c.label,
            instrument=c.bars.instrument,
            timeframe=c.bars.timeframe,
            series=c.bars.series,
            data_end=int(c.bars.t[-1]),
            code_version=CODE_VERSION,
            config={"run": run_id, "evidence": "verdict"},
            evidence_grade=_GRADE[verdict],
            confidence={"verdict": verdict},
            limitations=["one verification run; see the report for every stage"],
            parents=[(c.record["record_id"], "validates"), (report["record_id"], "derived_from")],
        )
        # Direction per scope: disagreement becomes a contradiction record, both kept.
        dir_contra: list[str] = []
        for sc in done["sign"].get("scopes", []):
            d = sc.get("direction")
            if d not in ("positive", "negative"):
                continue
            r = self.graph.add(
                kind="validation_evidence",
                epistemic="observation",
                title=f"direction of {f.subject} on {sc['scope']}: {d}"[:300],
                payload={"verification_report": report["record_id"], "direction": d,
                         "run_id": run_id},
                claim_key=claim(f"direction:{f.subject}", sc["scope"], "supported",
                                1 if d == "positive" else -1),
                source=SOURCE,
                dataset=sc.get("dataset") or c.label,
                instrument=sc["scope"].split(" ")[0],
                timeframe=sc["scope"].split(" ")[-1],
                series=c.bars.series,
                data_end=int(c.bars.t[-1]),
                code_version=CODE_VERSION,
                config={"run": run_id, "direction_scope": sc["scope"]},
                evidence_grade="not_graded",
                confidence={"direction": d},
                limitations=["direction on one dataset and timeframe"],
                parents=[(report["record_id"], "derived_from")],
            )
            dir_contra += r["contradictions"]
        MetaResearch(self.store).record_verification(
            method=_method_id(f),
            run_id=run_id,
            record_id=c.record["record_id"],
            verdict=verdict,
            dataset=c.label,
            instrument=c.bars.instrument,
            timeframe=c.bars.timeframe,
            data_end=int(c.bars.t[-1]),
        )
        if self.experiments is not None:
            try:
                self.experiments.record_experiment(
                    kind="infinity_verification",
                    subject=c.record["record_id"],
                    dataset=c.label[:160],
                    dataset_hash=c.bars_full.content_hash(),
                    series=c.bars.series,
                    split={"fit": evidence["intervals"]["fit"],
                           "test": evidence["intervals"]["test"]},
                    params=cfg.as_dict(),
                    seed=cfg.seed,
                    metrics={"verdict": verdict, "result_hash": result_hash},
                    verdict=verdict,
                    reasons=reasons,
                    agent=actor[:64],
                )
            except Exception:  # noqa: BLE001 - the registry mirror is best effort
                pass
        out = self.store.get(report["record_id"]) or report
        return {**out, "contradictions": ev["contradictions"] + dir_contra}

    # ------------------------------------------------------------ reading
    def report(self, run_id: str) -> dict[str, Any] | None:
        like = f'%"run_id":"{run_id}"%'
        q = select(RecordRow).where(
            RecordRow.kind == "verification_report", RecordRow.payload.like(like)
        )
        with Session(self.store.engine) as s:
            rows = [_record(r) for r in s.scalars(q.limit(5)).all()]
        rows = [r for r in rows if r["payload"].get("run_id") == run_id]
        return rows[0] if rows else None

    def reports(self, *, record_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        out = self.store.records(kind="verification_report", limit=min(limit, 500))
        if record_id:
            out = [r for r in out if r["payload"].get("record_id") == record_id]
        return out

    def progress(self, run_id: str) -> dict[str, Any]:
        st = self.stage_records(run_id)
        rep = self.report(run_id)
        return {
            "run_id": run_id,
            "stages": [
                {"stage": s, "done": s in st,
                 "passed": st[s]["payload"]["passed"] if s in st else None,
                 "record_id": st[s]["record_id"] if s in st else None}
                for s in STAGES
            ],
            "done": rep is not None,
            "report_id": rep["record_id"] if rep else None,
            "verdict": rep["payload"]["verdict"] if rep else None,
        }

    def reproduce(self, report_id: str, *, actor: str = "system") -> dict[str, Any]:
        """Run the same verification again and compare result hashes."""
        rep = self.store.get(report_id)
        if rep is None or rep["kind"] != "verification_report":
            raise VerificationError("unknown verification report")
        p = rep["payload"]
        cfg = VerifyConfig(**p["evidence"]["configuration"])
        again = self.run(p["record_id"], cfg, actor=actor)
        a, b = p["result_hash"], again["payload"]["result_hash"]
        if a == b:
            verdict = "reproduced"
        elif p["evidence"]["code"].get("commit") != again["payload"]["evidence"]["code"].get(
            "commit"
        ):
            verdict = "code_changed"
        elif p["evidence"]["dataset_lineage"]["content_hash_full_version"] != again["payload"][
            "evidence"
        ]["dataset_lineage"]["content_hash_full_version"]:
            verdict = "data_changed"
        else:
            verdict = "not_reproduced"
        changed = [st for st in STAGES if p["stages"].get(st) != again["payload"]["stages"].get(st)]
        rec = self.store.add(
            kind="verification_reproduction",
            source=SOURCE,
            dataset=rep["dataset"],
            instrument=rep["instrument"],
            timeframe=rep["timeframe"],
            series=rep["series"],
            data_end=rep["data_end"],
            code_version=CODE_VERSION,
            config={"of": report_id, "again": again["record_id"]},
            evidence_grade="not_graded",
            confidence={"verdict": verdict},
            limitations=["compares rounded stage results (6 decimals)"],
            title=f"reproduction of {report_id}: {verdict}",
            payload={"epistemic": "observation", "of": report_id, "again": again["record_id"],
                     "verdict": verdict, "original_hash": a, "new_hash": b,
                     "stages_with_changed_pass_state": changed, "actor": actor[:120]},
            parents=[(report_id, "replicates"), (again["record_id"], "derived_from")],
        )
        return {"verdict": verdict, "record_id": rec["record_id"], "original": report_id,
                "again": again["record_id"], "original_hash": a, "new_hash": b}


def _regime_method_variant(f: Finding, build: fx.Builder) -> list[sensitivity.Variant]:
    """Sensitivity to how the regime is detected: the rule-based volatility
    regime and the HMM state stand in for each other (low/calm, normal,
    high/turbulent)."""
    if f.condition is None or f.kind != "relation":
        return []
    feat = f.condition["feature"]
    pair = {"regime.vol": ("hmm", {"low": "calm", "normal": "normal", "high": "turbulent"}),
            "regime.hmm": ("vol", {"calm": "low", "normal": "normal", "turbulent": "high"})}
    if feat not in pair:
        return []
    name, mapping = pair[feat]
    level = mapping.get(f.condition["level"])
    if level is None:
        return []
    alt = fx.Builder([f.feature_spec] if f.feature_spec else [], build.others,
                     condition={"feature": f"regime.{name}", "level": level,
                                "spec": fx.regime_spec(name)},
                     target=f.target, seed=build.seed)

    def make(b: Bars, ff: Finding, st: dict[str, Any], s: int) -> Any:
        return alt(b, window=int(st["window"])), {}

    return [sensitivity.Variant(f"regime_method_{name}", "regime_method", make)]


def _hashable(done: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Stage results as compared by a reproduction. A holdout query served
    from its stored record is the same result as the original evaluation."""
    out = {k: done[k] for k in STAGES}
    h = dict(out["holdout"])
    if h.get("status") == "repeat_served_from_record":
        h["status"] = "evaluated"
    out["holdout"] = h
    return out


def new_run_id() -> str:
    return "vr_" + uuid.uuid4().hex[:20]


def _method_id(f: Finding) -> str:
    if f.kind == "relation":
        return "information_scan"
    return "genetic_programming" if (f.spec or {}).get("kind") == "gp" else "sparse_regression"


def _slim_sign(s: dict[str, Any]) -> dict[str, Any]:
    return {k: s.get(k) for k in ("direction", "rho", "rho_ci", "p_abs_rho", "hit_rate",
                                  "magnitude_only", "applicable")}
