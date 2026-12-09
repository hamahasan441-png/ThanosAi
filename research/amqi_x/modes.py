"""Operating modes and the capability boundary for language models.

AMQI X research is deterministic and runs with no model provider at all.
A provider, when the user selects one, may only put stored results into
words. The checks here are pure functions; the backend applies them before
it calls the gateway and after the text comes back.
"""

from __future__ import annotations

import json
import re
from typing import Any

MODES = ("full_offline", "local_ai", "selected_provider", "hybrid")
LOCAL_PROVIDERS = ("ollama", "vllm")
LLM_MAY = ("narrate", "interpret", "document", "describe")
LLM_MAY_NOT = (
    "compute or change any statistic, p-value, grade or confidence",
    "generate, select or reject hypotheses",
    "choose data, instruments, timeframes or parameters",
    "promote a strategy or a finding",
    "recommend a trade or claim a result is profitable",
    "replace a missing result with an estimate",
)
CORE = (
    "statistics",
    "backtests",
    "pattern and motif discovery",
    "market genome and regimes",
    "hypothesis generation and testing",
    "causal ladder",
    "anomaly detection",
    "strategy evolution and validation",
    "adversarial testing",
    "time machine",
    "synthetic calibration",
    "research director and programs",
)


def policy(mode: str, provider: str | None, model: str | None) -> dict[str, Any]:
    """What the current settings allow. The core never depends on the mode."""
    if mode not in MODES:
        raise ValueError(f"unknown AMQI X mode {mode!r}; use one of {MODES}")
    narration = mode != "full_offline"
    notes = []
    if mode == "local_ai" and provider not in LOCAL_PROVIDERS:
        narration = False
        notes.append(f"local_ai needs a local provider ({', '.join(LOCAL_PROVIDERS)})")
    if mode in ("selected_provider", "hybrid", "local_ai") and not (provider and model):
        narration = False
        notes.append("no provider and model selected; narration is off")
    return {
        "mode": mode,
        "core_requires_provider": False,
        "core_capabilities": list(CORE),
        "llm_allowed_to": list(LLM_MAY),
        "llm_forbidden_to": list(LLM_MAY_NOT),
        "narration_enabled": narration,
        "selected_provider": provider,
        "selected_model": model,
        "provider_switching": "never: a request is refused rather than sent elsewhere",
        "notes": notes,
    }


def check_route(selected_provider: str, routed_provider: str | None) -> tuple[bool, str]:
    if routed_provider is None:
        return False, "the gateway did not report which provider it would use"
    if routed_provider != selected_provider:
        return (
            False,
            f"the gateway would use {routed_provider}, not the selected {selected_provider}; "
            "AMQI X never switches providers",
        )
    return True, "routed to the selected provider"


SYSTEM_PROMPT = (
    "You describe one stored research record from a quantitative research system. "
    "Use only the facts in the record. Do not add numbers that are not in it. "
    "Do not compute anything, do not change or round grades, and do not suggest trades, "
    "position sizes or that anything is profitable. Say plainly when the record shows "
    "weak, inconclusive or rejected evidence. Mention the record's limitations."
)


def narration_messages(record: dict[str, Any], style: str = "summary") -> list[dict[str, str]]:
    body = {
        k: record.get(k)
        for k in (
            "kind",
            "title",
            "instrument",
            "timeframe",
            "series",
            "dataset",
            "evidence_grade",
            "confidence",
            "limitations",
            "payload",
        )
    }
    text = json.dumps(body, sort_keys=True, default=str)
    if len(text) > 12_000:
        text = text[:12_000] + "...(truncated)"
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"Write a {style} of this record.\n\nRECORD:\n{text}"},
    ]


_NUM = re.compile(r"(?<![\w.])-?\d+(?:\.\d+)?(?:e-?\d+)?%?")


def _numbers(obj: Any) -> list[float]:
    out: list[float] = []
    if isinstance(obj, bool) or obj is None:
        return out
    if isinstance(obj, int | float):
        out.append(float(obj))
    elif isinstance(obj, str):
        for m in _NUM.findall(obj):
            try:
                out.append(float(m.rstrip("%")))
            except ValueError:
                pass
    elif isinstance(obj, dict):
        for v in obj.values():
            out += _numbers(v)
    elif isinstance(obj, list | tuple):
        for v in obj:
            out += _numbers(v)
    return out


def verify_narration(text: str, record: dict[str, Any]) -> dict[str, Any]:
    """Every number in the narration must come from the record.

    Numbers are matched after rounding to the precision written in the text,
    and as percentages of record fractions. Small integers (0-10) are allowed
    because they are usually counts of words like "two tests". A narration
    with an unsupported number is returned with ``verified`` false and the
    numbers listed; the backend does not pass it off as checked.
    """
    source = _numbers(record)
    bad = []
    for raw in _NUM.findall(text):
        pct = raw.endswith("%")
        s = raw.rstrip("%")
        try:
            v = float(s)
        except ValueError:
            continue
        if not pct and v.is_integer() and 0 <= v <= 10:
            continue
        decimals = len(s.split(".")[1]) if "." in s else 0
        tol = 0.5 * 10 ** (-decimals)
        candidates = source + ([x * 100 for x in source] if pct or decimals else [])
        if not any(abs(v - c) <= tol + 1e-12 for c in candidates):
            bad.append(raw)
    flagged = [
        w
        for w in ("guaranteed", "profitable", "buy now", "sell now", "risk-free")
        if w in text.lower()
    ]
    return {
        "verified": not bad and not flagged,
        "unsupported_numbers": bad,
        "forbidden_phrases": flagged,
    }
