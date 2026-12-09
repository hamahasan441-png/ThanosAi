"""Research Director: deterministic planning and execution of research programs.

The director looks at the stored datasets and the knowledge library and
lists research opportunities: a study (an engine) on a dataset version. Each
opportunity is scored on the factors below and every choice is written to
the decision log with its reason and scores.

    novelty                 the study has not run on this dataset version
    data_availability       bars on hand relative to what the study needs
    uncertainty             share of earlier results that stayed undecided
    information_gain        novelty, uncertainty and newer data combined
    feasibility             the study can run at all on this data
    cost                    estimated compute seconds (lower is better)
    relevance               the instrument is one the user selected
    independent_validation  stored findings elsewhere could be replicated here
    expected_value          information gain x feasibility

Profit is not a factor and no score reads a backtest return. A program is a
plan of opportunities with a cursor. ``step`` runs studies until its time
budget is spent and saves the cursor after each one, so a crash or restart
resumes at the next study; a study that was interrupted runs again and its
records are idempotent, so nothing is stored twice.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from research.amqi_x import (
    adversarial,
    anomalies,
    causal_ladder,
    evolution,
    genome,
    grammar,
    hypothesis_lab,
    markets,
    motifs,
    synthetic,
)
from research.amqi_x import study as st
from research.amqi_x.knowledge import KnowledgeError, KnowledgeStore, digest, snapshot
from research.discovery.bars import Bars, dataset_label
from research.intelligence import validation

VERSION = "12.0"
WEIGHTS = {
    "novelty": 0.20,
    "information_gain": 0.20,
    "uncertainty": 0.10,
    "data_availability": 0.10,
    "feasibility": 0.10,
    "relevance": 0.10,
    "independent_validation": 0.10,
    "expected_value": 0.10,
    "cost": -0.10,
}
FORBIDDEN_FACTORS = ("profit", "return", "pnl", "sharpe")


def _strip(x: Any) -> Any:
    if isinstance(x, dict):
        return {k: _strip(v) for k, v in x.items() if k not in ("idx", "_idx", "_regime_mask")}
    if isinstance(x, list):
        return [_strip(v) for v in x]
    if isinstance(x, np.ndarray):
        return x.tolist() if x.size <= 256 else f"array[{x.size}]"
    return x


def _grade(g: str | None) -> str:
    return g if g in validation.LEVELS else "not_graded"


def persist(
    store: KnowledgeStore,
    ctx: st.StudyContext,
    *,
    kind: str,
    source: str,
    key: str,
    title: str,
    grade: str | None,
    confidence: dict[str, Any] | None,
    limitations: list[str],
    payload: dict[str, Any],
    parents: list[tuple[str, str]] | None = None,
) -> dict[str, Any]:
    return store.add(
        kind=kind,
        source=source,
        dataset=ctx.label,
        instrument=ctx.instrument,
        timeframe=ctx.timeframe,
        series=ctx.series,
        data_end=ctx.data_end,
        code_version=ctx.code,
        config={"key": key, "dataset": ctx.label, "horizon": ctx.horizon},
        evidence_grade=_grade(grade),
        confidence=_strip(confidence or {}),
        limitations=limitations or st.LIMITATIONS,
        title=title,
        payload=_strip(payload),
        parents=parents,
    )


# ----------------------------------------------------------------- studies
def _challenge(
    ctx: st.StudyContext,
    extra: dict,
    idx: np.ndarray,
    direction: int | None,
    grade: str,
    raw_p: float | None,
    detector: Any,
    ablations: dict[str, np.ndarray] | None = None,
) -> dict[str, Any]:
    d = direction if direction in (-1, 1) else 1
    return adversarial.challenge(
        ctx,
        idx,
        np.full(len(idx), float(d)),
        grade=grade,
        raw_p=raw_p,
        detector=detector,
        ablations=ablations,
        other_instruments=extra.get("others_by_symbol"),
    )


def _persist_challenge(
    store: KnowledgeStore, ctx: st.StudyContext, key: str, ch: dict[str, Any], parent: str
) -> dict[str, Any]:
    return persist(
        store,
        ctx,
        kind="challenge",
        source="adversarial",
        key=f"challenge:{key}",
        title=f"Adversarial challenge of {key}",
        grade=ch["grade_after"],
        confidence={"applicable": ch["applicable"], "failed": ch["failed"]},
        limitations=["tests that did not run are listed as not_applicable"],
        payload=ch,
        parents=[(parent, "challenges")],
    )


def _signed_detector(find: Any, direction: int | None) -> Any:
    d = float(direction if direction in (-1, 1) else 1)

    def detector(bars: Any) -> tuple[np.ndarray, np.ndarray]:
        i = np.asarray(find(bars), dtype=int)
        return i, np.full(len(i), d)

    return detector


def _motif_finder(shape: dict[str, Any]) -> Any:
    seed = np.asarray(shape["seed"], dtype=float)
    m, radius = len(seed), float(shape["radius"])

    def find(bars: Any) -> np.ndarray:
        x = np.log(bars.close)
        if len(x) < 2 * m:
            return np.array([], dtype=int)
        c = motifs._occurrences(motifs.distance_profile(seed, x), radius, m) + m - 1
        return c[c < len(bars) - 1]

    return find


def _grammar_finder(sentence: list[str], gap: int) -> Any:
    def find(bars: Any) -> np.ndarray:
        found = grammar.sentences(grammar.tokenize(bars), length=len(sentence), gap=gap)
        return np.array([i for i in found.get(tuple(sentence), []) if i < len(bars) - 1])

    return find


def _run_motifs(ctx: st.StudyContext, store: KnowledgeStore, extra: dict) -> list[dict]:
    out = []
    for m in motifs.discover(ctx):
        f = m["forward"]
        ch = None
        if validation.at_least(f["grade"], "statistically_supported") and "_idx" in m:
            ch = _challenge(
                ctx,
                extra,
                m["_idx"],
                f["direction"],
                f["grade"],
                f["confidence"].get("train_p"),
                _signed_detector(_motif_finder(m["shape"]), f["direction"]),
            )
            m = {**m, "grade": ch["grade_after"], "challenge": _challenge_summary(ch)}
        rec = persist(
            store,
            ctx,
            kind="motif",
            source="motifs",
            key=m["key"],
            title=m["title"],
            grade=m["grade"],
            confidence=m["confidence"],
            limitations=m["limitations"],
            payload=m,
        )
        out.append(rec)
        if ch is not None:
            out.append(_persist_challenge(store, ctx, m["key"], ch, rec["record_id"]))
    return out


def _challenge_summary(ch: dict[str, Any]) -> dict[str, Any]:
    keys = ("grade_before", "grade_after", "outcome", "applicable", "failed", "critical_failures")
    return {k: ch.get(k) for k in keys}


def _run_grammar(ctx: st.StudyContext, store: KnowledgeStore, extra: dict) -> list[dict]:
    out = []
    for g in grammar.discover(ctx):
        sm = g["outcomes"]["signed_move"]
        ch = None
        if validation.at_least(sm["grade"], "statistically_supported") and "_idx" in g:
            ch = _challenge(
                ctx,
                extra,
                g["_idx"],
                sm["direction"],
                sm["grade"],
                sm["confidence"].get("train_p"),
                _signed_detector(_grammar_finder(g["sentence"], g["gap"]), sm["direction"]),
            )
            signed = {**sm, "grade": ch["grade_after"], "challenge": _challenge_summary(ch)}
            absolute = g["outcomes"]["absolute_move"]
            best = (
                signed
                if grammar._rank(signed["grade"]) >= grammar._rank(absolute["grade"])
                else absolute
            )
            g = {
                **g,
                "outcomes": {"signed_move": signed, "absolute_move": absolute},
                "grade": best["grade"],
                "confidence": best["confidence"],
            }
        rec = persist(
            store,
            ctx,
            kind="grammar_sequence",
            source="grammar",
            key=g["key"],
            title=g["title"],
            grade=g["grade"],
            confidence=g["confidence"],
            limitations=g["limitations"],
            payload=g,
        )
        out.append(rec)
        if ch is not None:
            out.append(_persist_challenge(store, ctx, g["key"], ch, rec["record_id"]))
    return out


def _run_genome(ctx: st.StudyContext, store: KnowledgeStore, extra: dict) -> list[dict]:
    g = genome.build(ctx)
    nov = genome.novelty(ctx, g)
    rec = persist(
        store,
        ctx,
        kind="genome",
        source="genome",
        key=f"genome:{ctx.label}",
        title=f"{ctx.instrument} {ctx.timeframe} market genome",
        grade="not_graded",
        confidence={},
        limitations=g.get("limitations", st.LIMITATIONS),
        payload={**g, "novelty": nov},
    )
    reg = g.get("regimes") or {}
    out = [rec]
    if reg.get("available"):
        out.append(
            persist(
                store,
                ctx,
                kind="regime",
                source="genome",
                key=f"regimes:{ctx.label}",
                title=f"{ctx.instrument} {ctx.timeframe} regime map",
                grade="not_graded",
                confidence={"stability": reg.get("stability")},
                limitations=g.get("limitations", st.LIMITATIONS),
                payload=reg,
                parents=[(rec["record_id"], "derived_from")],
            )
        )
    return out


def _run_anomalies(ctx: st.StudyContext, store: KnowledgeStore, extra: dict) -> list[dict]:
    a = anomalies.discover(ctx)
    if not a.get("available"):
        return []
    rec = a.get("recurring_statistical_anomalies") or {}
    return [
        persist(
            store,
            ctx,
            kind="anomaly",
            source="anomalies",
            key=f"anomalies:{ctx.label}",
            title=f"{ctx.instrument} {ctx.timeframe} anomaly scan",
            grade=rec.get("grade", "not_graded"),
            confidence=rec.get("confidence", {}),
            limitations=a["limitations"],
            payload={**a, "items": a["items"][:200]},
        )
    ]


def _replications(ctx: st.StudyContext, store: KnowledgeStore) -> list[dict[str, Any]]:
    reps = []
    for kind in ("motif", "grammar_sequence"):
        for r in store.records(kind=kind, limit=200):
            if r["dataset"] == ctx.label or r["series"] == "synthetic":
                continue
            if not validation.at_least(r["evidence_grade"], "statistically_supported"):
                continue
            p = r["payload"]
            if kind == "motif":
                idx = motifs.replicate(ctx, p["shape"])
                definition = f"occurrences of stored motif {p['key']} (fixed seed and radius)"
            else:
                idx = grammar.replicate(ctx, p["sentence"], p["gap"])
                definition = f"sentence {' > '.join(p['sentence'])} within {p['gap']} bars"
            reps.append(
                {
                    "source_title": r["title"],
                    "source_key": p["key"],
                    "source_record": r["record_id"],
                    "definition": definition,
                    "idx": idx,
                }
            )
    return reps[:20]


def _run_hypotheses(ctx: st.StudyContext, store: KnowledgeStore, extra: dict) -> list[dict]:
    reps = _replications(ctx, store)
    results = hypothesis_lab.run(ctx, store, replications=reps)
    specs, feats, derived = None, None, None
    out = []
    for h in results:
        parents = []
        src = h["spec"].get("source_record")
        if src:
            parents.append((src, "tests"))
        kind = "rejected_finding" if h["grade"] == "rejected" else "hypothesis"
        rec = persist(
            store,
            ctx,
            kind=kind,
            source="hypothesis_lab",
            key=h["key"],
            title=h["title"],
            grade=h["grade"],
            confidence=h.get("confidence"),
            limitations=h["limitations"],
            payload=h,
            parents=parents,
        )
        out.append(rec)
        if "idx" in h and validation.at_least(h["grade"], "statistically_supported"):
            if specs is None:
                specs, feats, derived = hypothesis_lab.generate(ctx, replications=reps)
            spec = next((s for s in specs if s["hypothesis_id"] == h["key"]), None)
            d = h["direction"] if h["direction"] in (-1, 1) else 1
            ch = _challenge(
                ctx,
                extra,
                h["idx"],
                d,
                h["grade"],
                h["confidence"].get("train_p"),
                hypothesis_lab.detector_for(h["spec"], d),
                hypothesis_lab.ablations(spec, feats, derived, len(ctx.bars)) if spec else None,
            )
            out.append(_persist_challenge(store, ctx, h["key"], ch, rec["record_id"]))
            if ch["grade_after"] != h["grade"]:
                try:
                    store.transition(
                        h["key"],
                        ch["grade_after"],
                        f"adversarial challenge: {ch['outcome']}",
                        {"failed": ch["failed"], "critical": ch["critical_failures"]},
                    )
                except KnowledgeError:
                    pass
    return out


def _run_causal(ctx: st.StudyContext, store: KnowledgeStore, extra: dict) -> list[dict]:
    c = causal_ladder.study(ctx, extra.get("others"))
    if not c.get("available"):
        return []
    top = c["relations"][0]["level"] if c["relations"] else "none"
    return [
        persist(
            store,
            ctx,
            kind="causal",
            source="causal_ladder",
            key=f"causal:{ctx.label}:{','.join(c['instruments'])}",
            title=f"Causal ladder: {', '.join(c['instruments'])} {ctx.timeframe} (top: {top})",
            grade="not_graded",
            confidence={"top_level": top},
            limitations=c["limitations"],
            payload=c,
        )
    ]


def _run_markets(ctx: st.StudyContext, store: KnowledgeStore, extra: dict) -> list[dict]:
    others = extra.get("others") or []
    if not others:
        return []
    m = markets.study([ctx.bars, *others], end_t=int(ctx.research.t[-1]))
    if not m.get("available"):
        return []
    return [
        persist(
            store,
            ctx,
            kind="cross_market",
            source="markets",
            key=f"markets:{ctx.label}:{','.join(m['instruments'])}",
            title=f"Cross-market study {', '.join(m['instruments'])} {m['timeframe']}",
            grade="not_graded",
            confidence={},
            limitations=["correlation, lead-lag and transmission are associations"],
            payload=m,
        )
    ]


def _run_mtf(ctx: st.StudyContext, store: KnowledgeStore, extra: dict) -> list[dict]:
    m = markets.mtf(ctx)
    out = []
    for f in m["findings"]:
        out.append(
            persist(
                store,
                ctx,
                kind="finding",
                source="mtf",
                key=f["key"],
                title=f["meta"].get("question", f["key"]),
                grade=f["grade"],
                confidence=f["confidence"],
                limitations=st.LIMITATIONS + [m["alignment"]],
                payload={**f, "layers": m["layers"], "refused": m["refused"]},
            )
        )
    return out


def _run_evolution(ctx: st.StudyContext, store: KnowledgeStore, extra: dict) -> list[dict]:
    e = evolution.evolve(
        ctx,
        population=int(extra.get("population", 16)),
        generations=int(extra.get("generations", 3)),
        seed=ctx.seed,
        store=store,
        research_store=store.negative,
    )
    out = []
    for c in e["candidates"]:
        if c["status"] not in ("candidate", "inconclusive"):
            continue
        out.append(
            persist(
                store,
                ctx,
                kind="strategy_candidate",
                source="evolution",
                key=f"strategy:{c['fingerprint']}",
                title=f"Evolved rule {c['fingerprint'][:12]} ({c['status']})",
                grade="experimental" if c["status"] == "candidate" else "inconclusive",
                confidence={"deflated_sharpe": c["deflated_sharpe"], "pbo": e["pbo"]},
                limitations=[
                    "train selection, validation check only; the test split and the holdout "
                    "were not read",
                    "a candidate is a draft strategy version; it is never promoted from here",
                ],
                payload={**c, "run": {k: e[k] for k in ("evaluated", "pbo", "history")}},
            )
        )
    for p in evolution.retirement_proposals(store, ctx):
        out.append(
            persist(
                store,
                ctx,
                kind="retirement_proposal",
                source="evolution",
                key=f"retire:{p['record_id']}:{ctx.label}",
                title=f"Retirement proposal for {p['record_id']}",
                grade="not_graded",
                confidence={},
                limitations=["a proposal; nothing is deleted or demoted automatically"],
                payload=p,
                parents=[(p["record_id"], "retires")],
            )
        )
    return out


def _run_calibration(ctx: st.StudyContext, store: KnowledgeStore, extra: dict) -> list[dict]:
    c = synthetic.calibrate(runs=int(extra.get("runs", 2)), n=3000, seed=ctx.seed)
    sctx = st.context(synthetic.scenario("random_walk", 300, seed=ctx.seed)[0], store=None)
    return [
        persist(
            store,
            sctx,
            kind="calibration",
            source="synthetic",
            key=f"calibration:{VERSION}:{ctx.code}:{ctx.seed}",
            title=f"Null calibration {'passed' if c['passed'] else 'FAILED'}",
            grade="not_graded",
            confidence={"false_oos": c["false_out_of_sample_validated"]},
            limitations=["synthetic series only; measures the engine, not any market"],
            payload=c,
        )
    ]


Runner = Callable[[st.StudyContext, KnowledgeStore, dict], list[dict]]
# name: (runner, minimum bars, rough seconds per 1000 bars, needs other instruments)
STUDIES: dict[str, tuple[Runner, int, float, bool]] = {
    "genome": (_run_genome, 800, 0.3, False),
    "anomalies": (_run_anomalies, 1200, 0.5, False),
    "motifs": (_run_motifs, 1000, 0.2, False),
    "grammar": (_run_grammar, 1500, 1.0, False),
    "hypotheses": (_run_hypotheses, 1500, 1.0, False),
    "mtf": (_run_mtf, 2000, 0.2, False),
    "causal": (_run_causal, 600, 0.5, False),
    "markets": (_run_markets, 600, 0.3, True),
    "evolution": (_run_evolution, 2000, 1.0, False),
    "calibration": (_run_calibration, 0, 0.0, False),
}


# ------------------------------------------------------------ opportunities
def opportunities(
    store: KnowledgeStore,
    datasets: list[dict[str, Any]],
    *,
    studies: list[str] | None = None,
    selected: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Score every (study, dataset) pair. ``datasets`` are DatasetStore rows."""
    studies = studies or list(STUDIES)
    selected_u = {s.upper() for s in selected or []}
    supported = {
        r["payload"].get("key")
        for kind in ("motif", "grammar_sequence")
        for r in store.records(kind=kind, limit=200)
        if validation.at_least(r["evidence_grade"], "statistically_supported")
    }
    out = []
    for d in datasets:
        if not d.get("accepted", True):
            continue
        label = f"{d['dataset_id']}@{d['version']}"
        inst = str(d.get("instrument", "")).upper()
        same_tf = [
            o
            for o in datasets
            if o is not d and o.get("timeframe") == d.get("timeframe") and o.get("accepted", True)
        ]
        prior = store.records(dataset=label, limit=500)
        by_source: dict[str, list[dict]] = {}
        for r in prior:
            by_source.setdefault(r["source"], []).append(r)
        newest = max((r["data_end"] for r in store.records(instrument=inst, limit=50)), default=0)
        for name in studies:
            if name not in STUDIES:
                continue
            if name == "calibration":
                continue
            _, need, cost_k, needs_others = STUDIES[name]
            rows = int(d.get("rows", 0))
            src = {
                "hypotheses": "hypothesis_lab",
                "genome": "genome",
                "evolution": "evolution",
            }.get(name, name)
            done = by_source.get(src, [])
            undecided = [
                r
                for r in done
                if r["evidence_grade"] in ("inconclusive", "requires_more_data", "preliminary")
            ]
            novelty = 1.0 if not done else 0.0
            availability = min(1.0, rows / need) if need else 1.0
            feasible = rows >= need and (not needs_others or bool(same_tf))
            uncertainty = len(undecided) / len(done) if done else 1.0
            newer = 1.0 if int(d.get("end") or 0) > newest else 0.0
            gain = min(1.0, 0.5 * novelty + 0.3 * uncertainty + 0.2 * newer)
            cost_s = cost_k * rows / 1000
            relevance = 1.0 if not selected_u or inst in selected_u else 0.3
            replicable = 1.0 if (name == "hypotheses" and supported) else 0.0
            scores = {
                "novelty": novelty,
                "information_gain": gain,
                "uncertainty": uncertainty,
                "data_availability": availability,
                "feasibility": 1.0 if feasible else 0.0,
                "relevance": relevance,
                "independent_validation": replicable,
                "expected_value": gain * (1.0 if feasible else 0.0),
                "cost": min(1.0, cost_s / 60),
            }
            priority = sum(WEIGHTS[k] * v for k, v in scores.items())
            reasons = []
            if not feasible:
                reasons.append(
                    f"needs {need} bars, has {rows}"
                    + ("; needs another instrument on this timeframe" if needs_others else "")
                )
            if not novelty:
                reasons.append(f"already run ({len(done)} records)")
            if undecided:
                reasons.append(f"{len(undecided)} earlier results undecided")
            out.append(
                {
                    "opportunity_id": digest([name, label])[:16],
                    "study": name,
                    "dataset": label,
                    "dataset_id": d["dataset_id"],
                    "version": d["version"],
                    "instrument": inst,
                    "timeframe": d.get("timeframe"),
                    "series": d.get("series"),
                    "rows": rows,
                    "priority": round(priority, 4),
                    "scores": scores,
                    "estimated_seconds": round(cost_s, 2),
                    "feasible": feasible,
                    "needs_more_data": rows < need,
                    "reasons": reasons,
                }
            )
    out.sort(key=lambda o: (-o["feasible"], -o["priority"], o["opportunity_id"]))
    return out


def recommendations(opps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Data the director would need. It never fetches anything itself."""
    recs = {}
    for o in opps:
        if o["needs_more_data"]:
            need = STUDIES[o["study"]][1]
            key = o["dataset"]
            cur = recs.get(key)
            if cur is None or need > cur["bars_needed"]:
                recs[key] = {
                    "dataset": key,
                    "instrument": o["instrument"],
                    "timeframe": o["timeframe"],
                    "bars_available": o["rows"],
                    "bars_needed": need,
                    "action": "import more history through the data acquisition endpoints",
                }
    return list(recs.values())


def plan(
    store: KnowledgeStore,
    opps: list[dict[str, Any]],
    *,
    budget_seconds: float,
    max_studies: int,
    program_id: str | None = None,
) -> list[dict[str, Any]]:
    chosen: list[dict[str, Any]] = []
    spent = 0.0
    seen = set()
    for o in opps:
        if len(chosen) >= max_studies:
            decision, reason = "deferred", f"study limit {max_studies} reached"
        elif not o["feasible"]:
            decision, reason = "skipped", "; ".join(o["reasons"]) or "not feasible"
        elif o["opportunity_id"] in seen:
            decision, reason = "skipped", "duplicate of a planned study"
        elif not o["scores"]["novelty"] and not o["scores"]["uncertainty"]:
            decision, reason = "skipped", "already run with decided results; nothing to gain"
        elif spent + o["estimated_seconds"] > budget_seconds and chosen:
            decision, reason = "deferred", f"compute budget {budget_seconds:.0f}s reached"
        else:
            decision, reason = "planned", f"priority {o['priority']:.3f}"
            chosen.append(
                {k: o[k] for k in ("opportunity_id", "study", "dataset", "dataset_id", "version")}
            )
            seen.add(o["opportunity_id"])
            spent += o["estimated_seconds"]
        store.decide(
            kind="plan",
            subject=f"{o['study']} on {o['dataset']}",
            decision=decision,
            reason=reason,
            scores={**o["scores"], "priority": o["priority"]},
            program_id=program_id,
        )
    return chosen


# ----------------------------------------------------------------- programs
Loader = Callable[[str, str], Bars]


def create_program(
    store: KnowledgeStore,
    datasets: list[dict[str, Any]],
    *,
    name: str,
    studies: list[str] | None = None,
    selected: list[str] | None = None,
    budget_seconds: float = 600.0,
    max_studies: int = 20,
    horizon: int = 10,
    seed: int = 0,
    calibrate: bool = False,
) -> tuple[dict[str, Any], bool]:
    unknown = [s for s in studies or [] if s not in STUDIES]
    if unknown:
        raise KnowledgeError(f"unknown studies {unknown}; known: {sorted(STUDIES)}")
    config = {
        "name": name,
        "studies": sorted(studies or STUDIES),
        "selected": sorted(s.upper() for s in selected or []),
        "datasets": sorted(f"{d['dataset_id']}@{d['version']}" for d in datasets),
        "horizon": horizon,
        "seed": seed,
        "calibrate": calibrate,
        "version": VERSION,
    }
    opps = opportunities(store, datasets, studies=studies, selected=selected)
    prog, created = store.create_program(name, config, [])
    if not created:
        store.decide(
            kind="dedupe",
            subject=name,
            decision="reused",
            reason=f"an active program {prog['program_id']} has the same configuration",
            program_id=prog["program_id"],
        )
        return prog, False
    chosen = plan(
        store,
        opps,
        budget_seconds=budget_seconds,
        max_studies=max_studies,
        program_id=prog["program_id"],
    )
    if calibrate:
        chosen.insert(
            0,
            {
                "opportunity_id": "calibration",
                "study": "calibration",
                "dataset": None,
                "dataset_id": None,
                "version": None,
            },
        )
    prog = store.update_program(prog["program_id"], plan=chosen)
    return prog, True


# ------------------------------------------------------- experiment registry
EXPERIMENT_KIND = "amqi_x.study"
REPRODUCTION_KIND = "amqi_x.reproduction"


def engine_versions() -> dict[str, str]:
    return {
        m.__name__.rsplit(".", 1)[-1]: m.VERSION
        for m in (
            adversarial,
            anomalies,
            causal_ladder,
            evolution,
            genome,
            grammar,
            hypothesis_lab,
            markets,
            motifs,
            synthetic,
        )
    } | {"director": VERSION}


@dataclass
class _Run:
    item: dict[str, Any]
    program_id: str
    cfg: dict[str, Any]
    started_at: float
    label: str = ""
    data_hash: str = ""
    series: str = "unknown"
    others: list[str] = field(default_factory=list)
    others_hash: str = ""
    split: dict[str, Any] = field(default_factory=dict)


def _prepare(
    item: dict[str, Any],
    cfg: dict[str, Any],
    store: KnowledgeStore,
    load: Loader,
    others: Callable[[dict[str, Any]], list[Bars]] | None,
    run: _Run,
) -> tuple[Bars, st.StudyContext, dict[str, Any]]:
    if item["study"] == "calibration":
        bars = synthetic.scenario("random_walk", 300, seed=cfg.get("seed", 0))[0]
    else:
        bars = load(item["dataset_id"], item["version"])
    # The run is described before the study starts, so a failure is still
    # registered with the exact data it was given.
    run.label = dataset_label(bars)
    run.data_hash = bars.content_hash()
    run.series = bars.series
    ctx = st.context(bars, horizon=cfg.get("horizon", 10), seed=cfg.get("seed", 0), store=store)
    run.split = {
        "bars": len(bars),
        "research": [0, ctx.holdout_start],
        "holdout": [ctx.holdout_start, len(bars)],
    }
    other = others({**item, "program_datasets": cfg.get("datasets", [])}) if others else []
    run.others = [dataset_label(b) for b in other]
    run.others_hash = digest(sorted(b.content_hash() for b in other))
    extra = {"others": other, "others_by_symbol": {b.instrument: b for b in other}}
    return bars, ctx, extra


def result_hash(recs: list[dict[str, Any]] | None, error: str | None = None) -> str:
    """What a run concluded, independent of when or how often it ran:
    the configs it graded, their grades and rounded confidences (or the error)."""
    if recs is None:
        return digest({"error": error})
    rows = sorted(
        (r["kind"], r["config_hash"], r["evidence_grade"], digest(_rounded(r["confidence"])))
        for r in recs
    )
    return digest(rows)


def _rounded(v: Any) -> Any:
    # Rounded so a last-bit float difference between platforms is not a
    # failed reproduction.
    if isinstance(v, float):
        return round(v, 6)
    if isinstance(v, dict):
        return {k: _rounded(x) for k, x in v.items()}
    if isinstance(v, list | tuple):
        return [_rounded(x) for x in v]
    return v


def register(store: KnowledgeStore, run: _Run, summary: dict[str, Any]) -> str | None:
    """Record one study run in the Phase 08 experiment registry."""
    if store.negative is None:
        return None
    item = run.item
    rec = store.negative.record_experiment(
        kind=EXPERIMENT_KIND,
        # Column widths of the Phase 08 registry (subject 64, dataset 160).
        subject=f"{item['study']}:{run.label or item.get('dataset')}"[:64],
        dataset=(run.label or str(item.get("dataset")))[:160],
        dataset_hash=run.data_hash,
        series=run.series,
        split=run.split,
        params={
            "study": item["study"],
            "item": item,
            "program_id": run.program_id,
            "horizon": run.cfg.get("horizon", 10),
            "program_datasets": run.cfg.get("datasets", []),
            "others": run.others,
            "others_hash": run.others_hash,
            "versions": engine_versions(),
            "started_at": run.started_at,
        },
        seed=int(run.cfg.get("seed", 0)),
        metrics=dict(summary),
        verdict=summary["status"],
        reasons=[summary["error"]] if summary.get("error") else [],
        agent="amqi_x",
    )
    return rec["id"]


def experiments(
    store: KnowledgeStore, *, study: str | None = None, limit: int = 100
) -> list[dict[str, Any]]:
    if store.negative is None:
        return []
    rows = store.negative.experiments(kind=EXPERIMENT_KIND, limit=max(limit * 4, limit))
    if study:
        rows = [r for r in rows if r["params"].get("study") == study]
    return rows[:limit]


def reproduce(
    store: KnowledgeStore,
    experiment_id: str,
    load: Loader,
    *,
    others: Callable[[dict[str, Any]], list[Bars]] | None = None,
) -> dict[str, Any]:
    """Re-run a registered study against a snapshot of the knowledge state
    as it stood when the run started, and compare the result hashes.

    Verdicts: ``reproduced``; ``not_reproduced`` (same code and data, different
    result); ``code_changed`` / ``data_changed`` (the inputs are no longer the
    same, so the comparison would prove nothing and is not run)."""
    if store.negative is None:
        raise KnowledgeError("no experiment registry configured")
    exp = store.negative.experiment(experiment_id)
    if exp is None or exp["kind"] != EXPERIMENT_KIND:
        raise KnowledgeError(f"unknown study experiment {experiment_id}")
    params = exp["params"]
    item = params["item"]
    cfg = {
        "horizon": params["horizon"],
        "seed": exp["seed"],
        "datasets": params.get("program_datasets", []),
    }
    reasons: list[str] = []
    out: dict[str, Any] = {
        "experiment_id": experiment_id,
        "study": item["study"],
        "dataset": exp["dataset"],
        "original": exp["metrics"].get("result_hash"),
        "integrity": store.negative.verify_experiment(experiment_id),
    }
    if not out["integrity"]:
        reasons.append("the registered experiment row fails its content hash")
    current = store.negative._code_version
    if exp["code_version"] != current or params.get("versions") != engine_versions():
        verdict = "code_changed"
        reasons.append(f"code {exp['code_version']} -> {current}")
        out["replayed"] = None
    else:
        run = _Run(item=item, program_id=params["program_id"], cfg=cfg, started_at=time.time())
        scratch = snapshot(store, before=params["started_at"])
        try:
            _, ctx, extra = _prepare(item, cfg, scratch, load, others, run)
        except Exception as exc:  # noqa: BLE001 - reported, not raised
            run.data_hash = run.data_hash or f"unavailable: {type(exc).__name__}"
            ctx = extra = None
            prep_error = f"{type(exc).__name__}: {exc}"[:500]
        else:
            prep_error = None
        if prep_error is not None and not exp["dataset_hash"]:
            # The original run failed before its data was described; the
            # replay is compared on that failure.
            out["replayed"] = result_hash(None, prep_error)
            verdict = "reproduced" if out["replayed"] == out["original"] else "not_reproduced"
        elif run.data_hash != exp["dataset_hash"] or run.others_hash != params.get("others_hash"):
            verdict = "data_changed"
            reasons.append(prep_error or "the bars (or the comparison datasets) differ")
            out["replayed"] = None
        else:
            try:
                recs = STUDIES[item["study"]][0](ctx, scratch, extra)
                out["replayed"] = result_hash(recs)
            except Exception as exc:  # noqa: BLE001 - a failure can reproduce a failure
                out["replayed"] = result_hash(None, f"{type(exc).__name__}: {exc}"[:500])
            verdict = "reproduced" if out["replayed"] == out["original"] else "not_reproduced"
            if verdict == "not_reproduced":
                reasons.append("same code and data, different result")
    out["verdict"] = verdict
    out["reasons"] = reasons
    rec = store.negative.record_experiment(
        kind=REPRODUCTION_KIND,
        subject=f"reproduce:{experiment_id}",
        dataset=exp["dataset"],
        dataset_hash=exp["dataset_hash"],
        series=exp["series"],
        split=exp["split"],
        params={"of": experiment_id, "versions": engine_versions()},
        seed=exp["seed"],
        metrics={k: v for k, v in out.items() if k != "reasons"},
        verdict=verdict,
        reasons=reasons,
        agent="amqi_x",
    )
    out["reproduction_id"] = rec["id"]
    return out


def step(
    store: KnowledgeStore,
    program_id: str,
    load: Loader,
    *,
    max_seconds: float = 60.0,
    others: Callable[[dict[str, Any]], list[Bars]] | None = None,
) -> dict[str, Any]:
    """Run planned studies until ``max_seconds`` is spent. Resumable."""
    prog = store.program(program_id)
    if prog is None:
        raise KnowledgeError(f"unknown program {program_id}")
    if prog["status"] in ("completed", "cancelled", "paused", "failed"):
        return prog
    if prog["status"] == "queued":
        prog = store.update_program(program_id, status="running")
    started = time.time()
    results = dict(prog["results"])
    cursor = prog["cursor"]
    plan_ = prog["plan"]
    cfg = prog["config"]
    first = True
    # At least one study per call, then more while the time budget lasts.
    while cursor < len(plan_) and (first or time.time() - started < max_seconds):
        first = False
        item = plan_[cursor]
        t0 = time.time()
        run = _Run(item=item, program_id=program_id, cfg=cfg, started_at=t0)
        try:
            bars, ctx, extra = _prepare(item, cfg, store, load, others, run)
            recs = STUDIES[item["study"]][0](ctx, store, extra)
            summary = {
                "status": "done",
                "records": len(recs),
                "new": sum(1 for r in recs if r.get("created")),
                "grades": _count(r["evidence_grade"] for r in recs),
                "seconds": round(time.time() - t0, 2),
                "result_hash": result_hash(recs),
            }
            store.decide(
                kind="study",
                subject=f"{item['study']} on {item['dataset']}",
                decision="completed",
                reason=f"{summary['records']} records ({summary['new']} new)",
                scores=summary["grades"],
                program_id=program_id,
            )
        except Exception as exc:  # noqa: BLE001 - one study must not end the program
            error = f"{type(exc).__name__}: {exc}"[:500]
            summary = {
                "status": "failed",
                "error": error,
                "seconds": round(time.time() - t0, 2),
                "result_hash": result_hash(None, error),
            }
            store.decide(
                kind="study",
                subject=f"{item['study']} on {item['dataset']}",
                decision="failed",
                reason=summary["error"],
                program_id=program_id,
            )
        # Every run is registered, the failed ones too, so the trial count and
        # the reproduction check see the whole history.
        exp_id = register(store, run, summary)
        results[item["opportunity_id"]] = {
            **summary,
            "study": item["study"],
            "dataset": item["dataset"],
            "experiment_id": exp_id,
        }
        cursor += 1
        prog = store.update_program(program_id, cursor=cursor, results=results)
        # Pause and cancel are requested by flag and honoured between studies.
        if prog["cancel_requested"]:
            return store.update_program(program_id, status="cancelled")
        if prog["pause_requested"]:
            return store.update_program(program_id, status="paused", pause_requested=0)
        if prog["status"] != "running":
            return prog
    if cursor >= len(plan_):
        failed = [r for r in results.values() if r.get("status") == "failed"]
        prog = store.update_program(
            program_id, status="failed" if failed and len(failed) == len(results) else "completed"
        )
    return prog


def _count(items: Any) -> dict[str, int]:
    out: dict[str, int] = {}
    for x in items:
        out[x] = out.get(x, 0) + 1
    return out


def compare(store: KnowledgeStore) -> dict[str, Any]:
    """Library overview by kind and grade, plus the trial ledger."""
    return {
        "records": store.counts(),
        "lifecycle": store.lifecycle_summary(),
        "trials": store.trial_summary(),
    }
