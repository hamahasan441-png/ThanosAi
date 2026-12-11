"""THANOS Infinity discovery cycle: one bounded pass of the scientific method.

    questions -> priorities -> budgeted selection -> experiments
      -> cycle-wide multiple-testing control -> replication on other
      instruments -> novelty -> hypothesis records -> knowledge graph
      -> meta-research records

Everything is computed from stored, versioned market datasets. Nothing here
places orders, reads accounts, or changes any policy. Each candidate ends in
one of the section-2 classifications and is written with its lineage; rejected
candidates are written too (negative knowledge), and a rejection is mirrored
into the Phase 08 negative-knowledge table when the store has one.

Classification rules (never stronger than the evidence):

* ``statistically_interesting``: passed its own method's validation *and* the
  cycle-wide Benjamini-Hochberg control over every primary test of the cycle;
* ``reproduced``: the fixed structure or relation was confirmed on another
  instrument from the *same* data source;
* ``independently_validated``: confirmed on a dataset from a *different*
  source;
* ``robust_under_stress`` and ``economically_relevant`` are never assigned
  here: no stress suite or cost model is applied in a discovery cycle.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from research.amqi_x.knowledge import KnowledgeStore, digest
from research.discovery.bars import Bars
from research.discovery.features import atr, efficiency_ratio, log_returns, rolling_std, sma
from research.discovery.stats import benjamini_hochberg
from research.infinity import features as fx
from research.infinity import hypothesis as hy
from research.infinity import templates as tp
from research.infinity.graph import KnowledgeGraph, claim, jaccard, tokens
from research.infinity.information import (
    discretize,
    fit_edges,
    mutual_information,
    scan,
    shift_null,
    transfer_entropy,
)
from research.infinity.mathlab import (
    DIMENSIONLESS,
    GPConfig,
    Variable,
    dim,
    discover,
    replicate,
    tree_from_json,
)
from research.infinity.meta import METHODS, MetaResearch
from research.infinity.novelty import NoveltyArchive, parse_sparse

CODE_VERSION = "infinity-engine-1"
D = DIMENSIONLESS


@dataclass
class Dataset:
    dataset_id: str
    version: str
    bars: Bars

    @property
    def label(self) -> str:
        return f"{self.dataset_id}@{self.version}"


@dataclass
class CycleConfig:
    max_seconds: float = 900.0
    max_questions: int = 6
    alpha: float = 0.05
    permutations: int = 199
    sparse_null_runs: int = 99
    gp_null_runs: int = 39
    replication_null_runs: int = 99
    gp_seconds: float = 3.0
    max_rows: int | None = None
    prior: float = 0.1
    seed: int = 0
    targets: tuple[str, ...] = ("next_range", "next_ret", "next_absret")
    state_targets: tuple[str, ...] = ("dlog_range",)
    # Direction only: MI with next_ret cannot tell direction from magnitude.
    info_targets: tuple[str, ...] = ("next_up",)
    kinds: tuple[str, ...] = ("information", "dynamics", "equation")
    # Never read bars inside a registered, active holdout (M9 protocol).
    respect_holdouts: bool = True
    # M10 derived-feature kinds ("cross_asset", "regime", "anomaly") run only
    # when listed in ``kinds``; the cross-asset sources are run_cycle(cross=).
    cross_variables: tuple[str, ...] = ("logret", "absret", "rv20")
    regime_features: tuple[str, ...] = ("vol", "hmm")
    regime_base_features: tuple[str, ...] = ("logret", "absret", "rv20", "range_rel")
    anomaly_features: tuple[str, ...] = ("abs_ret_z", "range_z", "iforest")
    # M14 "template" kind: which model templates to offer (empty: every one
    # that can run on the home bars).
    templates: tuple[str, ...] = ()
    template_null_runs: int = 99
    extra: dict[str, Any] = field(default_factory=dict)


# ------------------------------------------------------------------ state
def state(bars: Bars, max_rows: int | None = None, *, window: int = 20) -> dict[str, Any]:
    """Causal state variables (known at the close of bar t, with units) and
    forward targets (labels only, never inputs).

    ``window`` is the rolling window of ``vol20``, ``rv20`` and ``er20``. The
    names stay the same for every window so a stored structure can be rebuilt
    under a sensitivity variant; the definitions say which window was used.
    ``lookback`` gives, per input, how many past bars it reads (its value at
    t is available at the close of t); ``horizon`` gives, per target, how many
    future bars it reads."""
    if window < 2:
        raise ValueError("window must be at least 2")
    if max_rows and len(bars.close) > max_rows:
        cut = len(bars.close) - max_rows
        bars = Bars(
            instrument=bars.instrument,
            timeframe=bars.timeframe,
            t=bars.t[cut:],
            open=bars.open[cut:],
            high=bars.high[cut:],
            low=bars.low[cut:],
            close=bars.close[cut:],
            volume=bars.volume[cut:],
            spread=None if bars.spread is None else bars.spread[cut:],
            source=bars.source,
            series=bars.series,
            meta=dict(bars.meta),
        )
    c, h, lo = bars.close.astype(float), bars.high.astype(float), bars.low.astype(float)
    v = bars.volume.astype(float)
    n = len(c)
    ret = log_returns(c)
    rng_ = h - lo
    atr14 = atr(bars, 14)
    w = int(window)
    vol20 = sma(v, w)
    rv20 = rolling_std(np.nan_to_num(ret, nan=0.0), w)
    rv20[:w] = np.nan
    er20 = efficiency_ratio(c, w)
    variables = [
        Variable("close", c, dim(1), "close price of bar t"),
        Variable("range", rng_, dim(1), "high minus low of bar t"),
        Variable("atr14", atr14, dim(1), "Wilder ATR(14) through bar t"),
        Variable("volume", v, dim(volume=1), "volume of bar t as supplied by the source"),
        Variable("vol20", vol20, dim(volume=1), f"mean volume of the last {w} bars"),
        Variable("logret", ret, D, "log return of bar t"),
        Variable("absret", np.abs(ret), D, "absolute log return of bar t"),
        Variable("rv20", rv20, D, f"standard deviation of the last {w} log returns"),
        Variable("er20", er20, D, f"Kaufman efficiency ratio over {w} bars"),
    ]
    with np.errstate(divide="ignore", invalid="ignore"):
        nxt_range = np.full(n, np.nan)
        nxt_range[:-1] = (h[1:] - lo[1:]) / c[:-1]
        nxt_ret = np.full(n, np.nan)
        nxt_ret[:-1] = np.log(c[1:] / c[:-1])
        dlog = np.full(n, np.nan)
        ok = (rng_[1:] > 0) & (rng_[:-1] > 0)
        dlog[:-1] = np.where(
            ok, np.log(np.where(ok, rng_[1:], 1.0) / np.where(ok, rng_[:-1], 1.0)), np.nan
        )
        info = {
            "logret": ret,
            "absret": np.abs(ret),
            "rv20": rv20,
            "er20": er20,
            "range_rel": rng_ / c,
            "atr_rel": atr14 / c,
            "volume_rel": np.where(vol20 > 0, v / np.where(vol20 > 0, vol20, 1.0), np.nan),
        }
    targets = {
        "next_range": Variable(
            "next_range", nxt_range, D, "(high-low) of bar t+1 divided by close of bar t"
        ),
        "next_ret": Variable("next_ret", nxt_ret, D, "log return of bar t+1"),
        "next_absret": Variable(
            "next_absret", np.abs(nxt_ret), D, "absolute log return of bar t+1"
        ),
        "dlog_range": Variable("dlog_range", dlog, D, "log(range of bar t+1 / range of bar t)"),
        "next_up": Variable(
            "next_up",
            np.where(np.isfinite(nxt_ret), (nxt_ret > 0).astype(float), np.nan),
            D,
            "1 if the log return of bar t+1 is positive, else 0",
        ),
    }
    lookback = {
        "close": 0,
        "range": 0,
        "atr14": 42,  # Wilder ATR is recursive; three periods bound its memory
        "volume": 0,
        "vol20": w,
        "logret": 1,
        "absret": 1,
        "rv20": w + 1,
        "er20": w,
        "range_rel": 0,
        "atr_rel": 42,
        "volume_rel": w,
    }
    return {
        "variables": variables,
        "info_features": info,
        "targets": targets,
        "lookback": lookback,
        "horizon": {name: 1 for name in targets},
        "window": w,
        "t": np.asarray(bars.t, dtype=np.int64),
        "rows": n,
        "instrument": bars.instrument,
        "timeframe": bars.timeframe,
        "source": bars.source,
        "series": bars.series,
        "data_end": int(bars.t[-1]) if n else 0,
    }


# ------------------------------------------------------------ replication
def replicate_relation(
    rel: dict[str, Any],
    st: dict[str, Any],
    *,
    bins: int,
    permutations: int,
    alpha: float,
    seed: int,
) -> dict[str, Any]:
    """One pre-specified test of a stored relation on another dataset. Bin
    edges are fitted on the first 60%; the test uses the last 40% only."""
    x = st["info_features"].get(rel["source"])
    tv = st["targets"].get(rel["target"])
    if x is None or tv is None:
        return {"status": "rejected", "reasons": ["variables not available on this dataset"]}
    y = tv.values
    split = int(len(y) * 0.6)
    try:
        dx = discretize(x, fit_edges(x[:split], bins))[split:]
        dy = discretize(y, fit_edges(y[:split], bins))[split:]
    except ValueError as exc:
        return {"status": "rejected", "reasons": [f"cannot discretize: {exc}"]}
    lag = rel["lag"]
    stat = (
        mutual_information if rel["measure"] == "mi" else (lambda a, b: transfer_entropy(a, b, lag))
    )
    p, null = shift_null(stat, dx, dy, permutations=permutations, rng=np.random.default_rng(seed))
    value = float(stat(dx, dy))
    ok = bool(np.isfinite(p) and p <= alpha and value > float(null.mean()))
    return {
        "status": "reproduced"
        if ok
        else ("rejected" if not np.isfinite(p) or p > alpha else "inconclusive"),
        "reasons": [] if ok else [f"p={p:.3g}" if np.isfinite(p) else "no finite null"],
        "value_nats": value,
        "null_mean_nats": float(null.mean()) if null.size else None,
        "p": p,
        "rows_tested": len(y) - split,
    }


# ---------------------------------------------------------------- cycle
def before_holdout(store: KnowledgeStore, d: Dataset) -> tuple[Dataset, int | None]:
    """The dataset cut just before the earliest active holdout on its
    instrument and timeframe, so a cycle cannot read holdout bars."""
    from research.infinity.holdout import HoldoutRegistry

    cut = HoldoutRegistry(store).active_cut(d.bars.instrument, d.bars.timeframe)
    if cut is None:
        return d, None
    k = int(np.searchsorted(d.bars.t, cut))
    return Dataset(d.dataset_id, d.version, d.bars.slice(0, k)), cut


def _explored(store: KnowledgeStore) -> tuple[set[str], list[str]]:
    keys, texts = set(), []
    for r in store.records(kind="research_question", limit=500):
        keys.add(r["payload"]["key"])
        texts.append(r["payload"]["question"])
    return keys, texts


def _archive(store: KnowledgeStore, env: dict[str, np.ndarray]) -> NoveltyArchive:
    arc = NoveltyArchive()
    for r in store.records(kind="equation", limit=500):
        spec = r["payload"].get("structure_spec")
        if not spec or spec.get("kind") == "template":
            # A template's structure is fixed by its theory, not searched.
            continue
        tree = (
            parse_sparse(" + ".join(spec["terms"]))
            if spec["kind"] == "sparse"
            else tree_from_json(spec["tree"])
        )
        arc.add(r["record_id"], tree, env)
    return arc


DERIVED_KINDS = ("cross_asset", "regime", "anomaly")
# M23: structural_break questions run break templates through the template path.
TEMPLATE_KINDS = ("template", "structural_break")
KINDS = ("information", "dynamics", "equation", *DERIVED_KINDS, *TEMPLATE_KINDS)


def rows_of(bars: Bars, st: dict[str, Any]) -> Bars:
    """The bars ``state()`` used: its last ``st["rows"]`` rows."""
    n = int(st["rows"])
    return bars if len(bars) == n else bars.slice(len(bars) - n, len(bars))


def _derived_state(
    home: Dataset,
    st: dict[str, Any],
    cross: list[Dataset],
    cfg: CycleConfig,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """The home state with every derived feature the selected kinds need,
    and a report of what was built, refused and checked."""
    bars = home.bars
    if cfg.max_rows and len(bars) > cfg.max_rows:
        bars = bars.slice(len(bars) - cfg.max_rows, len(bars))
    report: dict[str, Any] = {"built": [], "refused": [], "clock": {}}
    specs: list[dict[str, Any]] = []
    others: dict[str, Bars] = {}
    if "cross_asset" in cfg.kinds:
        for d in cross:
            if d.bars.instrument.upper() == bars.instrument.upper():
                report["refused"].append({"source": d.label, "reason": "same instrument"})
                continue
            try:
                report["clock"][d.label] = fx.clock_check(bars, d.bars)
            except fx.FeatureError as exc:
                report["refused"].append({"source": d.label, "reason": str(exc)})
                continue
            others[d.label] = d.bars
            specs += [fx.cross_spec(d.label, d.bars.instrument, v) for v in cfg.cross_variables]
    if "regime" in cfg.kinds:
        specs += [fx.regime_spec(r) for r in cfg.regime_features]
    if "anomaly" in cfg.kinds:
        specs += [fx.anomaly_spec(a) for a in cfg.anomaly_features]
    out = st
    for spec in specs:
        try:
            out = fx.extend(out, bars, [spec], window=int(st.get("window", 20)), others=others,
                            seed=cfg.seed)
            report["built"].append(fx.name_of(spec))
        except fx.FeatureError as exc:
            report["refused"].append({"feature": fx.name_of(spec), "reason": str(exc)})
    report["sources"] = others
    return out, report


def _derived_scan(
    q: dict[str, Any],
    st: dict[str, Any],
    target: Variable,
    cfg: CycleConfig,
    p: dict[str, Any],
    derived: dict[str, Any],
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """Scans for one M10 question. Returns (scan result, extras) pairs; each
    extra dict is merged into the relations of its scan."""
    n = len(target.values)
    split = int(st["rows"] * 0.6)
    fit = np.zeros(n, dtype=bool)
    fit[:split] = True
    test = slice(split, n)
    info = st["info_features"]
    meta = st.get("derived", {})
    bins = int(p.get("bins", 6))
    lags = tuple(p.get("lags", [1, 2]))
    common = {"permutations": cfg.permutations, "alpha": cfg.alpha, "seed": cfg.seed}

    def run(feats: dict[str, np.ndarray], y: np.ndarray, lg: tuple[int, ...]) -> dict[str, Any]:
        return scan(feats, {q["target"]: y}, split=split, lags=lg, bins=bins, **common)

    out: list[tuple[dict[str, Any], dict[str, Any]]] = []
    if q["kind"] == "cross_asset":
        src = q["cross_source"]
        names = [k for k, m in meta.items()
                 if m["spec"].get("family") == "cross_asset" and m["spec"]["dataset"] == src]
        if not names:
            return out
        feats = {k: info[k] for k in names}
        first = next((k for k in names if k.endswith(".logret")), names[0])
        feats["placebo_xa"] = np.roll(info[first], n // 3)
        out.append((run(feats, target.values, lags), {"clock": derived["clock"].get(src)}))
        return out
    if q["kind"] == "anomaly":
        names = [k for k, m in meta.items() if m["spec"].get("family") == "anomaly"
                 and np.isfinite(info[k]).sum() >= 200]
        if not names:
            return out
        feats = {k: info[k] for k in names}
        feats["placebo_anomaly"] = np.roll(info[names[0]], n // 3)
        out.append((run(feats, target.values, lags), {}))
        return out
    # regime: the label itself, then relations inside each level
    names = [k for k, m in meta.items() if m["spec"].get("family") == "regime"]
    if not names:
        return out
    feats = {k: info[k] for k in names}
    feats["placebo_regime"] = np.roll(info[names[0]], n // 3)
    out.append((run(feats, target.values, lags), {}))
    base = {k: info[k] for k in cfg.regime_base_features if k in info}
    for rname in names:
        m = meta[rname]
        for li, level in enumerate(m["levels"]):
            mask = info[rname] == li
            if mask[:split].sum() < 300 or mask[split:].sum() < 200:
                continue
            y = np.where(mask, target.values, np.nan)
            feats = dict(base)
            feats["placebo_logret"] = np.roll(info["logret"], n // 3)
            res = run(feats, y, ())
            cond = {"feature": rname, "level": level, "spec": m["spec"]}
            het = {}
            for rel in res["relations"]:
                if rel["status"] == "statistically_interesting" and not rel["source"].startswith(
                        "placebo_"):
                    het[rel["source"]] = fx.heterogeneity(
                        info[rel["source"]], target.values, info[rname], li, bins=bins,
                        fit=fit, test=test, permutations=cfg.permutations, seed=cfg.seed,
                        scale=info["rv20"], scale_x=rel["source"] in fx.SCALE_FREE)
            out.append((res, {"condition": cond, "heterogeneity": het}))
    return out


@dataclass
class CycleCompute:
    """M13: run each (question, method) experiment as an isolated child
    process from ``pool``, at most ``parallelism`` at once, each under
    ``request``. Results are merged in question order, so the cycle-wide
    multiple-testing family and every record match a serial run."""

    pool: Any
    parallelism: int
    request: Any


def experiment(
    q: dict[str, Any],
    method: str,
    st: dict[str, Any],
    cfg: CycleConfig,
    p: dict[str, Any],
    derived: dict[str, Any],
) -> dict[str, Any]:
    """The computation of one (question, method): no store, no records.
    Runs in this process or in an isolated child (M13)."""
    if q["kind"] in TEMPLATE_KINDS:
        bars = derived["home_bars"]
        common = {"alpha": cfg.alpha, "null_runs": cfg.template_null_runs, "seed": cfg.seed}
        return {"kind": "template", "results": [
            tp.run(q["template"], st, bars, **common),
            tp.run(q["template"], st, bars, placebo=True, **common),
        ]}
    target = st["targets"][q["target"]]
    if q["kind"] in DERIVED_KINDS:
        return {"kind": "derived", "scans": _derived_scan(q, st, target, cfg, p, derived)}
    if method == "information_scan":
        feats = dict(st["info_features"])
        # Negative control: a real feature, circularly shifted by a third of
        # the sample. It must not survive.
        feats["placebo_logret"] = np.roll(feats["logret"], len(target.values) // 3)
        res = scan(
            feats,
            {q["target"]: target.values},
            split=int(st["rows"] * 0.6),
            lags=tuple(p.get("lags", [1, 2])),
            bins=int(p.get("bins", 6)),
            permutations=cfg.permutations,
            alpha=cfg.alpha,
            seed=cfg.seed,
        )
        return {"kind": "scan", "result": res}
    gpc = None
    if method == "genetic_programming":
        gpc = GPConfig(
            population=int(p["population"]),
            generations=int(p["generations"]),
            max_depth=int(p["max_depth"]),
            parsimony=float(p["parsimony"]),
            seed=cfg.seed,
            max_seconds=cfg.gp_seconds,
        )
    res = discover(
        st["variables"],
        target,
        method="sparse" if method == "sparse_regression" else "gp",
        null_runs=cfg.sparse_null_runs if method == "sparse_regression" else cfg.gp_null_runs,
        alpha=cfg.alpha,
        gp=gpc,
        seed=cfg.seed,
    )
    return {"kind": "discover", "result": res}


def _candidates(
    q: dict[str, Any],
    qrec: dict[str, Any],
    method: str,
    out: dict[str, Any],
    st: dict[str, Any],
    cfg: CycleConfig,
) -> list[dict[str, Any]]:
    if out["kind"] == "derived":
        return [
            _derived_candidate(q, qrec, res, rel, extra, st, cfg)
            for res, extra in out["scans"]
            for rel in res["relations"]
        ]
    if out["kind"] == "template":
        made = []
        for res in out["results"]:
            runnable = res["status"] != "not_testable"
            made.append({
                "type": "template" if runnable else "no_model",
                "method": method,
                "question": q,
                "question_record": qrec["record_id"],
                "result": res,
                "primary_p": res["primary_p"] if runnable else 1.0,
                "own_status": res["status"] if runnable else "rejected",
                "negative_control": bool(res["placebo"]),
                "subject": f"template:{res['template']}" + (":placebo" if res["placebo"] else ""),
                "limitations": res.get("limitations") or res.get("reasons"),
            })
        return made
    res = out["result"]
    if out["kind"] == "scan":
        return [
            {
                "type": "relation",
                "method": method,
                "question": q,
                "question_record": qrec["record_id"],
                "result": rel,
                "primary_p": rel["train_p"],
                "own_status": rel["status"],
                "negative_control": rel["source"].startswith("placebo_"),
                "subject": f"info:{rel['measure']}:{rel['source']}->{rel['target']}"
                f":lag{rel['lag']}",
                "method_detail": res["method"],
                "limitations": res["limitations"],
            }
            for rel in res["relations"]
        ]
    if res.get("equation") is not None:
        eq = res["equation"]
        return [
            {
                "type": "equation",
                "method": method,
                "question": q,
                "question_record": qrec["record_id"],
                "result": res,
                "primary_p": eq["null_control"]["p"],
                "own_status": res["status"],
                "negative_control": False,
                "subject": f"equation:{q['target']}:{eq['structure']}",
            }
        ]
    return [
        {
            "type": "no_model",
            "method": method,
            "question": q,
            "question_record": qrec["record_id"],
            "result": res,
            "primary_p": 1.0,
            "own_status": "rejected",
            "negative_control": False,
            "subject": f"equation:{q['target']}:none",
        }
    ]


def _run_isolated(
    compute: CycleCompute,
    chosen: list[dict[str, Any]],
    method_of: dict[str, list[str]],
    st: dict[str, Any],
    cfg: CycleConfig,
    params: dict[str, dict[str, Any]],
    slim: dict[str, Any],
    deadline_wall: float,
    question_record: Any,
    keep: Any,
    skipped_time: list[str],
) -> dict[str, Any]:
    """Every experiment as an isolated job. A question gets its record only
    if at least one of its methods returned, so a failed question stays
    unexplored and a later cycle asks it again. Failed jobs are reported;
    they are never counted as tested."""
    from ai.compute.pool import Job
    from research.infinity.compute_jobs import JOB_ID, register

    register()
    plan = [(q, m) for q in chosen for m in method_of[q["kind"]]]
    jobs = [
        Job(JOB_ID, (q, m, st, cfg, params[m], slim), request=compute.request,
            label=f"{q['key']}:{m}")
        for q, m in plan
    ]
    t0 = time.monotonic()
    deadline = time.monotonic() + max(0.0, deadline_wall - time.monotonic())
    results = compute.pool.run(jobs, parallelism=compute.parallelism, deadline=deadline)
    wall = time.monotonic() - t0
    failed = []
    by_q: dict[str, list[tuple[str, Any]]] = {}
    for (q, m), r in zip(plan, results, strict=True):
        if r.status == "ok":
            by_q.setdefault(q["key"], []).append((m, r))
        elif r.status == "skipped":
            skipped_time.append(f"{q['key']}:{m}")
        else:
            failed.append({"question": q["key"], "method": m, "status": r.status,
                           "error": r.error})
    for q in chosen:
        done = by_q.get(q["key"])
        if not done:
            continue
        qrec = question_record(q)
        for m, r in done:
            keep(q, qrec, m, r.value, r.wall_s)
    reports = [r.report() for r in results]
    cpu = [r.cpu_s for r in results if r.cpu_s is not None]
    rss = [r.max_rss_mb for r in results if r.max_rss_mb is not None]
    return {
        "mode": "isolated_processes",
        "parallelism": compute.parallelism,
        "request": compute.request.as_dict(),
        "jobs": len(jobs),
        "succeeded": sum(r.status == "ok" for r in results),
        "failed": failed,
        "skipped": sum(r.status == "skipped" for r in results),
        "cpu_s_reported": round(sum(cpu), 3),
        "cpu_s_unreported_jobs": len(results) - len(cpu),
        "max_rss_mb": max(rss) if rss else None,
        "wall_s": round(wall, 3),
        "job_wall_s_sum": round(sum(r.wall_s for r in results), 3),
        "job_reports": reports,
        "incomplete": bool(failed),
    }


def run_cycle(
    store: KnowledgeStore,
    datasets: list[Dataset],
    config: CycleConfig | None = None,
    *,
    cross: list[Dataset] | None = None,
    compute: CycleCompute | None = None,
) -> dict[str, Any]:
    """``datasets[0]`` is where questions are asked; every other dataset is
    used only to replicate what survives there. ``cross`` lists other
    instruments whose state may carry information about the home dataset
    (M10 ``cross_asset`` questions)."""
    if not datasets:
        raise ValueError("a discovery cycle needs at least one dataset")
    cfg = config or CycleConfig()
    unknown = [k for k in cfg.kinds if k not in KINDS]
    if unknown:
        raise ValueError(f"unknown question kinds {unknown}; use {list(KINDS)}")
    cross = list(cross or [])
    started = time.monotonic()
    cycle_id = "ic_" + uuid.uuid4().hex[:20]
    holdout_cuts: dict[str, int] = {}
    if cfg.respect_holdouts:
        cut_sets = []
        for d in datasets:
            cd, cut = before_holdout(store, d)
            if cut is not None:
                holdout_cuts[d.label] = cut
            cut_sets.append(cd)
        datasets = cut_sets
        cut_cross = []
        for d in cross:
            cd, cut = before_holdout(store, d)
            if cut is not None:
                holdout_cuts[d.label] = cut
            cut_cross.append(cd)
        cross = cut_cross
    graph = KnowledgeGraph(store)
    meta = MetaResearch(store)
    params = {m: meta.active(m)["parameters"] for m in METHODS}
    home = datasets[0]
    st = state(home.bars, cfg.max_rows)
    others = [(d, state(d.bars, cfg.max_rows)) for d in datasets[1:]]
    derived: dict[str, Any] = {"built": [], "refused": [], "clock": {}, "sources": {}}
    if set(cfg.kinds) & set(DERIVED_KINDS):
        st, derived = _derived_state(home, st, cross, cfg)
    rec_base = {
        "dataset": home.label,
        "instrument": st["instrument"],
        "timeframe": st["timeframe"],
        "series": st["series"],
        "data_end": st["data_end"],
    }

    # M14: the templates that can run on the home bars, and those refused.
    home_bars = rows_of(home.bars, st)
    tpl_run: list[str] = []
    tpl_refused: list[dict[str, str]] = []
    for tkind in TEMPLATE_KINDS:
        if tkind in cfg.kinds:
            a, b = tp.offered(home_bars, cfg.templates or None, kind=tkind)
            tpl_run += a
            tpl_refused += b

    # 1. questions, priorities, budgeted selection
    explored, past_texts = _explored(store)
    catalogue = {
        home.label: {
            "instrument": st["instrument"],
            "timeframe": st["timeframe"],
            "variables": [v.name for v in st["variables"]],
            "targets": list(cfg.targets),
            "state_targets": list(cfg.state_targets),
            "info_targets": list(cfg.info_targets),
            "cross_sources": [
                {"label": lb, "instrument": b.instrument}
                for lb, b in derived["sources"].items()
            ],
            "regime": any(k.startswith("regime.") for k in derived["built"]),
            "anomaly": any(k.startswith("anomaly.") for k in derived["built"]),
            "templates": [
                {"id": i, "model": tp.get(i).model, "discipline": tp.get(i).discipline,
                 "reference": tp.get(i).reference, "prediction": tp.get(i).prediction,
                 "target": tp.get(i).target, "kind": tp.get(i).question_kind}
                for i in tpl_run
            ],
        }
    }
    questions = [q for q in hy.generate_questions(catalogue, explored) if q["kind"] in cfg.kinds]
    perf = meta.performance()["methods"]
    cost = {
        "information": 20.0,
        "dynamics": 10.0,
        "equation": 10.0 + cfg.gp_seconds * (cfg.gp_null_runs + 1),
        "cross_asset": 25.0,
        "regime": 40.0,
        "anomaly": 20.0,
        "template": 15.0,
        "structural_break": 30.0,
    }
    # The M10 kinds are information scans over derived features, so they
    # report to the same method in meta-research.
    method_of = {
        "information": ["information_scan"],
        "dynamics": ["sparse_regression"],
        "equation": ["sparse_regression", "genetic_programming"],
        "cross_asset": ["information_scan"],
        "regime": ["information_scan"],
        "anomaly": ["information_scan"],
        "template": ["template_test"],
        "structural_break": ["template_test"],
    }
    for q in questions:
        sim = max((jaccard(tokens(q["question"]), tokens(t)) for t in past_texts), default=0.0)
        m0 = perf[method_of[q["kind"]][0]]
        pm = m0["reproduction_rate_posterior_mean"]
        gain = 0.0 if pm in (0, 1) else float(-(pm * np.log2(pm) + (1 - pm) * np.log2(1 - pm)))
        q["priority"] = hy.priority(
            {
                "scientific_value": 0.9 if q.get("target") in ("next_ret", "next_up") else 0.6,
                "novelty": 1.0 - sim,
                "information_gain": gain,
                "data_availability": min(1.0, st["rows"] / 5000),
                "testability": 1.0,
                "uncertainty": 1.0 if not q["already_explored"] else 0.2,
                "computational_cost": min(1.0, cost[q["kind"]] / 200.0),
                # A cross-asset question's text names both instruments, so
                # "B about A" and "A about B" share every word; only its key
                # (home, target, source) says whether it was asked before.
                "similarity_to_past": 1.0 if q["already_explored"] else (
                    min(sim, 0.99) if q["kind"] == "cross_asset" else sim),
            }
        )
        q["cost"] = cost[q["kind"]]
        q["id"] = q["key"]
    selection = hy.select(questions, budget_cost=cfg.max_seconds, max_items=cfg.max_questions)
    store.decide(
        kind="infinity_question_selection",
        subject=cycle_id,
        decision="selected",
        reason=f"{len(selection['chosen'])} of {len(questions)} questions under the budget",
        scores={
            "chosen": [q["key"] for q in selection["chosen"]],
            "skipped": selection["skipped"],
        },
    )

    # 2. experiments: in this process, or (M13) as isolated parallel jobs
    candidates: list[dict[str, Any]] = []
    runs: list[dict[str, Any]] = []
    skipped_time: list[str] = []
    env = {v.name: v.values for v in st["variables"]}
    slim: dict[str, Any] = {"clock": derived["clock"]}
    if set(TEMPLATE_KINDS) & set(cfg.kinds):
        slim["home_bars"] = home_bars

    def question_record(q: dict[str, Any]) -> dict[str, Any]:
        return graph.add(
            kind="research_question",
            epistemic="unknown",
            title=q["question"],
            payload={
                "key": q["key"],
                "question": q["question"],
                "kind": q["kind"],
                "priority": q["priority"],
                "cycle_id": cycle_id,
            },
            source="infinity.engine",
            code_version=CODE_VERSION,
            config={"key": q["key"]},
            evidence_grade="not_graded",
            confidence={"basis": "generated from the data catalogue"},
            limitations=["a question is not a claim"],
            **rec_base,
        )

    def keep(q: dict[str, Any], qrec: dict[str, Any], method: str, out: dict[str, Any],
             seconds: float) -> None:
        made = _candidates(q, qrec, method, out, st, cfg)
        candidates.extend(made)
        runs.append(
            {
                "method": method,
                "question": q["key"],
                "question_record": qrec["record_id"],
                "seconds": seconds,
                "candidates": len(made) if out.get("kind") != "discover" else 1,
            }
        )

    compute_report: dict[str, Any] = {"mode": "in_process", "parallelism": 1}
    if compute is None:
        for q in selection["chosen"]:
            if time.monotonic() - started > cfg.max_seconds:
                skipped_time.append(q["key"])
                continue
            qrec = question_record(q)
            for method in method_of[q["kind"]]:
                if time.monotonic() - started > cfg.max_seconds:
                    skipped_time.append(f"{q['key']}:{method}")
                    continue
                t0 = time.monotonic()
                out = experiment(q, method, st, cfg, params[method], slim)
                keep(q, qrec, method, out, time.monotonic() - t0)
    else:
        compute_report = _run_isolated(
            compute, selection["chosen"], method_of, st, cfg, params, slim,
            started + cfg.max_seconds, question_record, keep, skipped_time,
        )

    # 3. cycle-wide multiple-testing control over every primary test
    ps = [
        c["primary_p"] if c["primary_p"] is not None and np.isfinite(c["primary_p"]) else 1.0
        for c in candidates
    ]
    qs = benjamini_hochberg(ps) if ps else []
    controls_failed = []
    for c, qv in zip(candidates, qs, strict=True):
        c["cycle_q"] = float(qv)
        if c["own_status"] == "statistically_interesting" and qv <= cfg.alpha:
            c["status"] = "statistically_interesting"
        elif c["own_status"] == "statistically_interesting":
            c["status"] = "inconclusive"
            c.setdefault("extra_reasons", []).append(f"cycle-wide BH q={qv:.3g} > {cfg.alpha}")
        else:
            c["status"] = c["own_status"]
        if c["negative_control"] and c["status"] == "statistically_interesting":
            controls_failed.append(c["subject"])
    if controls_failed:
        # A placebo passed: the cycle's statistics are not trustworthy.
        for c in candidates:
            if c["status"] == "statistically_interesting":
                c["status"] = "inconclusive"
                c.setdefault("extra_reasons", []).append("a negative control passed in this cycle")

    # 4. replication, novelty, records
    archive = _archive(store, env)
    trials_before = store.trial_summary(dataset=home.label)["distinct"]
    written = []
    for c in candidates:
        if c["negative_control"] or c["type"] == "no_model":
            written.append(_write_rejection(store, graph, c, cycle_id, rec_base, st))
            continue
        reps = []
        if c["status"] == "statistically_interesting" and c.get("derived"):
            reps = _replicate_derived(c, others, cfg, params, st)
        elif c["status"] == "statistically_interesting" and c["type"] == "template":
            for d, ost in others:
                r = tp.replicate(c["result"], ost, rows_of(d.bars, ost), alpha=cfg.alpha,
                                 null_runs=cfg.replication_null_runs, seed=cfg.seed)
                r.update({"dataset": d.label, "instrument": ost["instrument"],
                          "timeframe": ost["timeframe"], "source": ost["source"],
                          "same_source": ost["source"] == st["source"]})
                reps.append(r)
        elif c["status"] == "statistically_interesting":
            for d, ost in others:
                if c["type"] == "equation":
                    r = replicate(
                        c["result"]["structure_spec"],
                        ost["variables"],
                        ost["targets"][c["question"]["target"]],
                        null_runs=cfg.replication_null_runs,
                        alpha=cfg.alpha,
                        seed=cfg.seed,
                    )
                else:
                    r = replicate_relation(
                        c["result"],
                        ost,
                        bins=int(params["information_scan"].get("bins", 6)),
                        permutations=cfg.permutations,
                        alpha=cfg.alpha,
                        seed=cfg.seed,
                    )
                r.update(
                    {
                        "dataset": d.label,
                        "instrument": ost["instrument"],
                        "timeframe": ost["timeframe"],
                        "source": ost["source"],
                        "same_source": ost["source"] == st["source"],
                    }
                )
                reps.append(r)
        c["replications"] = reps
        written.append(
            _write_candidate(
                store,
                graph,
                archive,
                env,
                c,
                cycle_id,
                rec_base,
                st,
                cfg,
                trials_before,
                len(candidates),
            )
        )

    # 5. meta-research records
    for r in runs:
        mine = [w for w in written if w["method"] == r["method"] and w["question"] == r["question"]]
        meta.record_run(
            method=r["method"],
            question_key=r["question"],
            dataset=home.label,
            instrument=st["instrument"],
            timeframe=st["timeframe"],
            data_end=st["data_end"],
            candidates=r["candidates"],
            survivors=sum(
                w["status_before_replication"] == "statistically_interesting" for w in mine
            ),
            reproduced=sum(bool(w["reproduced_on"]) for w in mine),
            seconds=r["seconds"],
            parameters=params[r["method"]],
            cycle_id=cycle_id,
            parents=[(r["question_record"], "derived_from")],
        )

    summary = {
        "cycle_id": cycle_id,
        "dataset": home.label,
        "replication_datasets": [d.label for d, _ in others],
        "seconds": round(time.monotonic() - started, 2),
        "questions_generated": len(questions),
        "questions_run": len({r["question"] for r in runs}),
        "skipped_for_time": skipped_time,
        "skipped_by_selection": selection["skipped"],
        "candidates": len(candidates),
        "by_classification": _count(written),
        "negative_controls": {
            "tested": sum(c["negative_control"] for c in candidates),
            "passed_wrongly": controls_failed,
        },
        "contradictions": sum(len(w["contradictions"]) for w in written),
        "results": [
            {
                k: w[k]
                for k in (
                    "record_id",
                    "hypothesis_id",
                    "subject",
                    "method",
                    "classifications",
                    "evidence_grade",
                    "posterior_upper_bound",
                    "reproduced_on",
                )
            }
            for w in written
            if w["status_before_replication"] == "statistically_interesting"
        ],
        "config": {k: (list(v) if isinstance(v, tuple) else v)
                   for k, v in cfg.__dict__.items() if k != "extra"},
        "holdout_cuts": holdout_cuts,
        "derived_features": {
            "built": derived["built"],
            "refused": derived["refused"],
            "clock": derived["clock"],
            "cross_sources": list(derived["sources"]),
        },
        "method_parameters": params,
        "templates": {"offered": tpl_run, "refused": tpl_refused,
                      "version": tp.VERSION} if set(TEMPLATE_KINDS) & set(cfg.kinds) else None,
        "compute": compute_report,
        "limitations": [
            "dependence and fitted equations are descriptions of these samples, not laws",
            "no transaction-cost model or stress suite was applied: nothing is "
            "economically_relevant or robust_under_stress",
            "GP runs are time-bounded, so results can differ across machines",
        ],
    }
    store.add(
        kind="report",
        source="infinity.engine",
        code_version=CODE_VERSION,
        config={"cycle": cycle_id},
        evidence_grade="not_graded",
        confidence={"basis": "cycle summary"},
        limitations=summary["limitations"],
        title=f"Infinity discovery cycle {cycle_id} on {home.label}"[:300],
        payload={**summary, "epistemic": "observation"},
        **rec_base,
    )
    return summary


def _derived_candidate(
    q: dict[str, Any],
    qrec: dict[str, Any],
    res: dict[str, Any],
    rel: dict[str, Any],
    extra: dict[str, Any],
    st: dict[str, Any],
    cfg: CycleConfig,
) -> dict[str, Any]:
    """One candidate from an M10 scan. The method's own status is tightened:
    a cross-asset relation must add information beyond the home instrument's
    own variable and come from clocks that agree; a regime-conditional
    relation must be stronger inside its regime than outside it."""
    rel = dict(rel)
    meta = st.get("derived", {}).get(rel["source"])
    cond = extra.get("condition")
    placebo = rel["source"].startswith("placebo_")
    reasons = list(rel.get("reasons", []))
    status = rel["status"]
    if meta is not None:
        rel["feature_spec"] = meta["spec"]
        rel["feature_definition"] = meta["definition"]
    if cond is not None:
        rel["condition"] = cond
    if not placebo and status == "statistically_interesting":
        if q["kind"] == "cross_asset":
            clock = extra.get("clock") or {}
            rel["clock"] = {k: clock.get(k) for k in ("strongest_lag", "flagged",
                                                       "correlation_by_lag")}
            own = fx.own_variable(rel.get("feature_spec"))
            n = len(st["targets"][q["target"]].values)
            split = int(st["rows"] * 0.6)
            fit = np.zeros(n, dtype=bool)
            fit[:split] = True
            bo = fx.beyond_own(
                st["info_features"][rel["source"]], st["info_features"][own],
                st["targets"][q["target"]].values, measure=rel["measure"], lag=rel["lag"],
                bins=6, fit=fit, test=slice(split, n), permutations=cfg.permutations,
                alpha=cfg.alpha, seed=cfg.seed,
            ) if own else {"passed": False, "reasons": ["no own variable to compare"]}
            rel["beyond_own"] = bo
            if clock.get("flagged"):
                status = "inconclusive"
                reasons.append("the two instruments' clocks may be offset: " +
                               str(clock.get("interpretation")))
            elif not bo["passed"]:
                status = "inconclusive"
                reasons += bo.get("reasons", [])
        if cond is not None:
            het = extra.get("heterogeneity", {}).get(rel["source"]) or {}
            rel["heterogeneity"] = het
            hp = het.get("p")
            if not (hp is not None and np.isfinite(hp) and hp <= cfg.alpha
                    and (het.get("difference_nats") or 0) > 0):
                status = "inconclusive"
                reasons.append(
                    "not specific to the regime: the relation is not stronger inside "
                    f"{cond['feature']}={cond['level']} than outside it"
                    + (f" (p={hp:.3g})" if hp is not None and np.isfinite(hp) else "")
                )
    rel["status"] = status
    rel["reasons"] = reasons
    where = f"|{cond['feature']}={cond['level']}" if cond else ""
    return {
        "type": "relation",
        "method": "information_scan",
        "question": q,
        "question_record": qrec["record_id"],
        "result": rel,
        "primary_p": rel["train_p"],
        "own_status": status,
        "negative_control": placebo,
        "derived": q["kind"],
        "subject": (
            f"info:{rel['measure']}:{rel['source']}->{rel['target']}{where}:lag{rel['lag']}"
        ),
        "method_detail": {**res["method"], "kind": q["kind"]},
        "limitations": res["limitations"] + (
            ["derived feature: " + rel["feature_definition"]] if meta is not None else []
        ),
    }


def _replicate_derived(
    c: dict[str, Any],
    others: list[tuple[Dataset, dict[str, Any]]],
    cfg: CycleConfig,
    params: dict[str, Any],
    home_st: dict[str, Any],
) -> list[dict[str, Any]]:
    """Regime and anomaly relations are rebuilt on each other dataset and
    tested once there. A cross-asset relation is specific to its pair of
    instruments and is not replicated here (the verifier tests it on its
    holdout and folds)."""
    if c["derived"] == "cross_asset":
        return []
    rel = c["result"]
    reps = []
    for d, ost in others:
        try:
            b = fx.Builder([rel["feature_spec"]] if rel.get("feature_spec") else [],
                           condition=rel.get("condition"), target=rel["target"], seed=cfg.seed)
            xst = b(d.bars, cfg.max_rows, window=int(home_st.get("window", 20)))
        except fx.FeatureError:
            continue
        r = replicate_relation(
            rel, xst, bins=int(params["information_scan"].get("bins", 6)),
            permutations=cfg.permutations, alpha=cfg.alpha, seed=cfg.seed,
        )
        r.update({
            "dataset": d.label,
            "instrument": ost["instrument"],
            "timeframe": ost["timeframe"],
            "source": ost["source"],
            "same_source": ost["source"] == home_st["source"],
        })
        reps.append(r)
    return reps


def _count(written: list[dict[str, Any]]) -> dict[str, int]:
    out: dict[str, int] = {}
    for w in written:
        for c in w["classifications"]:
            out[c] = out.get(c, 0) + 1
    return out


def _grade(status: str, reproduced: bool) -> str:
    if status == "rejected":
        return "rejected"
    if status == "inconclusive":
        return "inconclusive"
    return "out_of_sample_validated" if reproduced else "statistically_supported"


def _write_rejection(store, graph, c, cycle_id, rec_base, st) -> dict[str, Any]:  # noqa: ANN001
    reasons = list(c["result"].get("reasons", [])) + c.get("extra_reasons", [])
    if c["negative_control"]:
        reasons = ["negative control (placebo feature)"] + reasons
        status = "rejected" if c["status"] != "statistically_interesting" else "inconclusive"
    else:
        status = "rejected"
    rec = graph.add(
        kind="rejected_finding",
        epistemic="rejected_claim" if status == "rejected" else "observation",
        title=f"{c['subject']} on {st['instrument']} {st['timeframe']}"[:300],
        payload={
            "cycle_id": cycle_id,
            "method": c["method"],
            "result": c["result"],
            "reasons": reasons,
            "negative_control": c["negative_control"],
        },
        source="infinity.engine",
        code_version=CODE_VERSION,
        config={"cycle": cycle_id, "subject": c["subject"], "method": c["method"]},
        evidence_grade="rejected" if status == "rejected" else "inconclusive",
        confidence={"primary_p": c["primary_p"], "cycle_q": c.get("cycle_q")},
        limitations=["a rejection holds for this sample, method and budget only"],
        parents=[(c["question_record"], "generated_from")],
        **rec_base,
    )
    return {
        "record_id": rec["record_id"],
        "hypothesis_id": None,
        "subject": c["subject"],
        "method": c["method"],
        "question": c["question"]["key"],
        "classifications": [status],
        "evidence_grade": rec["evidence_grade"],
        "posterior_upper_bound": None,
        "reproduced_on": [],
        "status_before_replication": status,
        "contradictions": rec["contradictions"],
    }


def _write_candidate(
    store, graph, archive, env, c, cycle_id, rec_base, st, cfg, trials_before, family
) -> dict[str, Any]:  # noqa: ANN001, PLR0913
    q = c["question"]
    res = c["result"]
    status = c["status"]
    reps = c.get("replications", [])
    same = [r["dataset"] for r in reps if r["status"] == "reproduced" and r["same_source"]]
    indep = [r["dataset"] for r in reps if r["status"] == "reproduced" and not r["same_source"]]
    scope = f"{st['instrument']} {st['timeframe']}"

    # novelty
    if c["type"] == "equation":
        spec = res["structure_spec"]
        tree = (
            parse_sparse(" + ".join(spec["terms"]))
            if spec["kind"] == "sparse"
            else tree_from_json(spec["tree"])
        )
        novelty = archive.assess(c["subject"], tree, env)
        novelty["scope"] = "relative to this knowledge store only; not a literature search"
        archive.add(c["subject"], tree, env)
    else:
        prior_claims = graph.claims(c["subject"])
        novelty = {
            "scope": "relative to this knowledge store only; not a literature search",
            "syntactically_novel": not prior_claims,
            "structurally_novel": not prior_claims,
            "previous_records": [r["record_id"] for r in prior_claims],
            "classifications": [] if prior_claims else ["syntactically_novel"],
        }

    classes = ["newly_generated", *novelty["classifications"]]
    if status == "statistically_interesting":
        classes.append("statistically_interesting")
        if same:
            classes.append("reproduced")
        if indep:
            classes.append("independently_validated")
    else:
        classes.append(status)
    p_values = [c["primary_p"]] + [
        r.get("p", r.get("null_p")) for r in reps if r.get("p", r.get("null_p")) is not None
    ]
    posterior = hy.posterior_upper_bound(cfg.prior, [p for p in p_values if p is not None])

    reasons = list(res.get("reasons", [])) + c.get("extra_reasons", [])
    if c["type"] == "template":
        h, kind, payload, statistic = _template_record(c, res, q, st, rec_base, cfg, family,
                                                       trials_before)
    elif c["type"] == "equation":
        eq = res["equation"]
        h = hy.Hypothesis(
            question=q["question"],
            null_hypothesis=(
                f"No dimensionally admissible model in this search space predicts {q['target']} "
                "out of sample better than the same search run on circularly shifted targets."
            ),
            alternative_hypothesis=(
                f"{eq['formula']} predicts {q['target']} out of sample better than that null."
            ),
            specification={
                "formula": eq["formula"],
                "structure": res["structure_spec"],
                "target_dimension": eq["target_dimension"],
            },
            assumptions=eq["assumptions"],
            data_requirements={
                "dataset": rec_base["dataset"],
                "rows": st["rows"],
                "variables": sorted(eq["variables"]) or ["(none)"],
            },
            features={
                k: f"{v['definition']} [{v['dimension']}]" for k, v in eq["variables"].items()
            }
            or {"none": "intercept only"},
            targets={q["target"]: st["targets"][q["target"]].definition},
            expected_effect="test R² > 0 and the validation R² above the shifted-target null",
            timeframe=st["timeframe"],
            experiment_design=eq["fitting_data"],
            statistical_methods=[
                "pipeline-level circular-shift null",
                "chronological train/validation/test, test read once",
                "coefficient sign stability over four training blocks",
                "fixed-structure replication on other instruments",
            ],
            multiple_testing={
                "cycle_family_size": family,
                "cycle_bh_q": c["cycle_q"],
                "distinct_trials_on_dataset_before_cycle": trials_before,
            },
            rejection_conditions=eq["failure_conditions"]
            + ["null p > alpha", "test R² <= 0", "unstable signs"],
            reproducibility={
                "code_version": CODE_VERSION,
                "seed": cfg.seed,
                "dataset": rec_base["dataset"],
                "method": c["method"],
            },
        )
        kind = "equation"
        payload = {
            "equation": eq,
            "structure_spec": res["structure_spec"],
            "search": res.get("search"),
        }
        statistic = eq["errors"]["test_r2"]
    else:
        rel = res
        cond = rel.get("condition")
        where = f" on bars where {cond['feature']} is {cond['level']}" if cond else ""
        h = hy.Hypothesis(
            question=q["question"],
            null_hypothesis=(
                f"{rel['source']} carries no information about {rel['target']}{where} "
                f"({rel['measure']}, lag {rel['lag']}) beyond circular shifts."
            ),
            alternative_hypothesis=(
                f"{rel['source']} carries information about {rel['target']}{where} "
                f"({rel['measure']}, lag {rel['lag']})."
            ),
            specification={
                "measure": rel["measure"],
                "lag": rel["lag"],
                "source": rel["source"],
                "target": rel["target"],
                **c["method_detail"],
                # The regime level is part of what is claimed: without it the
                # "high" and "low" relations share one hypothesis id, and the
                # store links both findings to whichever was written first.
                **({"condition": cond} if cond else {}),
            },
            assumptions=[
                "stationarity within each split",
                "quantile bins fitted on the training split",
            ],
            data_requirements={"dataset": rec_base["dataset"], "rows": st["rows"]},
            features={rel["source"]: rel.get("feature_definition")
                      or "state feature known at bar t (dimensionless)"},
            targets={rel["target"]: st["targets"][rel["target"]].definition},
            expected_effect=(
                "information above the shift null on train, confirmed on the later split"
            ),
            timeframe=st["timeframe"],
            experiment_design={"train": "first 60%", "test": "last 40%, read once for survivors"},
            statistical_methods=[
                "plug-in entropy with Miller-Madow correction",
                "circular-shift null",
                "BH",
            ],
            multiple_testing={
                "scan_bh_q": rel["train_q_bh"],
                "cycle_family_size": family,
                "cycle_bh_q": c["cycle_q"],
                "distinct_trials_on_dataset_before_cycle": trials_before,
            },
            rejection_conditions=[
                "BH q > alpha",
                "test-split p > alpha",
                "a negative control passes",
            ],
            reproducibility={
                "code_version": CODE_VERSION,
                "seed": cfg.seed,
                "dataset": rec_base["dataset"],
                "permutations": cfg.permutations,
            },
        )
        kind = "information_relation"
        payload = {"relation": rel, "method": c["method_detail"]}
        if rel["target"] in ("next_ret",):
            payload["interpretation"] = (
                "mutual information and transfer entropy do not separate direction from "
                "magnitude: dependence on next_ret may be dependence of its size "
                "(volatility), not of its sign; next_up tests direction"
            )
        statistic = rel["train_value_nats"]
    h.classifications = [x for x in classes if x in hy.CLASSIFICATIONS]
    h.record_experiment(
        validation={
            "status": status,
            "reasons": reasons,
            "primary_p": c["primary_p"],
            "cycle_bh_q": c["cycle_q"],
            "replications": reps,
            "posterior_upper_bound": posterior,
            "prior": cfg.prior,
            "not_assessed": ["robust_under_stress", "economically_relevant"],
        },
        novelty=novelty,
    )
    hrec = graph.add(
        kind="hypothesis",
        epistemic="hypothesis" if status != "rejected" else "rejected_claim",
        title=h.alternative_hypothesis,
        payload={"hypothesis": h.as_dict(), "cycle_id": cycle_id},
        source="infinity.engine",
        code_version=CODE_VERSION,
        config={"hypothesis_id": h.id, "dataset": rec_base["dataset"]},
        evidence_grade="not_graded",
        confidence={"basis": "specification"},
        limitations=["a hypothesis is not evidence"],
        parents=[(c["question_record"], "generated_from")],
        **rec_base,
    )
    conclusion = {"statistically_interesting": "supported", "rejected": "rejected"}.get(
        status, "inconclusive"
    )
    grade = _grade(status, bool(same or indep))
    crec = graph.add(
        kind=kind,
        epistemic="observation" if status != "rejected" else "rejected_claim",
        title=f"{c['subject']} on {scope}"[:300],
        payload={
            **payload,
            "subject": c["subject"],
            "status": status,
            "classifications": h.classifications,
            "reasons": reasons,
            "replications": reps,
            "posterior_upper_bound": posterior,
            "novelty": novelty,
            "cycle_id": cycle_id,
        },
        claim_key=claim(c["subject"], scope, conclusion),
        source="infinity.engine",
        code_version=CODE_VERSION,
        config={"cycle": cycle_id, "subject": c["subject"], "method": c["method"]},
        evidence_grade=grade,
        confidence={
            "primary_p": c["primary_p"],
            "cycle_q": c["cycle_q"],
            "posterior_upper_bound": posterior,
        },
        limitations=c.get("limitations")
        or res.get("equation", {}).get("failure_conditions", ["sample-specific"]),
        parents=[(hrec["record_id"], "tests")],
        **rec_base,
    )
    store.add_trial(
        family=f"infinity_{c['method']}",
        config_hash=digest({"subject": c["subject"]}),
        dataset=rec_base["dataset"],
        statistic=statistic,
        p_value=c["primary_p"],
        n=st["rows"],
        signature=[],
    )
    contradictions = list(crec["contradictions"])
    for r in reps:
        rconc = (
            "supported"
            if r["status"] == "reproduced"
            else ("rejected" if r["status"] == "rejected" else "inconclusive")
        )
        rrec = graph.add(
            kind="validation_evidence",
            epistemic="observation",
            title=f"replication of {c['subject']} on {r['instrument']} {r['timeframe']}"[:300],
            payload={"replication": r, "of": crec["record_id"], "cycle_id": cycle_id},
            claim_key=claim(c["subject"], f"{r['instrument']} {r['timeframe']}", rconc),
            source="infinity.engine",
            dataset=r["dataset"],
            instrument=r["instrument"],
            timeframe=r["timeframe"],
            series=rec_base["series"],
            data_end=rec_base["data_end"],
            code_version=CODE_VERSION,
            config={"cycle": cycle_id, "subject": c["subject"], "replication": r["dataset"]},
            evidence_grade="out_of_sample_validated"
            if r["status"] == "reproduced"
            else ("rejected" if r["status"] == "rejected" else "inconclusive"),
            confidence={"p": r.get("p", r.get("null_p"))},
            limitations=["one pre-specified test on one other dataset"],
            parents=[(crec["record_id"], "replicates")],
        )
        contradictions += rrec["contradictions"]
    if status == "rejected":
        store.record_negative(
            fingerprint=digest({"subject": c["subject"], "scope": scope})[:64],
            kind="infinity_" + kind,
            hypothesis=h.alternative_hypothesis[:2000],
            method=c["method"],
            instrument=st["instrument"],
            timeframe=st["timeframe"],
            dataset=rec_base["dataset"],
            data_end=rec_base["data_end"],
            reason="; ".join(reasons) or "rejected",
            failed_tests=reasons,
            metrics={"primary_p": c["primary_p"], "cycle_q": c["cycle_q"]},
            conditions={"cycle_id": cycle_id},
        )
    return {
        "record_id": crec["record_id"],
        "hypothesis_id": h.id,
        "subject": c["subject"],
        "method": c["method"],
        "question": q["key"],
        "classifications": h.classifications,
        "evidence_grade": grade,
        "posterior_upper_bound": round(posterior, 6),
        "reproduced_on": same + indep,
        "status_before_replication": status,
        "contradictions": contradictions,
    }

def _template_stat(res: dict[str, Any]) -> float:
    """One number for the trial registry: the template's own test statistic."""
    st_ = res.get("statistic") or {}
    for v in (st_.get("test_r2"), (res.get("parameters") or {}).get("H_train"),
              (st_.get("train") or {}).get("excess") if isinstance(st_.get("train"), dict)
              else None,
              (st_.get("train") or {}).get("z_vs_gaussian") if isinstance(st_.get("train"), dict)
              else None,
              (res.get("parameters") or {}).get("round_ratio_train"),
              (res.get("parameters") or {}).get("value_train"),
              (res.get("parameters") or {}).get("gain_train")):
        if v is not None and np.isfinite(v):
            return float(v)
    return float("nan")


def _template_record(c, res, q, st, rec_base, cfg, family, trials_before):  # noqa: ANN001, PLR0913
    """M14: hypothesis, record kind and payload of one template result. A
    template whose claim is its whole linear equation becomes an ``equation``
    record whose ``structure_spec`` M9 can rebuild; any other template (the
    nested PI test included) becomes a ``model_test`` record."""
    t = tp.get(res["template"])
    h = hy.Hypothesis(
        question=q["question"],
        null_hypothesis=f"{t.baseline} explains the data as well as the {t.model} model.",
        alternative_hypothesis=f"{t.model} ({t.discipline.replace('_', ' ')}): "
                               f"{t.prediction}.",
        specification={"template": t.id, "discipline": t.discipline, "model": t.model,
                       "reference": t.reference, "mapping": t.mapping,
                       "prediction": t.prediction,
                       **({"structure": res["structure_spec"]} if t.linear else {})},
        assumptions=["the mapping of model quantities to market variables is an analogy, "
                     "not a claim about the market's mechanism",
                     "stationarity within each split"],
        data_requirements={"dataset": rec_base["dataset"], "rows": st["rows"],
                           "fields": list(t.required_data)},
        features=dict(t.mapping),
        targets={t.target: st["targets"][t.target].definition} if t.target
        else {"bars": "the series itself (" + ", ".join(t.required_data) + ")"},
        expected_effect=t.prediction,
        timeframe=st["timeframe"],
        experiment_design=res.get("fitting") or {"train": "first 60%", "test": "last 40%"},
        statistical_methods=[t.baseline, "pre-specified prediction and sign",
                             "placebo: " + t.placebo, "cycle-wide BH"],
        multiple_testing={"cycle_family_size": family, "cycle_bh_q": c["cycle_q"],
                          "distinct_trials_on_dataset_before_cycle": trials_before},
        rejection_conditions=[t.falsification, "a negative control passes",
                              "cycle-wide BH q > alpha"],
        reproducibility={"code_version": CODE_VERSION, "templates_version": tp.VERSION,
                         "seed": cfg.seed, "dataset": rec_base["dataset"],
                         "null_runs": cfg.template_null_runs},
    )
    common = {"template": res, "model": t.describe()}
    if t.verifiable_by_m9:
        payload = {
            **common,
            "equation": {
                "target": t.target,
                "formula": f"{t.target} = a + " + " + ".join(
                    f"{res['parameters']['coef_' + n]:.4g}*{n}" for n in t.terms),
                "method": "template_test",
                "template": t.id,
                "errors": {"test_r2": res["statistic"]["test_r2"]},
                "failure_conditions": [t.falsification],
            },
            "structure_spec": res["structure_spec"],
        }
        return h, "equation", payload, float(res["statistic"]["test_r2"])
    return h, "model_test", common, _template_stat(res)
