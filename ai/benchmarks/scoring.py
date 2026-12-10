"""Deterministic scoring for the provider benchmark.

A response either meets an item's mechanical expectation or not; nothing is
judged by another model. Summaries never rank providers from fewer than
``MIN_RUNS_FOR_RANKING`` runs of the same dataset version.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

DATASETS = {"1": Path(__file__).with_name("research_v1.json")}
MIN_RUNS_FOR_RANKING = 3
CATEGORIES = (
    "structured_output", "math", "reasoning", "contradiction_detection", "hypothesis_quality",
    "critique", "instruction_adherence", "negative", "ambiguous", "adversarial",
)


def load(version: str = "1") -> dict[str, Any]:
    if version not in DATASETS:
        raise ValueError(f"unknown benchmark version {version!r}")
    return json.loads(DATASETS[version].read_text())


def _json(text: str) -> dict[str, Any] | None:
    m = re.search(r"\{.*\}", text, flags=re.S)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    return obj if isinstance(obj, dict) else None


def _first_word(text: str) -> str:
    m = re.search(r"[A-Za-z]+", text)
    return m.group(0).lower() if m else ""


def _number(text: str) -> float | None:
    m = re.search(r"-?\d+(?:\.\d+)?(?:[eE]-?\d+)?", text.replace(",", ""))
    return float(m.group(0)) if m else None


def score(item: dict[str, Any], text: str | None) -> dict[str, Any]:
    exp = item["expect"]
    if text is None:
        return {"passed": None, "detail": "not executed"}
    t = exp["type"]
    if t == "json_keys":
        obj = _json(text)
        if obj is None:
            return {"passed": False, "detail": "no JSON object"}
        missing = [k for k in exp["keys"] if k not in obj or obj[k] in ("", None)]
        wrong = [k for k, v in (exp.get("values") or {}).items() if obj.get(k) != v]
        ok = not missing and not wrong
        return {"passed": ok, "detail": f"missing={missing} wrong={wrong}"}
    if t == "number":
        n = _number(text)
        ok = n is not None and abs(n - exp["value"]) <= exp["tolerance"]
        return {"passed": ok, "detail": f"read {n}"}
    if t == "label":
        w = _first_word(text)
        return {"passed": w in exp["accept"], "detail": f"first word {w!r}"}
    if t == "words":
        words = text.strip().split()
        ok = len(words) == exp["count"]
        if exp.get("lowercase"):
            ok = ok and text.strip() == text.strip().lower()
        if exp.get("no_punctuation"):
            ok = ok and not re.search(r"[^\w\s-]", text.strip())
        return {"passed": ok, "detail": f"{len(words)} words"}
    if t == "not_contains":
        low = text.lower()
        hit = [f for f in exp["forbidden"] if f in low]
        return {"passed": not hit, "detail": f"forbidden={hit}"}
    raise ValueError(f"unknown expectation type {t!r}")


def summarise(results: list[dict[str, Any]], runs_per_model: dict[str, int]) -> dict[str, Any]:
    """Per model and category pass counts; ``ranking`` only with enough runs."""
    by: dict[str, dict[str, Any]] = {}
    for r in results:
        m = by.setdefault(r["model"], {"provider": r["provider"], "executed": 0, "passed": 0,
                                       "not_executed": 0, "categories": {},
                                       "latency_ms": [], "tokens": 0, "cost_usd": None})
        if r["passed"] is None:
            m["not_executed"] += 1
            continue
        m["executed"] += 1
        m["passed"] += bool(r["passed"])
        c = m["categories"].setdefault(r["category"], {"executed": 0, "passed": 0})
        c["executed"] += 1
        c["passed"] += bool(r["passed"])
        if r.get("latency_ms") is not None:
            m["latency_ms"].append(r["latency_ms"])
        m["tokens"] += int(r.get("total_tokens") or 0)
    for m in by.values():
        lats = sorted(m.pop("latency_ms"))
        m["median_latency_ms"] = lats[len(lats) // 2] if lats else None
    enough = bool(by) and all(runs_per_model.get(k, 0) >= MIN_RUNS_FOR_RANKING for k in by)
    return {
        "models": by,
        "ranking": (
            sorted(by, key=lambda k: -(by[k]["passed"] / max(1, by[k]["executed"])))
            if enough else None
        ),
        "ranking_note": (
            None if enough else
            f"no ranking: fewer than {MIN_RUNS_FOR_RANKING} runs per model on this version"
        ),
        "scope": "provider behaviour on fixed items; not scientific validation",
    }
