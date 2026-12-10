"""From a human idea to candidate hypotheses and a research proposal (M12).

Deterministic and explicit. ``interpret`` reads the user's fields and
reports what it could and could not pin down; every gap becomes a
clarification question instead of a silent default. ``candidates`` proposes
testable variants in ten categories, each saying why it is worth testing,
what would support or falsify it, the alternatives, the data and the tests,
and which existing Infinity question kind (M1-M10) can test it, or that none
can. ``formalize`` produces the existing ``Hypothesis`` contract (level 1)
only when every clarification the candidate needs has an answer; it keeps
the idea id, the exact user wording and the transformation history.
``proposal`` turns a formalized hypothesis into a research proposal that a
person must approve before anything runs.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from research.amqi_x.knowledge import KnowledgeStore
from research.infinity import hypothesis as hy
from research.infinity.ideas import CODE, SOURCE, IdeaError, IdeaLab

CATEGORIES = (
    "directional",
    "magnitude",
    "volatility",
    "regime",
    "cross_asset",
    "lead_lag",
    "liquidity",
    "session",
    "nonlinear",
    "structural_break",
)
# The engine's state variables and targets (research/infinity/engine.py state()).
STATE_VARIABLES = ("close", "range", "atr14", "volume", "vol20", "logret", "absret", "rv20",
                   "er20")
TARGETS = {"next_ret": "log return of bar t+1", "next_absret": "absolute log return of bar t+1",
           "next_range": "range of bar t+1 over close of t"}
TIMEFRAMES = ("M1", "M5", "M15", "M30", "H1", "H4", "D1", "W1")
_SYNONYMS = {
    "volume": "volume", "volumes": "volume", "return": "logret", "returns": "logret",
    "volatility": "rv20", "volatile": "rv20", "range": "range", "ranges": "range",
    "atr": "atr14", "trend": "er20", "efficiency": "er20", "gap": "anomaly.gap_z",
    "gaps": "anomaly.gap_z", "spike": "anomaly.abs_ret_z", "spikes": "anomaly.abs_ret_z",
    "regime": "regime.vol", "regimes": "regime.vol",
}
_UP = ("rise", "rises", "up", "higher", "increase", "increases", "positive", "bullish", "rally")
_DOWN = ("fall", "falls", "down", "lower", "decrease", "decreases", "negative", "bearish", "drop")
_MAG = ("larger", "bigger", "big", "large", "magnitude", "absolute", "volatility", "volatile",
        "range", "move", "moves", "swing")
_CAUSAL = ("causes", "cause", "caused", "drives", "driven", "because", "leads to", "results in")
_VAGUE = ("often", "sometimes", "usually", "tends", "significant", "big", "strong", "some")
_SESSION = ("session", "open", "close", "london", "new york", "asia", "tokyo", "weekend",
            "monday", "friday", "hour", "overnight")
_LIQ = ("liquidity", "spread", "order book", "depth", "slippage", "bid", "ask")
_BREAK = ("break", "structural", "since", "after 20", "before 20", "changed", "regime shift")
_NONLIN = ("nonlinear", "non-linear", "threshold", "only when", "extreme", "squared", "convex")


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z][a-z0-9_.]*", text.lower())


def _has(text: str, terms: tuple[str, ...]) -> list[str]:
    low = f" {text.lower()} "
    return [t for t in terms if f" {t} " in low or (" " in t and t in low)]


def _direction(text: str, terms: tuple[str, ...]) -> list[str]:
    """Direction words about the outcome. "higher volume" describes the
    predictor, so a direction word followed by a non-return variable is skipped."""
    words = _words(text)
    out = []
    for i, w in enumerate(words):
        if w not in terms:
            continue
        nxt = words[i + 1] if i + 1 < len(words) else ""
        var = _SYNONYMS.get(nxt) or (nxt if nxt in STATE_VARIABLES else None)
        if var is not None and var != "logret":
            continue
        out.append(w)
    return sorted(set(out))


def _uid(*parts: Any) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()[:16]


# ------------------------------------------------------------ interpret
def interpret(fields: dict[str, Any], *, datasets: list[dict[str, Any]] | None = None,
              other_instruments: list[str] | None = None) -> dict[str, Any]:
    text = " ".join(
        str(fields.get(k, "")) for k in ("title", "description", "expected_relationship",
                                         "feature", "expression")
    )
    words = _words(text)
    variables = sorted({_SYNONYMS[w] for w in words if w in _SYNONYMS}
                       | {w for w in words if w in STATE_VARIABLES},
                       key=lambda v: (v not in STATE_VARIABLES, v))
    up, down, mag = _direction(text, _UP), _direction(text, _DOWN), _has(text, _MAG)
    direction = "up" if up and not down else "down" if down and not up else (
        "ambiguous" if up and down else None)
    tf = (fields.get("timeframe") or "").strip().upper() or None
    if tf is None:
        found = [w.upper() for w in words if w.upper() in TIMEFRAMES]
        tf = found[0] if found else None
    market = (fields.get("market") or "").strip().upper() or None
    horizon = None
    m = re.search(r"(next|following|within)\s+(\d+)?\s*(bar|bars|candle|candles|hour|hours|"
                  r"day|days)", text.lower())
    if m:
        horizon = {"bars": int(m.group(2) or 1), "phrase": m.group(0)}
    others = sorted({i.upper() for i in (other_instruments or [])
                     if i and i.upper() != (market or "") and i.lower() in text.lower()})
    flags = {
        "causal_language": _has(text, _CAUSAL),
        "vague_terms": _has(text, _VAGUE),
        "session_terms": _has(text, _SESSION),
        "liquidity_terms": _has(text, _LIQ),
        "structural_break_terms": _has(text, _BREAK),
        "nonlinear_terms": _has(text, _NONLIN),
        "magnitude_terms": mag,
    }
    avail = [d for d in (datasets or []) if d.get("accepted", True)]
    matching = [d for d in avail
                if (not market or str(d.get("instrument", "")).upper() == market)
                and (not tf or str(d.get("timeframe", "")).upper() == tf)]
    questions: list[dict[str, str]] = []

    def ask(qid: str, field: str, question: str) -> None:
        questions.append({"id": qid, "field": field, "question": question})

    if not market:
        ask("market", "market", "Which market or instrument is this about?")
    if not tf:
        ask("timeframe", "timeframe", "Which bar timeframe (for example H1 or D1)?")
    if not variables:
        ask("variable", "feature", "Which measurable quantity is the cause or predictor "
            "(for example volume, absolute return, range)?")
    if direction == "ambiguous":
        ask("direction", "expected_relationship",
            "The text says both up and down. Which direction, or is it magnitude only?")
    if direction is None and not mag:
        ask("effect", "expected_relationship",
            "What should change: the direction of the next return, or its size?")
    if horizon is None:
        ask("horizon", "expected_relationship",
            "Over what horizon (for example the next bar, the next 4 bars)?")
    if flags["vague_terms"]:
        ask("magnitude", "expected_relationship",
            f"Terms like {flags['vague_terms']} are vague. What size of effect matters?")
    if market and tf and not matching:
        ask("data", "data_preference",
            f"No accepted dataset for {market} {tf} is stored. Which dataset should be used?")
    return {
        "source": "deterministic",
        "variables": variables,
        "direction": direction,
        "magnitude_only": bool(mag) and direction is None,
        "market": market,
        "timeframe": tf,
        "horizon": horizon,
        "other_instruments": others,
        "flags": flags,
        "datasets": [f"{d['dataset_id']}@{d['version']}" for d in matching],
        "clarifications": questions,
        "note": "a deterministic reading of the user's words; it adds no facts",
    }


# ----------------------------------------------------------- candidates
def _engine_kind(cat: str) -> tuple[str | None, str]:
    return {
        "directional": ("information", "MI/TE scan of the state against next_ret; M9 sign stage "
                        "decides direction"),
        "magnitude": ("information", "MI/TE scan against next_absret and next_range"),
        "volatility": ("dynamics", "sparse regression on the range dynamics"),
        "regime": ("regime", "M10 regime-conditional information test"),
        "cross_asset": ("cross_asset", "M10 cross-asset test with the beyond-own-state gate"),
        "lead_lag": ("cross_asset", "M10 cross-asset lag scan (B at t, A at t+1)"),
        "anomaly": ("anomaly", "M10 anomaly-score information test"),
        "nonlinear": ("equation", "symbolic regression (GP) with its null runs"),
        "liquidity": (None, "needs order-book or spread data the platform does not store"),
        "session": (None, "no session-conditioned question kind exists yet"),
        "structural_break": (None, "no change-point question kind exists in the cycle; M10 "
                             "regime CUSUM is a feature, not a break test"),
    }[cat]


def candidates(fields: dict[str, Any], interp: dict[str, Any]) -> list[dict[str, Any]]:
    wording = fields.get("expected_relationship") or fields.get("description", "")
    src = interp["variables"][0] if interp["variables"] else None
    open_qs = [q["id"] for q in interp["clarifications"]]
    flags = interp["flags"]
    want: list[str] = []
    if interp["direction"] in ("up", "down"):
        want.append("directional")
    if interp["magnitude_only"] or flags["magnitude_terms"]:
        want += ["magnitude", "volatility"]
    if interp["other_instruments"]:
        want += ["cross_asset", "lead_lag"]
    if flags["nonlinear_terms"]:
        want.append("nonlinear")
    if flags["session_terms"]:
        want.append("session")
    if flags["liquidity_terms"]:
        want.append("liquidity")
    if flags["structural_break_terms"]:
        want.append("structural_break")
    want.append("regime")  # every relation can be regime dependent
    if not interp["direction"] and not interp["magnitude_only"]:
        want = ["directional", "magnitude", *want]
    out = []
    for cat in dict.fromkeys(want):
        kind, how = _engine_kind(cat)
        needs = list(open_qs)
        if cat in ("cross_asset", "lead_lag") and not interp["other_instruments"]:
            needs.append("other_instrument")
        target = "next_ret" if cat == "directional" else (
            "next_range" if cat == "volatility" else "next_absret")
        stmt = {
            "directional": f"{src or '<variable>'} at bar t carries information about the "
                           f"sign of the next return of {interp['market'] or '<market>'}",
            "magnitude": f"{src or '<variable>'} at bar t carries information about the size "
                         "of the next bar's move (not its direction)",
            "volatility": f"the next bar's range depends on {src or '<variable>'} at bar t "
                          "beyond its own persistence",
            "regime": f"the relation of {src or '<variable>'} to the next bar differs between "
                      "volatility regimes",
            "cross_asset": f"{', '.join(interp['other_instruments']) or '<other market>'} at "
                           "bar t adds information about the next bar beyond the market's own "
                           "state",
            "lead_lag": f"{', '.join(interp['other_instruments']) or '<other market>'} moves "
                        "before the market by at least one bar",
            "liquidity": "liquidity conditions at bar t change the next bar's behaviour",
            "session": "the relation holds only in particular trading sessions",
            "nonlinear": f"the relation of {src or '<variable>'} to the next bar is nonlinear "
                         "(a threshold or curvature)",
            "structural_break": "the relation changed at an identifiable point in time",
        }[cat]
        out.append({
            "candidate_key": _uid(cat, stmt, wording),
            "category": cat,
            "statement": stmt,
            "user_wording": wording,
            "source_variable": src,
            "target": target,
            "why_worth_testing": f"follows the user's stated relationship as a {cat} question",
            "supports": "a permutation p-value below the BH threshold that replicates on "
                        "another dataset and survives M9",
            "falsifies": "no information above the shift/permutation null, or a sign or effect "
                         "that reverses out of sample",
            "alternatives": _alternatives(cat),
            "data_needed": {"market": interp["market"], "timeframe": interp["timeframe"],
                            "datasets": interp["datasets"],
                            "other_instruments": interp["other_instruments"]},
            "tests": how,
            "engine_kind": kind,
            "testable_now": kind is not None and not needs,
            "not_testable_reason": None if kind else how,
            "clarifications_needed": needs,
            "evidence_level": {"level": 0, "name": "untested_idea"},
        })
    return out


def _alternatives(cat: str) -> list[str]:
    common = ["volatility clustering explains the association",
              "a data artefact (gaps, stale bars, timestamp misalignment)"]
    extra = {
        "directional": ["bid-ask bounce or microstructure noise at short timeframes"],
        "cross_asset": ["a common shock moving both markets in the same bar"],
        "lead_lag": ["different bar-close timestamps across venues"],
        "regime": ["the regime label is itself a function of the target"],
        "session": ["calendar effects that differ by year"],
        "liquidity": ["volume proxies volatility"],
        "structural_break": ["data-vendor changes at the break date"],
        "nonlinear": ["a few outliers produce the curvature"],
    }
    return extra.get(cat, []) + common


# ------------------------------------------------------------ formalize
def formalize(idea: dict[str, Any], candidate: dict[str, Any], answers: dict[str, str],
              *, datasets: list[str], actor: str) -> hy.Hypothesis:
    missing = [q for q in candidate["clarifications_needed"] if not str(answers.get(q, ""))
               .strip()]
    if missing:
        raise IdeaError(
            f"ambiguity is not turned into precision silently: answer {missing} first",
            "clarification_required",
        )
    if candidate["engine_kind"] is None:
        raise IdeaError(f"the {candidate['category']} candidate cannot be tested by the current "
                        f"engine: {candidate['not_testable_reason']}", "not_testable")
    if not datasets:
        raise IdeaError("a formalized hypothesis needs at least one stored dataset",
                        "clarification_required")
    src = candidate["source_variable"] or answers.get("variable", "")
    target = candidate["target"]
    history = [
        {"step": 1, "by": idea["created_by"], "kind": "user_wording",
         "text": candidate["user_wording"]},
        {"step": 2, "by": "agent:infinity.hypothesis_architect", "kind": "candidate",
         "text": candidate["statement"], "category": candidate["category"]},
        {"step": 3, "by": actor, "kind": "clarifications", "answers": answers},
    ]
    effect = ("direction to be decided by the M9 sign stage" if candidate["category"] ==
              "directional" else "magnitude only; no direction is claimed")
    return hy.Hypothesis(
        question=candidate["statement"],
        null_hypothesis=f"{src} at bar t carries no information about {target} beyond the "
                        "shift/permutation null",
        alternative_hypothesis=candidate["statement"],
        specification={
            "idea_id": idea["idea_id"], "idea_version": idea["version"],
            "candidate_key": candidate["candidate_key"], "category": candidate["category"],
            "user_wording": candidate["user_wording"], "transformation_history": history,
            "source": src, "target": target, "engine_kind": candidate["engine_kind"],
            "other_instruments": candidate["data_needed"]["other_instruments"],
        },
        assumptions=list(idea["fields"].get("assumptions") or []) or [
            "bars are UTC, aligned at bar open, with no forward-filled gaps"],
        data_requirements={"datasets": datasets, "timeframe": idea["fields"].get("timeframe")
                           or candidate["data_needed"]["timeframe"], "min_rows": 2000},
        features={src: "engine state variable or derived feature"},
        targets={target: TARGETS.get(target, target)},
        expected_effect=effect,
        timeframe=str(candidate["data_needed"]["timeframe"] or answers.get("timeframe", "")),
        experiment_design={"engine_kind": candidate["engine_kind"],
                           "split": "discovery before the registered holdout; M9 verification "
                                    "afterwards", "replication": "other stored datasets"},
        statistical_methods=["permutation / shift null", "Benjamini-Hochberg across the cycle",
                             "M9 sign, sensitivity, purged CV and holdout stages"],
        multiple_testing={"method": "BH", "family": "the whole discovery cycle"},
        rejection_conditions=[candidate["falsifies"]],
        reproducibility={"seed": 0, "datasets": datasets, "code": CODE},
    )


# ------------------------------------------------------------- proposal
def proposal(idea: dict[str, Any], hyp_record: dict[str, Any], *,
             dataset_rows: dict[str, dict[str, Any]], holdouts: list[dict[str, Any]],
             cycle_seconds: float, max_questions: int, cross_sources: list[str],
             provider_cost_usd: float | None) -> dict[str, Any]:
    h = hyp_record["payload"]["hypothesis"]
    spec = h["specification"]
    ds = h["data_requirements"]["datasets"]
    rows = {d: dataset_rows.get(d, {}).get("rows") for d in ds}
    ho = []
    for d in ds:
        meta = dataset_rows.get(d, {})
        match = [x for x in holdouts
                 if x["instrument"] == meta.get("instrument") and x["timeframe"] ==
                 meta.get("timeframe") and x["status"] == "active"]
        ho.append({"dataset": d, "holdout_id": match[0]["record_id"] if match else None,
                   "budget_left": match[0]["budget_left"] if match else None,
                   "note": "discovery stops before it; agents never read it" if match else
                   "no registered holdout: register one before M9 verification"})
    kind = spec["engine_kind"]
    kinds = ["information"] if kind == "information" else [kind]
    return {
        "research_question": h["question"],
        "rationale": f"tests the user's idea '{spec['user_wording'][:300]}' as a "
                     f"{spec['category']} question",
        "mathematical_definition": {"null": h["null_hypothesis"],
                                    "alternative": h["alternative_hypothesis"],
                                    "source": spec["source"], "target": spec["target"]},
        "candidate_features": list(h["features"]),
        "dataset_requirements": h["data_requirements"],
        "sample_size": {"rows": rows, "minimum": 2000,
                        "adequate": all(r is not None and r >= 2000 for r in rows.values())},
        "protocol": {"train": "rows before the registered holdout (discovery)",
                     "validation": "replication on other datasets + M9 purged CV",
                     "holdout": ho},
        "statistical_tests": h["statistical_methods"],
        "placebos": ["shifted source series", "shuffled regime labels (regime kind)"],
        "negative_controls": ["planted-null calibration scenarios (M9/M10)"],
        "confounder_checks": ["the market's own state (cross-asset beyond-own gate)",
                              "volatility clustering"],
        "alternative_explanations": _alternatives(spec["category"]),
        "computational_budget": {"cycle_seconds": cycle_seconds, "max_questions": max_questions},
        "provider_cost_usd": provider_cost_usd,
        "provider_cost": "known" if provider_cost_usd is not None else "unknown",
        "limitations": [
            "a cycle finds candidates; only M9 verification can change an evidence level",
            "agent and provider opinions are not evidence",
        ],
        "launch": {"workflow": "infinity.cycle", "datasets": ds, "kinds": kinds,
                   "cross_sources": cross_sources, "max_questions": max_questions, "seed": 0},
        "requires_human_approval": True,
        "status": "awaiting_approval",
    }


# --------------------------------------------------------- persistence
class HypothesisStudio:
    """Stores interpretations, candidates, formalized hypotheses and proposals."""

    def __init__(self, store: KnowledgeStore) -> None:
        self.store = store
        self.lab = IdeaLab(store)

    def _add(self, kind: str, idea: dict[str, Any], config: dict[str, Any], title: str,
             payload: dict[str, Any], parents: list[tuple[str, str]],
             evidence: str = "not_graded") -> dict[str, Any]:
        return self.store.add(
            kind=kind, source=SOURCE, dataset=f"idea:{idea['idea_id']}",
            instrument=str(idea["fields"].get("market") or "")[:64], timeframe="",
            series="idea", data_end=0, code_version=CODE,
            config={"idea_id": idea["idea_id"], **config}, evidence_grade=evidence,
            confidence={}, limitations=["derived from an untested idea; not evidence"],
            title=title, payload={"epistemic": "hypothesis", "idea_id": idea["idea_id"],
                                  **payload}, parents=parents,
        )

    def add_interpretation(self, idea: dict[str, Any], interp: dict[str, Any], *,
                           by: str, provider: dict[str, Any] | None = None) -> dict[str, Any]:
        return self._add(
            "idea_interpretation", idea,
            {"v": idea["version"], "by": by, "h": _uid(interp, provider)},
            f"interpretation of {idea['title']}"[:300],
            {"version": idea["version"], "interpretation": interp, "by": by,
             "provider": provider, "separate_from_user_text": True},
            [(idea["latest_record_id"], "derived_from")],
        )

    def add_candidates(self, idea: dict[str, Any], cands: list[dict[str, Any]],
                       interp_record: str) -> list[dict[str, Any]]:
        out = []
        for c in cands:
            r = self._add("hypothesis_candidate", idea,
                          {"v": idea["version"], "key": c["candidate_key"]},
                          f"{c['category']}: {c['statement']}"[:300],
                          {"version": idea["version"], "candidate": c},
                          [(interp_record, "generated_from")])
            out.append({"record_id": r["record_id"], **c})
        return out

    def store_hypothesis(self, idea: dict[str, Any], cand_record: str,
                         h: hy.Hypothesis) -> dict[str, Any]:
        h.check()
        return self.store.add(
            kind="hypothesis", source=SOURCE, dataset=f"idea:{idea['idea_id']}",
            instrument=str(idea["fields"].get("market") or "")[:64], timeframe=h.timeframe[:8],
            series="idea", data_end=0, code_version=CODE,
            config={"hypothesis": h.id, "idea_id": idea["idea_id"], "candidate": cand_record},
            evidence_grade="not_graded", confidence={},
            limitations=["a formalized hypothesis (level 1); untested"],
            title=h.question[:300],
            payload={"epistemic": "hypothesis", "idea_id": idea["idea_id"],
                     "hypothesis": h.as_dict()},
            parents=[(cand_record, "derived_from"), (idea["latest_record_id"], "derived_from")],
        )

    def store_proposal(self, idea: dict[str, Any], hyp_record: str,
                       body: dict[str, Any]) -> dict[str, Any]:
        return self._add("research_proposal", idea, {"h": hyp_record, "b": _uid(body)},
                         f"proposal: {body['research_question']}"[:300], {"proposal": body},
                         [(hyp_record, "tests")])

    def of_kind(self, idea_id: str, kind: str) -> list[dict[str, Any]]:
        return self.lab.records(idea_id, kind)


def suggest_from_graph(store: KnowledgeStore, limit: int = 5) -> list[dict[str, Any]]:
    """AI-suggested ideas from contradictions, rejected or inconclusive records
    and untested gaps. Each states its sources, reason, an AI-estimate
    confidence label, what is unknown and a test. They are ideas, never
    findings."""
    out: list[dict[str, Any]] = []
    for c in store.records(kind="contradiction", limit=50):
        if c["source"] == SOURCE:
            continue
        out.append({
            "fields": {"title": f"Resolve contradiction: {c['title']}"[:200],
                       "description": "Two stored claims disagree. Which conditions (regime, "
                       "period, dataset) explain the disagreement?",
                       "market": c["instrument"] or "", "timeframe": c["timeframe"] or ""},
            "origin_detail": {"source_records": [c["record_id"]],
                              "reason": "an unresolved contradiction in the knowledge graph",
                              "confidence_label": "ai_estimate_low",
                              "unknowns": ["whether the disagreement is a data artefact"],
                              "test": "regime-conditional re-test of both claims (M10 regime)",
                              "generator": "deterministic:graph.contradictions"},
        })
    for r in store.records(kind="information_relation", limit=200):
        if r["evidence_grade"] not in ("inconclusive", "requires_more_data"):
            continue
        out.append({
            "fields": {"title": f"Re-test with more data: {r['title']}"[:200],
                       "description": "An earlier relation was inconclusive. Would a longer or "
                       "different dataset settle it?",
                       "market": r["instrument"] or "", "timeframe": r["timeframe"] or ""},
            "origin_detail": {"source_records": [r["record_id"]],
                              "reason": f"stored as {r['evidence_grade']}",
                              "confidence_label": "ai_estimate_low",
                              "unknowns": ["whether more data changes the conclusion"],
                              "test": "a discovery cycle on another stored dataset",
                              "generator": "deterministic:graph.negative_knowledge"},
        })
    seen: set[str] = set()
    uniq = []
    for s in out:
        k = s["fields"]["title"]
        if k not in seen:
            seen.add(k)
            uniq.append(s)
    return uniq[:limit]
