"""The only path from research to trading code: an advisory context.

``research_context`` exports versioned research facts for an instrument.
Every item is advisory. An item is ``production_eligible`` only when a
named human recorded the approval ``approved_for_integration_review`` for
it, and that approval only permits a review: it does not create a signal,
change a strategy, or reach live execution. ``consume`` refuses live mode
outright, whatever the context says.
"""

from __future__ import annotations

import hashlib
import json
import time
from typing import Any

from research.discovery.store import LivePromotionRefused, StoreError
from research.intelligence.validation import at_least

SCHEMA = "thanos.research_context/1"
APPROVAL = "approved_for_integration_review"
MIN_LEVEL_FOR_REVIEW = "walk_forward_validated"
EXPORT_MIN_LEVEL = "out_of_sample_validated"


def request_review(store: Any, pattern_key: str, actor: str, reason: str) -> str:
    level = store.pattern_level(pattern_key)
    if not at_least(level, MIN_LEVEL_FOR_REVIEW):
        raise StoreError(
            f"pattern {pattern_key} is {level!r}; integration review needs "
            f"{MIN_LEVEL_FOR_REVIEW} or above"
        )
    evals = store.pattern_evaluations(pattern_key=pattern_key, limit=1)
    if evals and evals[0].get("series") == "synthetic":
        raise StoreError("a finding on synthetic data cannot be approved for integration")
    return store.approve("pattern", pattern_key, APPROVAL, actor, reason)


def research_context(store: Any, instrument: str, timeframe: str | None = None) -> dict[str, Any]:
    items = []
    seen = set()
    for ev in store.pattern_evaluations(instrument=instrument, limit=500):
        key = ev["dna"]["pattern_key"]
        if key in seen or (timeframe and ev["timeframe"] != timeframe):
            continue
        seen.add(key)
        if not at_least(ev["evidence_level"], EXPORT_MIN_LEVEL):
            continue
        approvals = [a for a in store.approvals(key) if a["decision"] == APPROVAL]
        items.append(
            {
                "kind": "pattern",
                "pattern_key": key,
                "pattern_version": ev["dna"].get("algorithm_version"),
                "name": ev["dna"]["name"],
                "definition": ev["dna"]["definition"],
                "evidence_level": ev["evidence_level"],
                "dataset": ev["dataset"],
                "series": ev.get("series"),
                "expected_behavior": ev.get("expected_behavior"),
                "advisory_only": True,
                "production_eligible": bool(approvals) and ev.get("series") != "synthetic",
                "approval": approvals[0] if approvals else None,
            }
        )
    profiles = store.profiles(instrument=instrument, limit=1)
    body = {
        "schema": SCHEMA,
        "instrument": instrument,
        "timeframe": timeframe,
        "generated_at": time.time(),
        "advisory_only": True,
        "live_execution": "refused",
        "profile_version": profiles[0]["profile_version"] if profiles else None,
        "items": items,
        "notice": "research context, not trading signals; a statistically validated pattern "
        "is not a profitable strategy",
    }
    body["context_hash"] = hashlib.sha256(
        json.dumps(
            {k: v for k, v in body.items() if k != "generated_at"}, sort_keys=True, default=str
        ).encode()
    ).hexdigest()
    return body


def consume(context: dict[str, Any], mode: str) -> list[dict[str, Any]]:
    """What a strategy-research or paper component may read."""
    if mode == "live":
        raise LivePromotionRefused("research context cannot be consumed by live execution")
    if mode not in ("research", "paper"):
        raise ValueError(f"unknown mode {mode!r}")
    if context.get("schema") != SCHEMA:
        raise ValueError("unknown research context schema")
    return [i for i in context["items"] if mode == "research" or i["production_eligible"]]
