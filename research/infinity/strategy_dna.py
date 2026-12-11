"""Strategy invention from verified findings, with Strategy DNA (M15).

A finding becomes candidate strategies only after it has passed M9, and
every candidate then climbs the ladders that already exist; nothing here
is a new backtester, validator or trading path.

1. **Gate (M9 is never bypassed).** The finding must be an ``equation``
   record whose target is ``next_ret`` (a direction), and the latest M9
   verification report for it must say ``robust_under_stress``. Everything
   else is refused with its reason, and the refusal is recorded.
2. **Signal.** The stored structure with frozen coefficients
   (:mod:`research.infinity.signal`), centred on its training-split median.
3. **Pre-declared search.** At most 36 trials: entry threshold at the 0.6,
   0.7, 0.8 or 0.9 quantile of |signal| on the training split, three fixed
   exit menus and three side modes (both, long only, short only). The grid
   is fixed before any backtest; every trial is counted in the Infinity
   trial ledger and registered as a Phase 08 strategy version with its
   lineage; a rule already in Phase 08 negative knowledge for this market
   and data is skipped.
4. **Phase 08 ladder.** ``draft → backtested`` (train split), ``validated |
   rejected`` (validation and test splits, BH over every trial, the Phase 08
   criteria), then the Phase 08 adversarial suite on the best validated
   trials: ``adversarial_survived | adversarial_broken``. Failures are
   mirrored into negative knowledge. Nothing is set above
   ``adversarial_survived``: ``paper_candidate`` is a human decision
   (``ResearchStore.promote``), and live is refused by that store.
5. **Phase 13.** :func:`package` builds a strategy package for a survivor,
   validated by the Phase 13 contract module that the caller passes in.
   It is returned, not submitted: registering it, the eligibility
   evaluation (which reads the Phase 13 holdout once) and paper trading are
   separate human actions through the existing ``/trading`` endpoints and
   their controls.

The Strategy DNA record (knowledge-store kind ``strategy_dna``) holds the
finding, its M9 report, the signal, every trial with its ladder result and
reasons, the lineage, and the outcome.

**Independence.** The Phase 08 splits lie inside the research region the
finding was discovered and verified on, so they measure whether the
finding survives costs, exits and attacks; they are not new evidence that
the finding is real. The only independent test is the Phase 13 holdout,
which starts after the end of every bar M9 read (the package's provenance
names the full dataset version, holdout included).
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Any

import numpy as np

from research.amqi_x.knowledge import KnowledgeStore, digest
from research.discovery import adversarial, stats
from research.discovery.backtest import Costs, run_backtest
from research.discovery.bars import Bars
from research.discovery.discovery import chrono_split
from research.discovery.generation import objective
from research.discovery.strategy import StrategyError, complexity, fingerprint, validate
from research.infinity import signal as sg
from research.infinity.holdout import HoldoutRegistry

VERSION = "15.1"  # 15.1 (M24): measured costs and a context filter
SOURCE = "infinity_strategy"
KIND = "strategy_dna"
TRIAL_FAMILY = "infinity.strategy_dna"
REQUIRED_VERDICT = "robust_under_stress"
ENTRY_QUANTILES = (0.6, 0.7, 0.8, 0.9)
EXITS = (
    {"stop_atr": 1.0, "target_atr": 1.0, "max_bars": 1},
    {"stop_atr": 1.5, "target_atr": 2.0, "max_bars": 3},
    {"stop_atr": 2.0, "target_atr": 3.0, "max_bars": 6},
)
SIDES = ("both", "long", "short")
MAX_TRIALS = len(ENTRY_QUANTILES) * len(EXITS) * len(SIDES)
MIN_SIGNAL_ROWS = 300
MIN_OOS_TRADES = 20
ALPHA = 0.05
COST_SOURCES = ("assumed", "measured")
MIN_SPREAD_COVERAGE = 0.95
# M24: a template record that passed the M22 verifier can add one pre-declared
# condition to every trial. Only templates with a per-bar quantity have one.
CONTEXT_FILTERS = {
    "game_theory.kyle_lambda": "flow_imbalance on the trade's side of zero",
    "physics.entropy_deficit": "perm_entropy_240 below its training-split median",
    "physics.anomalous_diffusion": "dfa_alpha_512 on the record's side of 0.5",
}
CONTEXT_VERDICT = "out_of_sample_supported"
LADDER = (
    "draft",
    "backtested",
    "validated",
    "adversarial_survived",
    "(human) paper_candidate",
)
NEVER = (
    "live trading",
    "broker orders",
    "automatic promotion",
    "automatic Phase 13 registration or evaluation",
)

Loader = Callable[[str, str], Bars]


class InventionError(ValueError):
    def __init__(self, message: str, code: str = "invention_invalid") -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class InventConfig:
    cost_bps: float = 5.0  # per side, as a fraction of notional (an assumption, not measured)
    seed: int = 0
    adversarial_top: int = 2
    max_trials: int = MAX_TRIALS
    monte_carlo_runs: int = 500
    # "assumed": cost_bps of notional per side plus any spread column.
    # "measured" (M24): the data's measured spread column only; refused
    # without one. No commission is in the data, so none is charged.
    cost_source: str = "assumed"
    context: str | None = None  # M24: a verified template record (CONTEXT_FILTERS)

    def check(self) -> InventConfig:
        if not 0.0 <= self.cost_bps <= 100.0:
            raise InventionError("cost_bps must be in [0, 100]")
        if self.cost_source not in COST_SOURCES:
            raise InventionError(f"cost_source must be one of {list(COST_SOURCES)}")
        if self.context is not None and not (
                isinstance(self.context, str) and 3 <= len(self.context) <= 40):
            raise InventionError("context must be a record id")
        if not 1 <= self.adversarial_top <= 5:
            raise InventionError("adversarial_top must be 1..5")
        if not 1 <= self.max_trials <= MAX_TRIALS:
            raise InventionError(f"max_trials must be 1..{MAX_TRIALS}")
        if not 100 <= self.monte_carlo_runs <= 2000:
            raise InventionError("monte_carlo_runs must be 100..2000")
        if not 0 <= self.seed < 2**31:
            raise InventionError("seed must be a non-negative 31-bit integer")
        return self

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _r(x: Any) -> Any:
    if isinstance(x, float):
        return round(x, 6) if math.isfinite(x) else None
    if isinstance(x, dict):
        return {k: _r(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_r(v) for v in x]
    if isinstance(x, np.floating):
        return _r(float(x))
    if isinstance(x, np.integer):
        return int(x)
    return x


# ------------------------------------------------------------------- gate
def reports_for(store: KnowledgeStore, record_id: str) -> list[dict[str, Any]]:
    rows = [
        r
        for r in store.records(kind="verification_report", limit=500)
        if r["payload"].get("record_id") == record_id
    ]
    return sorted(rows, key=lambda r: (r["created_at"], r["record_id"]), reverse=True)


def gate(store: KnowledgeStore, record_id: str) -> dict[str, Any]:
    """Whether a finding may seed invention. Never raises for a refusal:
    returns ``eligible`` with every reason, so refusals can be recorded."""
    rec = store.get(record_id)
    if rec is None:
        raise InventionError("unknown record", code="record_not_found")
    reasons: list[str] = []
    kind = rec["kind"]
    p = rec["payload"]
    target = None
    if kind == "equation":
        target = (p.get("equation") or {}).get("target")
        if target not in sg.TARGETS:
            reasons.append(
                f"the equation predicts {target}, a magnitude or label without a direction; "
                "a direction strategy needs a next_ret equation"
            )
        if not p.get("structure_spec"):
            reasons.append("the equation record has no structure to rebuild")
    elif kind == "information_relation":
        reasons.append(
            "an information relation has no sign and no functional form, so it cannot "
            "set a direction or a threshold"
        )
    elif kind == "model_test":
        reasons.append("a model_test record is not verifiable by M9, and the M22 template "
                       "verifier never assigns robust_under_stress, so it cannot pass the gate")
    else:
        reasons.append(f"a {kind} record is not a finding")
    reps = reports_for(store, record_id)
    report = reps[0] if reps else None
    verdict = report["payload"]["verdict"] if report else None
    if report is None:
        reasons.append("no M9 verification report: verify the finding first")
    elif verdict != REQUIRED_VERDICT:
        reasons.append(
            f"the latest M9 verdict is {verdict}; invention needs {REQUIRED_VERDICT}"
        )
    holdout = ((report or {}).get("payload", {}).get("stages") or {}).get("holdout") or {}
    return {
        "record_id": record_id,
        "kind": kind,
        "target": target,
        "dataset": rec["dataset"],
        "instrument": rec["instrument"],
        "timeframe": rec["timeframe"],
        "series": rec["series"],
        "report_id": report["record_id"] if report else None,
        "verdict": verdict,
        "holdout_passed": holdout.get("passed"),
        "eligible": not reasons,
        "reasons": reasons,
        "required_verdict": REQUIRED_VERDICT,
    }


# --------------------------------------------------------------- helpers
def split_label(label: str) -> tuple[str, str]:
    if "@" not in label:
        raise InventionError(f"dataset label {label!r} must be dataset_id@version")
    a, b = label.split("@", 1)
    return a, b


def research_region(store: KnowledgeStore, load: Loader, label: str
                    ) -> tuple[Bars, Bars, int | None]:
    """The full dataset version and the part before its active Infinity
    holdout. Invention reads only the latter."""
    full = load(*split_label(label))
    cut = HoldoutRegistry(store).active_cut(full.instrument, full.timeframe)
    bars = full if cut is None else full.slice(0, int(np.searchsorted(full.t, cut)))
    return full, bars, cut


def signal_of(rec: dict[str, Any], report: dict[str, Any] | None, center: float = 0.0
              ) -> dict[str, Any]:
    cfg = ((report or {}).get("payload", {}).get("evidence") or {}).get("configuration") or {}
    return {
        "record": rec["record_id"],
        "structure_spec": rec["payload"]["structure_spec"],
        "window": int(cfg.get("window", 20)),
        "center": float(center),
        "target": "next_ret",
        "version": sg.VERSION,
    }


def make_spec(sig: dict[str, Any], threshold: float, exit_: dict[str, Any], side: str,
              name: str, context: dict[str, Any] | None = None) -> dict[str, Any]:
    long_when = [{"finding": sig, "op": ">", "value": float(threshold)}]
    short_when = [{"finding": sig, "op": "<", "value": -float(threshold)}]
    if context is not None:
        long_when.append(dict(context["long"]))
        short_when.append(dict(context["short"]))
    spec: dict[str, Any] = {"name": name, "exit": dict(exit_)}
    if side in ("both", "long"):
        spec["long_when"] = long_when
    if side in ("both", "short"):
        spec["short_when"] = short_when
    return validate(spec)


def cost_model(cfg: InventConfig, bars: Bars) -> tuple[Costs | None, dict[str, Any], list[str]]:
    """Backtest costs and their description, or the reasons they cannot be had."""
    if cfg.cost_source == "assumed":
        return (Costs(commission_rate=cfg.cost_bps / 1e4),
                {"source": "assumed", "commission_rate": cfg.cost_bps / 1e4,
                 "spread": "data column, if any"}, [])
    sp = None if bars.spread is None else np.asarray(bars.spread, dtype=float)
    cover = 0.0 if sp is None or not len(sp) else float(np.isfinite(sp).mean())
    if cover < MIN_SPREAD_COVERAGE:
        return None, {"source": "measured", "spread_coverage": cover}, [
            f"measured costs need a measured spread on at least {MIN_SPREAD_COVERAGE:.0%} of "
            f"the research rows; these have {cover:.0%} (only Dukascopy tick datasets carry "
            "one)"]
    rel = sp / np.asarray(bars.close, dtype=float)
    rel = rel[np.isfinite(rel)]
    return (Costs(commission_rate=0.0),
            {"source": "measured", "spread": "data column (measured: each bar's first quote)",
             "spread_coverage": cover, "relative_spread_median": float(np.median(rel)),
             "relative_spread_p90": float(np.quantile(rel, 0.9)),
             "commission": "none charged: these data hold no commission"}, [])


def context_filter(store: KnowledgeStore, record_id: str, g: dict[str, Any], bars: Bars,
                   train: slice) -> tuple[dict[str, Any] | None, list[str]]:
    """One pre-declared condition from a template record the M22 verifier
    supported on a forward holdout, for the same instrument and timeframe."""
    rec = store.get(record_id)
    if rec is None:
        return None, ["unknown context record"]
    res = (rec["payload"] or {}).get("template")
    if rec["kind"] != "model_test" or not isinstance(res, dict):
        return None, ["a context filter comes from a template model_test record"]
    tid = res.get("template")
    reasons = []
    if tid not in CONTEXT_FILTERS:
        reasons.append(f"no per-bar condition is defined for {tid}; context filters exist for "
                       f"{sorted(CONTEXT_FILTERS)}")
    if (rec["instrument"], rec["timeframe"]) != (g["instrument"], g["timeframe"]):
        reasons.append("the context record is about another instrument or timeframe")
    reps = [r for r in reports_for(store, record_id) if r["payload"].get("method") == "template"]
    verdict = reps[0]["payload"]["verdict"] if reps else None
    if verdict != CONTEXT_VERDICT:
        reasons.append(f"the context record's latest template verdict is {verdict}; a filter "
                       f"needs {CONTEXT_VERDICT}")
    if reasons:
        return None, reasons
    if tid == "game_theory.kyle_lambda":
        long_c = {"series": "flow_imbalance", "op": ">", "value": 0.0}
        short_c = {"series": "flow_imbalance", "op": "<", "value": 0.0}
    elif tid == "physics.entropy_deficit":
        from research.discovery.series import values

        pe = values("perm_entropy_240", bars)[train]
        pe = pe[np.isfinite(pe)]
        if pe.size < MIN_SIGNAL_ROWS:
            return None, ["too few permutation-entropy values on the training split"]
        long_c = short_c = {"series": "perm_entropy_240", "op": "<",
                            "value": float(np.median(pe))}
    else:  # physics.anomalous_diffusion
        h = (res.get("parameters") or {}).get("H_train")
        if not isinstance(h, (int, float)) or h == 0.5:
            return None, ["the record states no side of H = 0.5"]
        long_c = short_c = {"series": "dfa_alpha_512", "op": ">" if h > 0.5 else "<",
                            "value": 0.5}
    return {"record_id": record_id, "report_id": reps[0]["record_id"], "template": tid,
            "rule": CONTEXT_FILTERS[tid], "long": long_c, "short": short_c}, []


def _metrics(m: dict[str, Any]) -> dict[str, Any]:
    keys = ("trades", "sharpe", "total_return", "max_drawdown", "win_rate", "expectancy_r",
            "profit_factor")
    return _r({k: m.get(k) for k in keys if k in m})


def existing(store: KnowledgeStore, g: dict[str, Any], cfg: InventConfig
             ) -> dict[str, Any] | None:
    want = digest({"kind": KIND, "config": config_of(g, cfg), "code": VERSION})
    for r in store.records(kind=KIND, limit=500):
        if r["config_hash"] == want:
            return r
    return None


def config_of(g: dict[str, Any], cfg: InventConfig) -> dict[str, Any]:
    """One invention per (finding, M9 report, gate outcome, configuration):
    a new verification report or a changed refusal is a new record."""
    return {"record": g["record_id"], "report": g.get("report_id"), "eligible": g["eligible"],
            "reasons": g["reasons"], "config": cfg.as_dict(), "version": VERSION}


def _save(store: KnowledgeStore, g: dict[str, Any], cfg: InventConfig, bars: Bars | None,
          payload: dict[str, Any], outcome: str, reasons: list[str]) -> dict[str, Any]:
    limitations = [
        "the Phase 08 splits lie inside the research region the finding was discovered and "
        "verified on: they test tradability after costs, not whether the finding is real",
        (f"costs are an assumption ({cfg.cost_bps} bp of notional per side plus any spread in "
         "the data), not a measured execution cost") if cfg.cost_source == "assumed" else
        ("costs are the measured spread column of the data (one feed's quotes); no "
         "commission and no slippage beyond the quote are in the data"),
        "single-instrument state only; derived and cross-asset features are not supported",
        "no Phase 13 holdout has been read: eligibility and paper trading are human actions",
        "research only: no live trading, no broker orders",
    ]
    grade = {"survivor": "experimental", "no_survivor": "rejected",
             "refused": "not_graded"}[outcome]
    parents = [(g["record_id"], "generated_from")]
    if g.get("report_id"):
        parents.append((g["report_id"], "derived_from"))
    return store.add(
        kind=KIND,
        source=SOURCE,
        dataset=g["dataset"],
        instrument=g["instrument"],
        timeframe=g["timeframe"],
        series=bars.series if bars is not None else g["series"],
        data_end=int(bars.t[-1]) if bars is not None and len(bars) else 0,
        code_version=VERSION,
        config=config_of(g, cfg),
        evidence_grade=grade,
        confidence={"outcome": outcome, "m9_verdict": g.get("verdict")},
        limitations=limitations,
        title=f"Strategy DNA from {g['record_id']}: {outcome}"[:300],
        payload=_r(
            {
                "dna_version": VERSION,
                "outcome": outcome,
                "reasons": reasons,
                "gate": g,
                "config": cfg.as_dict(),
                "ladder": list(LADDER),
                "never": list(NEVER),
                **payload,
            }
        ),
        parents=parents,
    )


# ---------------------------------------------------------------- invent
def invent(
    store: KnowledgeStore,
    research: Any,  # Phase 08 ResearchStore
    load: Loader,
    record_id: str,
    cfg: InventConfig | None = None,
    *,
    actor: str = "system:infinity",
) -> dict[str, Any]:
    cfg = (cfg or InventConfig()).check()
    g = gate(store, record_id)
    prior = existing(store, g, cfg)
    if prior is not None:
        return {**prior, "created": False}
    if not g["eligible"]:
        return _save(store, g, cfg, None, {}, "refused", g["reasons"])
    rec = store.get(record_id)
    report = store.get(g["report_id"])
    full, bars, cut = research_region(store, load, rec["dataset"])
    label = rec["dataset"]
    split = chrono_split(len(bars))
    data = {
        "dataset": label,
        "full_rows": len(full),
        "research_rows": len(bars),
        "holdout_cut": cut,
        "research_end": int(bars.t[-1]) if len(bars) else None,
        "split": split.to_dict(),
        "full_content_hash": full.content_hash(),
        "research_content_hash": bars.content_hash(),
    }
    base = signal_of(rec, report)
    try:
        raw = sg.raw(base, bars)
    except sg.SignalError as exc:
        return _save(store, g, cfg, bars, {"data": data}, "refused", [str(exc)])
    train = raw[split.train]
    train = train[np.isfinite(train)]
    if train.size < MIN_SIGNAL_ROWS:
        return _save(store, g, cfg, bars, {"data": data}, "refused",
                     [f"only {train.size} finite signal rows on the training split; "
                      f"{MIN_SIGNAL_ROWS} needed"])
    center = float(np.median(train))
    sig = signal_of(rec, report, center)
    spread = np.abs(train - center)
    costs, cost_info, why = cost_model(cfg, bars)
    if why:
        return _save(store, g, cfg, bars, {"data": data, "costs": cost_info}, "refused", why)
    assert costs is not None
    ctx = None
    if cfg.context:
        ctx, why = context_filter(store, cfg.context, g, bars, split.train)
        if why:
            return _save(store, g, cfg, bars, {"data": data, "costs": cost_info}, "refused",
                         why)
    grid = [(q, k, side) for q in ENTRY_QUANTILES for k in range(len(EXITS)) for side in SIDES]
    grid = grid[: cfg.max_trials]
    trials: list[dict[str, Any]] = []
    specs: dict[str, dict[str, Any]] = {}
    base_fp: str | None = None
    data_end = int(bars.t[-1])
    for i, (q, k, side) in enumerate(grid):
        thr = float(np.quantile(spread, q))
        row: dict[str, Any] = {"index": i, "quantile": q, "exit": dict(EXITS[k]), "side": side,
                               "threshold": thr}
        if not thr > 0:
            row.update(status="skipped", reasons=["degenerate threshold (zero spread)"])
            trials.append(row)
            continue
        name = f"infinity {record_id[-10:]} q{int(q * 100)} x{k} {side}"
        try:
            spec = make_spec(sig, thr, EXITS[k], side, name, ctx)
        except StrategyError as exc:
            row.update(status="skipped", reasons=[f"spec refused: {exc}"])
            trials.append(row)
            continue
        fp = fingerprint(spec)
        row["fingerprint"] = fp
        known = research.known_failure(fp, bars.instrument, bars.timeframe, data_end)
        if known is not None:
            row.update(status="skipped",
                       reasons=[f"negative knowledge: {known.get('failure_reason', 'failed')}"])
            trials.append(row)
            continue
        research.register_strategy(
            genome=spec, version_id=fp, method="infinity_dna", seed=cfg.seed,
            complexity=complexity(spec), parents=[base_fp] if base_fp else [],
            created_by=actor[:64],
        )
        base_fp = base_fp or fp
        res = run_backtest(bars, spec, costs=costs, start=split.train.start,
                           stop=split.train.stop)
        obj = objective(res, spec)
        if research.status(fp) == "draft":
            research.transition(fp, "backtested", SOURCE, {"train": _metrics(res.metrics)})
        store.add_trial(family=TRIAL_FAMILY, config_hash=fp, dataset=label,
                        statistic=float(res.metrics.get("sharpe", float("nan"))),
                        p_value=None, n=int(res.metrics.get("trades", 0)),
                        signature=[t.entry_index for t in res.trades][:256])
        row.update(status="backtested", train=_metrics(res.metrics), objective=obj,
                   complexity=complexity(spec))
        specs[fp] = spec
        trials.append(row)
    tested = [t for t in trials if t["status"] == "backtested"]
    if not tested:
        return _save(store, g, cfg, bars, {"data": data, "signal": sig, "trials": trials},
                     "no_survivor", ["no trial could be backtested"])
    # --- validation and test (Phase 08 criteria)
    for t in tested:
        spec = specs[t["fingerprint"]]
        val = run_backtest(bars, spec, costs=costs, start=split.validation.start,
                           stop=split.validation.stop)
        test = run_backtest(bars, spec, costs=costs, start=split.test.start,
                            stop=split.test.stop)
        r = np.array([x.r_multiple for x in val.trades + test.trades])
        _, p = stats.one_sample_t(r) if len(r) >= 3 else (0.0, 1.0)
        t.update(validation=_metrics(val.metrics), test=_metrics(test.metrics),
                 oos_trades=int(len(r)), oos_mean_r=float(r.mean()) if len(r) else 0.0,
                 p_value=float(p))
    qs = stats.benjamini_hochberg([t["p_value"] for t in tested])
    for t, q in zip(tested, qs, strict=True):
        reasons = []
        if (t["validation"].get("sharpe") or 0) <= 0:
            reasons.append("validation Sharpe <= 0")
        if (t["test"].get("sharpe") or 0) <= 0:
            reasons.append("test Sharpe <= 0")
        if t["oos_trades"] < MIN_OOS_TRADES:
            reasons.append(f"only {t['oos_trades']} out-of-sample trades")
        if t["oos_mean_r"] <= 0:
            reasons.append("out-of-sample mean R <= 0")
        if q >= ALPHA:
            reasons.append(f"out-of-sample mean R not significant after BH over "
                           f"{len(tested)} trials (q={q:.3f})")
        t.update(q_value=float(q), verdict="validated" if not reasons else "rejected",
                 reasons=reasons)
        fp = t["fingerprint"]
        if research.status(fp) == "backtested":
            research.transition(fp, t["verdict"], SOURCE, {"q_value": q, "reasons": reasons})
        research.record_experiment(
            kind="validation", subject=fp, dataset=label, dataset_hash=bars.content_hash(),
            series=bars.series, split=split.to_dict(),
            params={"cost_bps": cfg.cost_bps, "cost_source": cfg.cost_source,
                    "context": cfg.context, "trials": len(tested), "source": record_id},
            seed=cfg.seed,
            metrics={"validation": t["validation"], "test": t["test"], "q_value": q,
                     "p_value": t["p_value"]},
            verdict=t["verdict"], reasons=reasons, agent=SOURCE,
        )
        if t["verdict"] == "rejected":
            _negative(research, t, specs[fp], bars, label, data_end, "validation", reasons)
    # --- adversarial suite on the best validated trials
    validated = sorted((t for t in tested if t["verdict"] == "validated"),
                       key=lambda t: t["objective"], reverse=True)
    from research.discovery.engine import DiscoveryEngine

    eff = DiscoveryEngine._effective_trials(bars, [specs[t["fingerprint"]] for t in tested],
                                            split, costs)
    per_year = 260 * 86400 / bars.step
    train_sr = [(t["train"].get("sharpe") or 0.0) / math.sqrt(per_year) for t in tested]
    sr_var = float(np.var(train_sr)) if len(train_sr) > 1 else 0.0
    attacked = []
    for t in validated[: cfg.adversarial_top]:
        fp = t["fingerprint"]
        rep = adversarial.attack(bars, specs[fp], costs=costs, seed=cfg.seed,
                                 trials=max(1, round(eff)), trial_sharpe_var=sr_var,
                                 split=split, monte_carlo_runs=cfg.monte_carlo_runs)
        status = "adversarial_survived" if rep["verdict"] == "survived" else "adversarial_broken"
        if research.status(fp) == "validated":
            research.transition(fp, status, SOURCE,
                                {"report_hash": rep["report_hash"], "failed": rep["failed"]})
        research.record_experiment(
            kind="adversarial", subject=fp, dataset=label, dataset_hash=bars.content_hash(),
            series=bars.series, split={},
            params={"cost_bps": cfg.cost_bps, "cost_source": cfg.cost_source},
            seed=cfg.seed, metrics={"tests": rep["tests"]}, verdict=rep["verdict"],
            reasons=rep["failed"], agent=SOURCE,
        )
        if status == "adversarial_broken":
            _negative(research, t, specs[fp], bars, label, data_end, "adversarial",
                      list(rep["failed"]))
        t.update(adversarial={"verdict": rep["verdict"], "failed": rep["failed"],
                              "report_hash": rep["report_hash"]})
        attacked.append(fp)
    survivors = [t["fingerprint"] for t in tested
                 if (t.get("adversarial") or {}).get("verdict") == "survived"]
    for t in trials:
        if t.get("fingerprint"):
            t["phase08_status"] = research.status(t["fingerprint"])
    outcome = "survivor" if survivors else "no_survivor"
    reasons = [] if survivors else [
        "no trial survived the Phase 08 ladder"
        + ("" if validated else " (none was validated out of sample)")
    ]
    return _save(store, g, cfg, bars, {
        "data": data,
        "signal": sig,
        "costs": cost_info,
        "context": ctx,
        "trials": trials,
        "trial_count": len(grid),
        "backtested": len(tested),
        "validated": [t["fingerprint"] for t in validated],
        "attacked": attacked,
        "not_attacked": max(0, len(validated) - len(attacked)),
        "effective_trials": eff,
        "train_sharpe_var": sr_var,
        "survivors": survivors,
        "lineage": {"strategy_root": base_fp, "method": "infinity_dna",
                    "operator": "pre-declared grid (threshold quantile x exit x side)"},
        "phase13": {
            "package": "GET /api/v1/infinity/strategies/{dna_id}/package?version=<fingerprint>",
            "next": "a human registers it through POST /api/v1/trading/strategies and "
                    "decides whether to evaluate it; nothing is submitted automatically",
        },
    }, outcome, reasons)


def _negative(research: Any, t: dict[str, Any], spec: dict[str, Any], bars: Bars, label: str,
              data_end: int, stage: str, reasons: list[str]) -> None:
    research.add_negative(
        fingerprint=t["fingerprint"], kind="strategy",
        hypothesis=spec.get("name", "infinity strategy"), method="infinity_dna",
        instrument=bars.instrument, timeframe=bars.timeframe, dataset=label,
        data_end=data_end, failure_reason=f"{stage}: " + ("; ".join(reasons) or "failed"),
        failed_tests=[stage], metrics=_r({k: t.get(k) for k in ("train", "validation", "test")}),
        conditions={"side": t["side"], "quantile": t["quantile"], "exit": t["exit"]},
        agent=SOURCE,
    )


# --------------------------------------------------------------- package
def package(store: KnowledgeStore, research: Any, load: Loader, dna_id: str,
            version: str, contracts: Any) -> dict[str, Any]:
    """A Phase 13 strategy package for a survivor, returned for a human to
    review and submit; nothing is registered here.

    ``contracts`` is the Phase 13 contract module (``SCHEMA``,
    ``validate_package``, ``package_version``), passed in by the caller:
    Infinity code never imports the trading package (a tested boundary)."""
    dna = store.get(dna_id)
    if dna is None or dna["kind"] != KIND:
        raise InventionError("unknown Strategy DNA record", code="dna_not_found")
    p = dna["payload"]
    if version not in (p.get("survivors") or []):
        raise InventionError("only a version that survived the Phase 08 adversarial suite "
                             "can be packaged", code="not_a_survivor")
    status = research.status(version)
    if status not in ("adversarial_survived", "paper_candidate"):
        raise InventionError(f"Phase 08 status is {status}", code="not_a_survivor")
    spec = research.strategy(version)["genome"]
    full = load(*split_label(p["data"]["dataset"]))
    if full.content_hash() != p["data"]["full_content_hash"]:
        raise InventionError("the dataset version changed since invention", code="data_changed")
    trial = next(t for t in p["trials"] if t.get("fingerprint") == version)
    cost_bps = float(p["config"]["cost_bps"])
    measured = p["config"].get("cost_source") == "measured"
    # Phase 13 charges a spread once per round trip; the same 2 x cost_bps of
    # notional, as a price distance at the research region's median close.
    # Measured costs (M24) use the observed spread column instead.
    research_bars = full.slice(0, int(p["data"]["research_rows"]))
    spread: Any = "observed" if measured else round(
        2 * cost_bps / 1e4 * float(np.median(research_bars.close)), 10)
    body = {
        "schema": contracts.SCHEMA,
        "name": f"Infinity DNA {version[:12]}",
        "rule": spec,
        "instruments": [full.instrument.upper()],
        "timeframes": [full.timeframe.upper()],
        "sizing": {"mode": "fixed_fractional", "risk_fraction": 0.005},
        "costs": {"spread": spread, "commission_per_lot": 0.0,
                  "slippage_points": 0, "latency_ms": 0},
        "required_capabilities": ["OHLC", "SPREAD"] if measured else ["OHLC"],
        "risk_limits": {"max_risk_per_trade": 0.005},
        "failure_conditions": {"max_drawdown": 0.25, "min_trades": MIN_OOS_TRADES},
        "provenance": {
            "source_records": [p["gate"]["record_id"], p["gate"]["report_id"], dna_id],
            "datasets": [{"label": p["data"]["dataset"], "hash": full.content_hash()}],
            "code_version": VERSION,
            "algorithm_versions": {"strategy_dna": VERSION, "signal": sg.VERSION},
            "seed": int(p["config"]["seed"]),
            "discovery_series": full.series,
            "experiments": [],
        },
        "limitations": [
            "invented from an M9-verified Infinity equation; Phase 08 splits are not "
            "independent of the data it was found on",
            "costs: the observed spread column (no commission in the data)" if measured else
            f"costs: a fixed spread of 2 x {cost_bps} bp of the median close; replace it with "
            "measured costs before evaluation",
            "the provenance names the full dataset version, so the Phase 13 holdout must be "
            "newer than every bar of it",
        ],
    }
    contracts.validate_package(body)
    return {
        "dna_id": dna_id,
        "version": version,
        "phase08_status": status,
        "trial": trial,
        "package": body,
        "package_version": contracts.package_version(body),
        "submit": "POST /api/v1/trading/strategies (a human action; trading control applies)",
        "note": "not registered, evaluated or traded by Infinity; live trading is disabled",
    }
