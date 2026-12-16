"""Structured market reasoning (master intelligence prompt, section 4).

For an observation the engine produces the eleven required sections, in
order:

observation, context, question, hypotheses, evidence, counter_evidence,
causal_limitations, probability, invalidation, decision, monitoring.

Rules kept in code:

* The engine never emits BUY, SELL or HOLD. ``decision`` is a research-state
  conclusion (``observe_only``, ``hypothesis_open``, ``hypothesis_supported``,
  ``hypothesis_rejected`` or ``insufficient_evidence``) and its
  ``trading_instruction`` is always false.
* Questions come from the observation (its name, features, context and
  missing data), never from a random list.
* No probability is invented. ``probability`` stays ``not_calibrated`` unless
  a prior and recorded likelihood ratios with sources are supplied; the
  posterior is then a pure Bayes-factor product and depends on the validity
  of those inputs.
* Evidence known after the analysis cut is excluded and listed, so later
  information cannot leak into an earlier conclusion.
* A ``supported`` or ``rejected`` hypothesis needs a ``validation_ref``. The
  engine does not certify statistical support by itself.
* Synthetic series are not market evidence: they cannot carry a supported
  decision. Claims stop at association; institutional order flow and
  fundamentals are listed as unavailable unless the data was supplied.

``analyze`` is pure and deterministic (given the same inputs and
``created_at``), so a reasoning record can be hashed and replayed.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from typing import Any

from research.knowledge import catalog as kc
from research.knowledge.catalog import DATA_SOURCES

SCHEMA = "thanos.reasoning.v1"
REQUIRED_SECTIONS = (
    "observation",
    "context",
    "question",
    "hypotheses",
    "evidence",
    "counter_evidence",
    "causal_limitations",
    "probability",
    "invalidation",
    "decision",
    "monitoring",
)
SERIES = ("historical", "live", "synthetic", "unknown")
SERIES_LABELS = {
    "historical": "historical observation",
    "live": "live observation",
    "synthetic": "synthetic observation (not market evidence)",
    "unknown": "unlabelled observation (data status unknown)",
}
HYPOTHESIS_STATUSES = ("untested", "supported", "rejected", "inconclusive")
EPISTEMIC = ("hypothesis", "assumption", "association", "causal_candidate")
EVIDENCE_STANCES = ("supports", "refutes", "neutral")
EVIDENCE_QUALITY = ("high", "moderate", "low", "unverified")
DECISIONS = (
    "observe_only",
    "hypothesis_open",
    "hypothesis_supported",
    "hypothesis_rejected",
    "insufficient_evidence",
)
DECISION_TEXT = {
    "observe_only": "Observe only. No testable hypothesis is attached to this observation.",
    "hypothesis_open": (
        "Keep the hypothesis open. The current evidence does not justify a conclusion."
    ),
    "hypothesis_supported": (
        "The hypothesis has a recorded validation reference within the stated scope. "
        "This is not a profitability claim and not a trade."
    ),
    "hypothesis_rejected": (
        "Reject the tested hypotheses. Record the failure and its reasons as negative knowledge."
    ),
    "insufficient_evidence": "No conclusion yet. Record evidence before drawing one.",
}
OBS_FIELDS = (
    "id",
    "name",
    "kind",
    "instrument",
    "timeframe",
    "time",
    "known_at",
    "series",
    "direction",
    "price",
    "summary",
    "features",
    "context",
    "data_available",
    "data_missing",
    "invalidation",
    "strategy",
    "previous",
    "source",
    "timeframes",
)
EVIDENCE_FIELDS = (
    "id",
    "claim",
    "source",
    "known_at",
    "stance",
    "quality",
    "quality_basis",
    "metric",
    "value",
    "hypothesis_id",
)
HYPOTHESIS_FIELDS = (
    "id",
    "statement",
    "mechanism",
    "status",
    "validation_ref",
    "invalidation",
    "epistemic_status",
    "catalog_ref",
    "data_required",
    "source",
)
PAYLOAD_FIELDS = ("observation", "context", "evidence", "hypotheses", "probability", "as_of")


class ReasoningError(ValueError):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def _number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ReasoningError("invalid_input", f"{name} must be a number")
    out = float(value)
    if not math.isfinite(out):
        raise ReasoningError("invalid_input", f"{name} must be finite")
    return out


def _text(value: Any, name: str, *, limit: int = 20_000) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ReasoningError("invalid_input", f"{name} must be a non-empty string")
    out = value.strip()
    if len(out) > limit:
        raise ReasoningError("invalid_input", f"{name} is longer than {limit} characters")
    return out


def _scalar(value: Any, name: str) -> Any:
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, (int, float)):
        return _number(value, name)
    raise ReasoningError(
        "invalid_input", f"{name} must be a number, string, boolean or null"
    )


def _source_list(raw: Any, name: str, *, default: list[str] | None = None) -> list[str]:
    if raw is None:
        return list(default or [])
    if not isinstance(raw, list) or any(not isinstance(s, str) for s in raw):
        raise ReasoningError("invalid_input", f"{name} must be a list of data sources")
    unknown = [s for s in raw if s not in DATA_SOURCES]
    if unknown:
        raise ReasoningError("invalid_input", f"{name} has unknown sources {unknown}")
    return list(dict.fromkeys(raw))


def normalize_observation(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ReasoningError("invalid_observation", "an observation must be an object")
    unknown = set(raw) - set(OBS_FIELDS)
    if unknown:
        raise ReasoningError("invalid_observation", f"unknown fields: {sorted(unknown)}")
    for field in ("name", "instrument", "timeframe", "time", "known_at"):
        if raw.get(field) is None:
            raise ReasoningError("invalid_observation", f"{field} is required")
    t = _number(raw["time"], "time")
    known = _number(raw["known_at"], "known_at")
    if known < t:
        raise ReasoningError(
            "invalid_observation", "known_at cannot be earlier than the observation time"
        )
    series = str(raw.get("series") or "unknown").lower()
    if series not in SERIES:
        raise ReasoningError("invalid_observation", f"series must be one of {list(SERIES)}")
    features: dict[str, Any] = {}
    if raw.get("features") is not None:
        if not isinstance(raw["features"], dict):
            raise ReasoningError("invalid_observation", "features must be an object")
        for key, value in raw["features"].items():
            if not isinstance(key, str) or not key.strip():
                raise ReasoningError(
                    "invalid_observation", "feature keys must be non-empty strings"
                )
            features[key.strip()] = _scalar(value, f"features.{key}")
    context: dict[str, Any] = {}
    if raw.get("context") is not None:
        if not isinstance(raw["context"], dict):
            raise ReasoningError("invalid_observation", "context must be an object")
        context = dict(raw["context"])
    available = _source_list(raw.get("data_available"), "data_available", default=["ohlcv"])
    missing = _source_list(raw.get("data_missing"), "data_missing")
    overlap = sorted(set(available) & set(missing))
    if overlap:
        raise ReasoningError(
            "invalid_observation", f"data cannot be both available and missing: {overlap}"
        )
    out: dict[str, Any] = {
        "name": _text(raw["name"], "name", limit=120).lower(),
        "instrument": _text(raw["instrument"], "instrument", limit=64),
        "timeframe": _text(raw["timeframe"], "timeframe", limit=16).upper(),
        "time": t,
        "known_at": known,
        "series": series,
        "features": features,
        "context": context,
        "data_available": available,
        "data_missing": missing,
    }
    if raw.get("id") is not None:
        out["id"] = _text(raw["id"], "id", limit=80)
    if raw.get("kind") is not None:
        out["kind"] = _text(raw["kind"], "kind", limit=60).lower()
    if raw.get("direction") is not None:
        direction = raw["direction"]
        if isinstance(direction, bool) or direction not in (-1, 0, 1):
            raise ReasoningError("invalid_observation", "direction must be -1, 0 or 1")
        out["direction"] = int(direction)
    if raw.get("price") is not None:
        out["price"] = _number(raw["price"], "price")
    if raw.get("summary") is not None:
        out["summary"] = _text(raw["summary"], "summary", limit=2000)
    if raw.get("invalidation") is not None:
        out["invalidation"] = _text(raw["invalidation"], "invalidation", limit=1000)
    if raw.get("strategy") is not None:
        strat = raw["strategy"]
        if not isinstance(strat, (str, dict)):
            raise ReasoningError("invalid_observation", "strategy must be a string or an object")
        if isinstance(strat, str):
            strat = _text(strat, "strategy", limit=300)
        elif not strat:
            raise ReasoningError("invalid_observation", "strategy cannot be empty")
        out["strategy"] = strat
    if raw.get("previous") is not None:
        out["previous"] = raw["previous"]
    if raw.get("source") is not None:
        out["source"] = _text(raw["source"], "source", limit=300)
    if raw.get("timeframes") is not None:
        tfs = raw["timeframes"]
        if not isinstance(tfs, list) or any(not isinstance(x, str) or not x.strip() for x in tfs):
            raise ReasoningError("invalid_observation", "timeframes must be a list of strings")
        out["timeframes"] = [x.strip().upper() for x in tfs]
    return out


def _normalize_evidence(raw: Any, index: int) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ReasoningError("invalid_evidence", "each evidence item must be an object")
    unknown = set(raw) - set(EVIDENCE_FIELDS)
    if unknown:
        raise ReasoningError("invalid_evidence", f"unknown evidence fields: {sorted(unknown)}")
    for field in ("claim", "source", "known_at", "stance"):
        if raw.get(field) is None:
            raise ReasoningError("invalid_evidence", f"evidence.{field} is required")
    stance = str(raw["stance"]).strip().lower()
    if stance not in EVIDENCE_STANCES:
        raise ReasoningError("invalid_evidence", f"stance must be one of {list(EVIDENCE_STANCES)}")
    quality = str(raw.get("quality") or "unverified").strip().lower()
    if quality not in EVIDENCE_QUALITY:
        raise ReasoningError(
            "invalid_evidence", f"quality must be one of {list(EVIDENCE_QUALITY)}"
        )
    basis = raw.get("quality_basis")
    if quality != "unverified":
        basis = _text(basis, "evidence.quality_basis", limit=1000)
    elif basis is not None:
        basis = _text(basis, "evidence.quality_basis", limit=1000)
    out: dict[str, Any] = {
        "id": _text(raw.get("id") or f"ev_{index + 1}", "evidence.id", limit=80),
        "claim": _text(raw["claim"], "evidence.claim", limit=4000),
        "source": _text(raw["source"], "evidence.source", limit=300),
        "known_at": _number(raw["known_at"], "evidence.known_at"),
        "stance": stance,
        "quality": quality,
    }
    if basis is not None:
        out["quality_basis"] = basis
    if raw.get("metric") is not None:
        out["metric"] = _text(raw["metric"], "evidence.metric", limit=120)
    if raw.get("value") is not None:
        out["value"] = _number(raw["value"], "evidence.value")
    if raw.get("hypothesis_id") is not None:
        out["hypothesis_id"] = _text(raw["hypothesis_id"], "evidence.hypothesis_id", limit=80)
    return out


def _normalize_hypothesis(raw: Any, index: int) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ReasoningError("invalid_hypothesis", "each hypothesis must be an object")
    unknown = set(raw) - set(HYPOTHESIS_FIELDS)
    if unknown:
        raise ReasoningError("invalid_hypothesis", f"unknown hypothesis fields: {sorted(unknown)}")
    statement = _text(raw.get("statement"), "hypothesis.statement", limit=1000)
    status = str(raw.get("status") or "untested").strip().lower()
    if status not in HYPOTHESIS_STATUSES:
        raise ReasoningError(
            "invalid_hypothesis", f"status must be one of {list(HYPOTHESIS_STATUSES)}"
        )
    validation_ref = raw.get("validation_ref")
    if status in ("supported", "rejected"):
        if not isinstance(validation_ref, str) or not validation_ref.strip():
            raise ReasoningError(
                "validation_ref_required",
                "a supported or rejected hypothesis needs a validation_ref to a stored record",
            )
        validation_ref = _text(validation_ref, "hypothesis.validation_ref", limit=300)
    elif validation_ref is not None:
        validation_ref = _text(validation_ref, "hypothesis.validation_ref", limit=300)
    epistemic = str(raw.get("epistemic_status") or "hypothesis").strip().lower()
    if epistemic not in EPISTEMIC:
        raise ReasoningError(
            "invalid_hypothesis", f"epistemic_status must be one of {list(EPISTEMIC)}"
        )
    catalog_ref = raw.get("catalog_ref")
    if catalog_ref is not None:
        catalog_ref = _text(catalog_ref, "hypothesis.catalog_ref", limit=120)
        if kc.entry(catalog_ref) is None:
            raise ReasoningError("invalid_hypothesis", f"unknown catalog_ref {catalog_ref!r}")
    out: dict[str, Any] = {
        "id": _text(raw.get("id") or f"h_{index + 1}", "hypothesis.id", limit=80),
        "statement": statement,
        "status": status,
        "validation_ref": validation_ref,
        "epistemic_status": epistemic,
        "evidence_for": [],
        "evidence_against": [],
    }
    if raw.get("mechanism") is not None:
        out["mechanism"] = _text(raw["mechanism"], "hypothesis.mechanism", limit=1000)
    if raw.get("invalidation") is not None:
        out["invalidation"] = _text(raw["invalidation"], "hypothesis.invalidation", limit=1000)
    if catalog_ref is not None:
        out["catalog_ref"] = catalog_ref
    if raw.get("source") is not None:
        out["source"] = _text(raw["source"], "hypothesis.source", limit=120)
    if raw.get("data_required") is not None:
        out["data_required"] = _source_list(raw["data_required"], "hypothesis.data_required")
    return out


# --------------------------------------------------------- generated hypotheses
def _generated_templates(obs: dict[str, Any]) -> list[tuple[str, str]]:
    name = obs["name"]
    kind = str(obs.get("kind") or "")
    text = f"{name} {kind}"
    if "failed_break" in text or "false_breakdown" in text:
        return [
            ("Price swept liquidity beyond the level and reversed (a liquidity sweep).",
             "liquidity_order_flow.liquidity_sweeps"),
            ("The break was a false breakout with no acceptance outside the prior range.",
             "market_structure.breakouts_and_false_breakouts"),
            (
                "A supply or demand zone absorbed the move.",
                "market_structure.supply_and_demand_zones",
            ),
        ]
    if "sweep" in text or "liquidity" in text:
        return [
            ("The move through the level took resting liquidity before reversing.",
             "liquidity_order_flow.liquidity_sweeps"),
            ("The move was a false break that returned inside the prior range.",
             "market_structure.breakouts_and_false_breakouts"),
        ]
    if "volume" in text:
        return [
            ("Volume rose because of new information or an event.",
             "fundamental_macro.geopolitical_events"),
            ("Volume rose because of aggressive order flow (needs signed flow data).",
             "liquidity_order_flow.aggressive_buying_selling"),
            ("Volume rose at a liquidity level, such as absorption or a stop run.",
             "liquidity_order_flow.absorption"),
        ]
    if any(w in text for w in ("volatility", "range_expanded", "range_contracted", "compression")):
        return [
            ("Volatility changed as the market moved between contraction and expansion.",
             "price_action.volatility_expansion_contraction"),
            ("The range is consolidation before a directional expansion.",
             "market_structure.consolidation_and_distribution"),
        ]
    if any(w in text for w in ("breakout", "breakdown", "bos", "choch", "mss", "trend", "impulse")):
        return [
            ("The break reflects a real structural shift that can continue.",
             "market_structure.break_of_structure"),
            ("The break is temporary movement inside a range (a false breakout).",
             "market_structure.breakouts_and_false_breakouts"),
            ("Momentum drove the move and may persist.", "price_action.price_momentum"),
        ]
    if any(w in text for w in ("reversal", "exhaustion", "rejection", "engulfing")):
        return [
            ("The prior trend was exhausted and the move reversed.",
             "market_structure.change_of_character"),
            ("The reversal followed a rejection or liquidity sweep at a level.",
             "price_action.rejection_and_acceptance"),
        ]
    if any(w in text for w in ("candle", "pin_bar", "inside_bar", "outside_bar")):
        return [
            ("The candle formation shows rejection or acceptance at a level.",
             "price_action.candle_formations"),
        ]
    return [
        ("Price moved because of a momentum impulse.", "price_action.price_momentum"),
        ("Price moved because of new information (news or fundamentals); prices alone cannot "
         "verify this.", "fundamental_macro.geopolitical_events"),
        ("Price moved because of an order-flow imbalance (needs tick or order-book data).",
         "liquidity_order_flow.order_flow_imbalance"),
    ]


def _generated_hypotheses(obs: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for i, (statement, ref) in enumerate(_generated_templates(obs)):
        entry = kc.entry(ref) or {}
        h: dict[str, Any] = {
            "id": f"cand_{i + 1}",
            "statement": statement,
            "mechanism": entry.get("summary")
            or "Generated from the observation and the catalogue.",
            "status": "untested",
            "validation_ref": None,
            "epistemic_status": "hypothesis",
            "evidence_for": [],
            "evidence_against": [],
            "catalog_ref": ref,
            "data_required": list(entry.get("data_required") or []),
            "source": "generated_from_catalog",
        }
        out.append(h)
    return out


# ------------------------------------------------------------------ questions
def _question(obs: dict[str, Any]) -> dict[str, str]:
    name = obs["name"]
    text = f"{name} {obs.get('kind') or ''}"
    if "failed_break" in text or "false_breakdown" in text:
        q, src = "Why did the breakout fail?", f"observation.name={name}"
    elif "volume" in text and not any(w in text for w in ("breakout", "breakdown")):
        q, src = "Why did volume increase?", f"observation.name={name}"
    elif any(w in text for w in ("volatility_expansion", "range_expanded")):
        q, src = "Why did volatility expand?", f"observation.name={name}"
    elif any(w in text for w in ("sweep", "reversal", "choch", "mss", "exhaustion", "rejection")):
        q, src = "Why did the market reverse?", f"observation.name={name}"
    elif any(w in text for w in ("breakout", "breakdown", "bos", "trend", "impulse")):
        q, src = "Is this a genuine trend or temporary movement?", f"observation.name={name}"
    else:
        q, src = "Why did price move?", f"observation.name={name}"
    return {"text": q, "generated_from": src}


def _is_num(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _question_list(
    obs: dict[str, Any],
    hypotheses: list[dict[str, Any]],
    evidence: list[dict[str, Any]],
    missing: list[str],
) -> list[dict[str, str]]:
    name = obs["name"]
    text = f"{name} {obs.get('kind') or ''} {obs.get('summary') or ''}".lower()
    features = obs["features"]
    context = obs["context"]
    fkeys = {k.lower(): k for k in features}
    out: list[dict[str, str]] = []
    seen: set[str] = set()

    def add(question: str, trigger: str) -> None:
        if question not in seen:
            seen.add(question)
            out.append({"question": question, "trigger": trigger})

    move_keys = sorted(
        k for k in fkeys
        if k in {"ret", "ret1", "ret5", "return", "change", "pct_change", "price_change",
                 "momentum", "roc"} or "return" in k
    )
    if move_keys or any(
        w in name for w in ("price_move", "impulse", "displacement", "engulfing", "momentum",
                            "breakout", "breakdown", "bos", "choch", "mss", "reversal", "sweep")
    ):
        add("Why did price move?", f"observation.name={name}" if not move_keys
            else f"features={move_keys}")

    vol_feats = {k: features[v] for k, v in fkeys.items() if "volume" in k}
    volume_up = any(
        _is_num(features[v]) and (features[v] > 0 or ("ratio" in k or "relative" in k)
                                  and features[v] > 1)
        for k, v in fkeys.items() if "volume" in k
    ) or any(w in name for w in ("volume_up", "volume_spike", "volume_surge", "volume_increase"))
    if volume_up:
        add("Why did volume increase?", f"volume features={sorted(vol_feats)}")

    vol_changes = sorted(
        k for k, v in fkeys.items()
        if any(w in k for w in ("natr", "atr", "volatility", "bb_width"))
        and any(w in k for w in ("change", "delta"))
        and _is_num(features[v]) and features[v] > 0
    )
    if vol_changes or any(w in name for w in ("volatility_expansion", "range_expanded")):
        add("Why did volatility expand?", f"volatility features={vol_changes}" if vol_changes
            else f"observation.name={name}")

    if "failed_break" in text or "false_breakdown" in text:
        add("Why did the breakout fail?", f"observation.name={name}")
    if any(w in name for w in ("reversal", "choch", "mss", "exhaustion", "rejection")):
        add("Why did the market reverse?", f"observation.name={name}")
    if any(
        w in name for w in ("breakout", "breakdown", "bos", "choch", "mss", "trend", "impulse",
                            "continuation", "displacement")
    ) or any(k in {"er20", "efficiency", "efficiency_ratio"} for k in fkeys) or str(
        context.get("regime") or ""
    ).lower() in {"trending", "trend"}:
        add("Is this a genuine trend or temporary movement?", f"observation.name={name}")

    spread_feats = sorted(
        k for k in fkeys if any(w in k for w in ("spread", "depth", "liquidity", "slippage"))
    )
    liquidity_missing = sorted(set(missing) & {"order_book", "ticks", "quotes"})
    if "sweep" in name or "liquidity" in name or spread_feats or liquidity_missing:
        trigger = f"missing data={liquidity_missing}" if liquidity_missing else (
            f"features={spread_feats}" if spread_feats else f"observation.name={name}"
        )
        add("Is liquidity sufficient?", trigger)

    regime = context.get("regime")
    strategy = obs.get("strategy") or context.get("strategy")
    if regime is not None and strategy:
        add("Is the current market regime compatible with this strategy?",
            f"context.regime={regime} with "
            f"strategy={strategy if isinstance(strategy, str) else 'provided'}")

    changed_keys = sorted(
        k for k in fkeys if any(w in k for w in ("change", "delta", "prev"))
    )
    if changed_keys or obs.get("previous") is not None:
        add("What changed compared with previous observations?",
            f"features={changed_keys}" if changed_keys else "observation.previous is present")

    add("What evidence contradicts the current interpretation?",
        "the interpretation and its hypotheses can be challenged")
    if hypotheses or obs.get("invalidation"):
        add("What would invalidate this hypothesis?",
            "hypotheses or an invalidation condition are recorded")

    tf_extra = sorted(set(context) & {"timeframes", "higher_timeframe", "higher_timeframes", "mtf"})
    htf_keys = sorted(k for k in fkeys if "htf" in k or "higher_tf" in k)
    if len(obs.get("timeframes") or []) > 1 or tf_extra or htf_keys:
        trigger = f"timeframes={obs.get('timeframes')}" if len(obs.get("timeframes") or []) > 1 \
            else f"context={tf_extra}, features={htf_keys}"
        add("Which timeframe provides stronger evidence?", trigger)

    stat_keys = sorted(
        k for k in fkeys
        if any(w in k for w in ("p_value", "q_value", "zscore", "z_score", "correlation",
                                "t_stat", "pvalue"))
    )
    statuses = {h.get("status") for h in hypotheses}
    if evidence or stat_keys or statuses & {"supported", "inconclusive"}:
        trigger = f"evidence items={len(evidence)}" if evidence else (
            f"features={stat_keys}" if stat_keys else "a hypothesis has a statistical status"
        )
        add("Is the apparent relationship statistically meaningful?", trigger)

    result_keys = sorted(
        k for k in fkeys
        if any(w in k for w in ("sharpe", "sortino", "profit_factor", "win_rate", "drawdown",
                                "equity"))
    )
    if result_keys or "backtest" in context or "backtest" in name or obs.get("kind") == "backtest":
        add("Could the result be caused by data leakage or overfitting?",
            f"results present: features={result_keys}"
            if result_keys else "backtest context present")

    if missing:
        add("What additional data would reduce uncertainty?", f"data not available: {missing}")
    return out


def questions_for(observation: dict[str, Any]) -> list[dict[str, str]]:
    """Questions generated from one observation (and its generated hypotheses)."""
    obs = normalize_observation(observation)
    hypotheses = _generated_hypotheses(obs)
    missing = _missing_sources(obs, hypotheses)
    return _question_list(obs, hypotheses, [], missing)


def _missing_sources(obs: dict[str, Any], hypotheses: list[dict[str, Any]]) -> list[str]:
    available = set(obs["data_available"])
    missing = list(obs["data_missing"])
    for h in hypotheses:
        for source in h.get("data_required") or []:
            if source not in available and source not in missing:
                missing.append(source)
    return sorted(set(missing))


# ----------------------------------------------------------------- probability
def _probability(raw: Any, cut: float) -> dict[str, Any]:
    if raw is None:
        return {
            "status": "not_calibrated",
            "posterior": None,
            "reason": "no prior and recorded likelihood ratios were supplied",
            "note": "the engine never invents a probability; supply a prior with sourced evidence",
        }
    if not isinstance(raw, dict):
        raise ReasoningError("invalid_probability", "probability must be an object")
    unknown = set(raw) - {"prior", "likelihood_ratios"}
    if unknown:
        raise ReasoningError("invalid_probability", f"unknown fields: {sorted(unknown)}")
    if raw.get("prior") is None:
        raise ReasoningError("invalid_probability", "prior is required")
    prior = _number(raw["prior"], "probability.prior")
    if not 0 < prior < 1:
        raise ReasoningError("invalid_probability", "prior must be strictly between 0 and 1")
    lrs = raw.get("likelihood_ratios")
    if not isinstance(lrs, list) or not lrs:
        raise ReasoningError(
            "invalid_probability", "likelihood_ratios must be a non-empty list"
        )
    clean = []
    for i, item in enumerate(lrs):
        if not isinstance(item, dict) or set(item) - {"value", "source", "known_at"}:
            raise ReasoningError(
                "invalid_probability", "each likelihood ratio is {value, source, known_at}"
            )
        if any(item.get(k) is None for k in ("value", "source", "known_at")):
            raise ReasoningError(
                "invalid_probability", f"likelihood_ratios[{i}] needs value, source and known_at"
            )
        value = _number(item["value"], f"likelihood_ratios[{i}].value")
        if value <= 0:
            raise ReasoningError("invalid_probability", "likelihood ratio values must be positive")
        known = _number(item["known_at"], f"likelihood_ratios[{i}].known_at")
        if known > cut:
            raise ReasoningError(
                "future_calibration_evidence",
                f"likelihood_ratios[{i}] is known after the analysis cut; look-ahead is refused",
                409,
            )
        clean.append({
            "value": value,
            "source": _text(item["source"], f"likelihood_ratios[{i}].source", limit=300),
            "known_at": known,
        })
    log_odds = math.log(prior / (1.0 - prior)) + sum(math.log(x["value"]) for x in clean)
    if log_odds >= 0:
        posterior = 1.0 / (1.0 + math.exp(-min(log_odds, 700.0)))
    else:
        e = math.exp(max(log_odds, -700.0))
        posterior = e / (1.0 + e)
    return {
        "status": "calibrated",
        "method": "bayes_factor_product",
        "prior": prior,
        "likelihood_ratios": clean,
        "posterior": round(posterior, 6),
        "log_odds": round(log_odds, 6),
        "credible_interval": None,
        "note": (
            "posterior odds from the supplied prior and recorded likelihood ratios; "
            "validity depends on those inputs, not on this engine"
        ),
    }


# --------------------------------------------------------------------- analyze
def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def analyze(
    payload: dict[str, Any],
    *,
    as_of: float | None = None,
    created_at: float | None = None,
) -> dict[str, Any]:
    """Build one structured reasoning record from an observation and evidence."""
    if not isinstance(payload, dict):
        raise ReasoningError("invalid_input", "the payload must be an object")
    unknown = set(payload) - set(PAYLOAD_FIELDS)
    if unknown:
        raise ReasoningError("invalid_input", f"unknown payload fields: {sorted(unknown)}")
    obs = normalize_observation(payload.get("observation"))
    cut_raw = as_of if as_of is not None else payload.get("as_of")
    cut = _number(cut_raw, "as_of") if cut_raw is not None else obs["known_at"]
    if cut < obs["time"]:
        raise ReasoningError("invalid_input", "as_of cannot be earlier than the observation time")

    extra_context = payload.get("context") or {}
    if not isinstance(extra_context, dict):
        raise ReasoningError("invalid_input", "context must be an object")
    context = {**obs["context"], **extra_context}

    raw_evidence = payload.get("evidence") or []
    if not isinstance(raw_evidence, list):
        raise ReasoningError("invalid_evidence", "evidence must be a list")
    usable: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    for i, raw in enumerate(raw_evidence):
        ev = _normalize_evidence(raw, i)
        if ev["known_at"] > cut:
            excluded.append({
                "evidence": ev,
                "reason": f"known_at {ev['known_at']} is after the analysis cut {cut}",
            })
        else:
            usable.append(ev)

    if "hypotheses" in payload:
        raw_hypotheses = payload.get("hypotheses") or []
        if not isinstance(raw_hypotheses, list):
            raise ReasoningError("invalid_hypothesis", "hypotheses must be a list")
        hypotheses = [_normalize_hypothesis(h, i) for i, h in enumerate(raw_hypotheses)]
    else:
        hypotheses = _generated_hypotheses(obs)

    ids = [h["id"] for h in hypotheses]
    if len(set(ids)) != len(ids):
        raise ReasoningError("invalid_hypothesis", "hypothesis ids must be unique")
    for h in hypotheses:
        h["evidence_for"] = [
            e["id"] for e in usable
            if e["stance"] == "supports" and e.get("hypothesis_id") == h["id"]
        ]
        h["evidence_against"] = [
            e["id"] for e in usable
            if e["stance"] == "refutes" and e.get("hypothesis_id") == h["id"]
        ]

    missing = _missing_sources(obs, hypotheses)
    evidence_out = [e for e in usable if e["stance"] in ("supports", "neutral")]
    counter_out = [e for e in usable if e["stance"] == "refutes"]

    # Decision: a research state, never a trading instruction.
    statuses = [h["status"] for h in hypotheses]
    reasons: list[str] = []
    if not hypotheses:
        decision = "observe_only"
        reasons.append("no testable hypothesis is attached")
    elif statuses and all(s == "rejected" for s in statuses):
        decision = "hypothesis_rejected"
        reasons.append("every attached hypothesis is marked rejected")
    elif any(s == "supported" for s in statuses):
        supported = [h for h in hypotheses if h["status"] == "supported"]
        with_evidence = [h for h in supported if h["evidence_for"]]
        if obs["series"] == "synthetic":
            decision = "hypothesis_open"
            reasons.append("synthetic series is not market evidence; support cannot be carried")
        elif not with_evidence:
            decision = "hypothesis_open"
            reasons.append("a supported hypothesis needs recorded supporting evidence linked to it")
        else:
            decision = "hypothesis_supported"
            reasons.append("a recorded validation reference supports the hypothesis")
            if counter_out:
                reasons.append("counter-evidence is recorded and remains part of the conclusion")
    elif usable or any(s == "inconclusive" for s in statuses):
        decision = "hypothesis_open"
        if counter_out and not evidence_out:
            reasons.append("recorded evidence refutes the current interpretation")
        else:
            reasons.append("evidence is recorded; no validation reference closes the question")
    else:
        decision = "insufficient_evidence"
        reasons.append("no evidence was recorded by the analysis cut")

    # Causal limitations from the data actually available.
    available = set(obs["data_available"])
    limitations: list[str] = [
        "Price data shows association, not causation; causal claims stop at causal_candidate.",
    ]
    if not ({"ticks", "quotes", "order_book"} & available):
        limitations.append(
            "Institutional order flow, order-book depth and aggressive buying or selling are "
            "not observable from OHLCV bars; they need quotes, ticks or order-book data."
        )
    if not ({"fundamentals", "macro_calendar"} & available):
        limitations.append(
            "No point-in-time fundamental or economic-calendar data was supplied; macro "
            "causality is not assessed."
        )
    if obs["series"] == "synthetic":
        limitations.append("Synthetic series: not market evidence.")
    if obs["series"] == "unknown":
        limitations.append("The data status (historical, live or synthetic) is not labelled.")
    if excluded:
        limitations.append(
            f"{len(excluded)} evidence item(s) known after the analysis cut were excluded "
            "(look-ahead protection)."
        )

    # Invalidation and monitoring.
    invalidations: list[str] = []
    if obs.get("invalidation"):
        invalidations.append(obs["invalidation"])
    for h in hypotheses:
        if h.get("invalidation") and h["invalidation"] not in invalidations:
            invalidations.append(h["invalidation"])
    if not invalidations:
        invalidations.append(
            "No invalidation condition is recorded. Define one before treating the "
            "hypothesis as actionable."
        )
    monitoring: list[dict[str, str]] = []
    for inv in invalidations[:3]:
        monitoring.append({
            "what": "Check the invalidation condition",
            "when": inv,
            "why": "evidence against the hypothesis must be able to change the conclusion",
        })
    if missing:
        monitoring.append({
            "what": f"Collect data: {', '.join(missing)}",
            "when": "before testing the hypotheses that need it",
            "why": "these data sources are required and are not available",
        })
    if context.get("regime") is not None:
        monitoring.append({
            "what": "Re-check the regime label and its uncertainty",
            "when": "when the regime features change",
            "why": "regime labels are estimates, not observed facts",
        })
    if obs["series"] == "live":
        monitoring.append({
            "what": "Check data freshness, gaps and reconnects",
            "when": "while the feed is live",
            "why": "a live label is valid only while fresh data arrives",
        })
    monitoring.append({
        "what": "Re-run this analysis when new bars close or new evidence arrives",
        "when": f"after the next {obs['timeframe']} bar or at the next evidence update",
        "why": "the conclusion is conditional on the evidence known at the analysis cut",
    })

    probability = _probability(payload.get("probability"), cut)
    decision_obj = {
        "value": decision,
        "text": DECISION_TEXT[decision],
        "reasons": reasons,
        "hypotheses_supported": [h["id"] for h in hypotheses if h["status"] == "supported"],
        "hypotheses_rejected": [h["id"] for h in hypotheses if h["status"] == "rejected"],
        "trading_instruction": False,
        "live_execution": "refused",
    }
    context_out = {
        **context,
        "instrument": obs["instrument"],
        "timeframe": obs["timeframe"],
        "series": obs["series"],
        "series_label": SERIES_LABELS[obs["series"]],
        "data_available": obs["data_available"],
        "data_missing": missing,
        "analysis_cut": cut,
    }
    obs_out = {**obs, "label": SERIES_LABELS[obs["series"]]}
    body: dict[str, Any] = {
        "schema": SCHEMA,
        "observation": obs_out,
        "context": context_out,
        "question": _question(obs),
        "hypotheses": hypotheses,
        "evidence": evidence_out,
        "counter_evidence": counter_out,
        "causal_limitations": limitations,
        "probability": probability,
        "invalidation": invalidations,
        "decision": decision_obj,
        "monitoring": monitoring,
        "autonomous_questions": _question_list(obs, hypotheses, usable, missing),
        "excluded_lookahead_evidence": excluded,
        "counter_evidence_note": (
            None if counter_out
            else "no refuting evidence was recorded; this does not mean none exists"
        ),
        "not_trading_advice": True,
        "live_execution": "refused",
    }
    digest = hashlib.sha256(_canonical(body).encode()).hexdigest()
    body["created_at"] = float(created_at if created_at is not None else time.time())
    body["reasoning_hash"] = hashlib.sha256(
        _canonical(body).encode()
    ).hexdigest()
    body["deterministic_hash"] = digest
    return body
