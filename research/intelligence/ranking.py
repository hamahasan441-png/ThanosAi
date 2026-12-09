"""Research priority rankings.

Each list ranks what deserves research attention next, from stored records,
with every criterion's value, weight and a sentence explaining it. A high
rank is a research priority, never a trading opportunity, and no list sorts
by profit.
"""

from __future__ import annotations

import math
from typing import Any

from research.intelligence.validation import POSITIVE_ORDER

DISCLAIMER = "research priority, not a trading opportunity"

INSTRUMENT_WEIGHTS = {
    "data_quality": 0.15,
    "coverage": 0.10,
    "novelty": 0.15,
    "stability": 0.15,
    "regime_diversity": 0.10,
    "predictive_information": 0.10,
    "cross_market_relevance": 0.10,
    "uncertainty": 0.05,
    "cost": 0.05,
    "knowledge_gap": 0.05,
}
EXPLAIN = {
    "data_quality": "1 if the dataset passed the quality gate with no warnings, lower with each",
    "coverage": "years of data, capped at 5",
    "novelty": "share of discovered patterns not seen in another instrument's DNA",
    "stability": "share of evaluated patterns at out_of_sample_validated or above",
    "regime_diversity": "entropy of the regime distribution (more regimes, better tests)",
    "predictive_information": "share of hypotheses accepted",
    "cross_market_relevance": "confirmed relationships with other instruments (capped at 3)",
    "uncertainty": "share of hypotheses inconclusive: more to learn",
    "cost": "1 - median spread as a fraction of ATR (cheaper to verify economically)",
    "knowledge_gap": "1 if there is no profile or fewer than 5 tested hypotheses",
}


def _entropy(dist: dict[str, float]) -> float:
    ps = [p for p in dist.values() if p > 0]
    if len(ps) < 2:
        return 0.0
    return -sum(p * math.log(p) for p in ps) / math.log(len(ps))


def instrument_features(inst: str, store: Any, dataset_manifest: dict[str, Any] | None) -> dict:
    q = (dataset_manifest or {}).get("quality", {})
    warnings = sum(1 for i in q.get("issues", []) if i.get("severity") == "warning")
    accepted = (dataset_manifest or {}).get("accepted", False)
    span = 0.0
    if dataset_manifest and dataset_manifest.get("start") and dataset_manifest.get("end"):
        span = (dataset_manifest["end"] - dataset_manifest["start"]) / 31_557_600
    evals = store.pattern_evaluations(instrument=inst, limit=500)
    keys = {e["dna"]["pattern_key"] for e in evals}
    others = {
        e["dna"]["pattern_key"]
        for e in store.pattern_evaluations(limit=2000)
        if e["instrument"] != inst
    }
    hyps = store.hypotheses(instrument=inst)
    outcomes = [h["latest_outcome"] for h in hyps if h["latest_outcome"] != "untested"]
    rels = [
        r
        for r in store.relationships(instrument=inst, latest=True)
        if r["relationship"] != "no_relationship_detected"
    ]
    profiles = store.profiles(instrument=inst, limit=1)
    regime_dist = {}
    spread_atr = None
    if profiles:
        env = profiles[0].get("regimes", {}).get("environment", {})
        regime_dist = {k: float(v) for k, v in env.items()}
        spread_atr = profiles[0].get("spread", {}).get("median_atr_fraction")
    return {
        "data_quality": (1.0 / (1 + warnings)) if accepted else 0.0,
        "coverage": min(span, 5.0) / 5.0,
        "novelty": len(keys - others) / len(keys) if keys else 0.0,
        "stability": (
            sum(POSITIVE_ORDER.get(e["evidence_level"], -1) >= 3 for e in evals) / len(evals)
            if evals
            else 0.0
        ),
        "regime_diversity": _entropy(regime_dist),
        "predictive_information": outcomes.count("accepted") / len(outcomes) if outcomes else 0.0,
        "cross_market_relevance": min(len(rels), 3) / 3,
        "uncertainty": outcomes.count("inconclusive") / len(outcomes) if outcomes else 0.0,
        "cost": max(0.0, 1 - spread_atr) if spread_atr is not None else 0.5,
        "knowledge_gap": 1.0 if (not profiles or len(outcomes) < 5) else 0.0,
    }


def _score(feats: dict[str, float], weights: dict[str, float]) -> tuple[float, list[dict]]:
    parts = [
        {
            "criterion": k,
            "value": round(float(feats.get(k, 0.0)), 4),
            "weight": w,
            "contribution": round(float(feats.get(k, 0.0)) * w, 4),
            "explanation": EXPLAIN.get(k, ""),
        }
        for k, w in weights.items()
    ]
    return round(sum(p["contribution"] for p in parts), 4), parts


def rankings(store: Any, manifests: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Seven lists. ``manifests`` maps instrument -> its newest dataset manifest."""
    inst_rows = []
    for inst, man in manifests.items():
        s, parts = _score(instrument_features(inst, store, man), INSTRUMENT_WEIGHTS)
        inst_rows.append({"instrument": inst, "score": s, "criteria": parts})
    inst_rows.sort(key=lambda r: -r["score"])

    evals = store.pattern_evaluations(limit=2000)
    latest: dict[str, dict[str, Any]] = {}
    for e in evals:
        latest.setdefault(e["dna"]["pattern_key"], e)
    pats = list(latest.values())

    def pat_row(e: dict[str, Any], score: float, why: str) -> dict[str, Any]:
        return {
            "pattern_key": e["dna"]["pattern_key"],
            "name": e["dna"]["name"],
            "instrument": e["instrument"],
            "timeframe": e["timeframe"],
            "evidence_level": e["evidence_level"],
            "series": e.get("series"),
            "score": round(score, 4),
            "why": why,
        }

    stable = []
    for e in pats:
        lvl = POSITIVE_ORDER.get(e["evidence_level"], -1)
        wf = e["evidence"].get("walk_forward", {}).get("same_sign_share") or 0.0
        if lvl >= 3:
            stable.append(pat_row(e, lvl + wf, f"level {e['evidence_level']}, WF share {wf:.2f}"))
    stable.sort(key=lambda r: -r["score"])

    counts: dict[str, int] = {}
    for e in evals:
        counts[e["dna"]["pattern_key"]] = counts.get(e["dna"]["pattern_key"], 0) + 1
    novel = [
        pat_row(
            e,
            1 / counts[e["dna"]["pattern_key"]],
            f"evaluated {counts[e['dna']['pattern_key']]} time(s); seen on "
            f"{e['instrument']} only so far",
        )
        for e in pats
        if POSITIVE_ORDER.get(e["evidence_level"], -1) >= 1
    ]
    novel.sort(key=lambda r: -r["score"])

    regime_sensitive = []
    for e in pats:
        dist = e.get("regime_distribution") or {}
        means = [
            v["mean_outcome_atr"]
            for v in dist.values()
            if v.get("mean_outcome_atr") is not None and v.get("n", 0) >= 20
        ]
        if len(means) >= 2:
            spread = max(means) - min(means)
            regime_sensitive.append(
                pat_row(e, spread, f"outcome differs by {spread:.3f} ATR across regimes")
            )
    regime_sensitive.sort(key=lambda r: -r["score"])

    rels = []
    for r in store.relationships(limit=500, latest=True):
        if r["relationship"] == "no_relationship_detected":
            continue
        corr = r.get("correlation", {}).get("r") or 0.0
        stab = r.get("rolling", {}).get("sign_stability") or 0.0
        rels.append(
            {
                "pair": f"{r['a']}/{r['b']}",
                "timeframe": r["timeframe"],
                "relationship": r["relationship"],
                "score": round(
                    abs(corr) * stab + (0.5 if r["relationship"] == "predictive_lead_lag" else 0.0),
                    4,
                ),
                "why": f"|r|={abs(corr):.2f}, sign stability {stab:.2f}; not causal",
            }
        )
    rels.sort(key=lambda r: -r["score"])

    needing = []
    for h in store.hypotheses():
        if h["latest_outcome"] in ("inconclusive", "requires_more_data"):
            m = h["tests"][0]["measurement"]["train"] if h["tests"] else {}
            needing.append(
                {
                    "hypothesis_id": h["hypothesis_id"],
                    "statement": h["statement"],
                    "instrument": h["instrument"],
                    "outcome": h["latest_outcome"],
                    "score": round(1 - (m.get("q") or 1.0), 4),
                    "why": f"q={m.get('q')}; groups {m.get('n_a')}/{m.get('n_b')}: more data "
                    "could settle it",
                }
            )
    needing.sort(key=lambda r: -r["score"])

    dead = [
        {
            "fingerprint": n["fingerprint"],
            "hypothesis": n["hypothesis"],
            "instrument": n["instrument"],
            "reason": n["failure_reason"],
            "score": 0.0,
            "why": "rejected; do not retest without a recorded reason",
        }
        for n in store.search_negative(limit=200)
    ]

    def wrap(rows: list[dict[str, Any]], criteria: str) -> dict[str, Any]:
        return {"criteria": criteria, "disclaimer": DISCLAIMER, "items": rows[:50]}

    return {
        "instruments_to_research": wrap(inst_rows, "weighted criteria listed per item"),
        "most_stable_patterns": wrap(
            stable, "evidence level >= out_of_sample_validated, then walk-forward share"
        ),
        "least_explored_patterns": wrap(novel, "patterns above experimental, fewest evaluations"),
        "regime_sensitive_patterns": wrap(
            regime_sensitive, "spread of mean outcome across regimes (>= 20 events each)"
        ),
        "cross_market_relationships": wrap(rels, "|correlation| x sign stability; lead-lag bonus"),
        "hypotheses_needing_data": wrap(needing, "inconclusive or underpowered, ordered by 1 - q"),
        "dead_ends": wrap(dead, "negative knowledge: what not to retest"),
    }
