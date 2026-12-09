"""Market Grammar Engine (experimental).

Price behaviour becomes a sequence of tokens. Tokens come from the Phase 09
detectors (reused, not re-implemented) plus one statistical token:

| Token | Source |
| --- | --- |
| compression | structure ``compression_start`` |
| expansion | structure ``expansion_start``, ``displacement_*`` |
| breakout | structure ``breakout_*``, support/resistance ``sr_break_*`` |
| rejection | ``sr_rejection_*``, liquidity ``liquidity_sweep``, ``failed_liquidity_grab`` |
| retest | ``role_reversal_*`` |
| continuation | ``internal_bos_*``, ``external_bos_*`` |
| reversal | ``*choch*``, ``mss_*``, ``trend_exhaustion_*``, ``structural_reversal_*`` |
| failed_breakout | ``failed_breakout_*``, ``false_breakdown``, ``breakout_trap`` |
| volatility_shock | abs log return above 4 robust sigma of the previous 500 bars |

Every token is placed at its detector's confirmation bar. A sentence is 2
or 3 tokens in confirmation order with at most ``gap`` bars between them; it
is confirmed at its last token. Sentences are mined on the training split
and each outcome (signed move, absolute move) is tested separately: a
sequence that precedes larger moves says nothing about their direction.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

import numpy as np

from research.amqi_x.study import LIMITATIONS, StudyContext, evaluate
from research.discovery.bars import Bars
from research.discovery.discovery import chrono_split
from research.intelligence import liquidity, sr, structure

VERSION = "12.0"
TOKENS = (
    "compression",
    "expansion",
    "breakout",
    "rejection",
    "retest",
    "continuation",
    "reversal",
    "failed_breakout",
    "volatility_shock",
)
_PREFIX = [
    ("compression_start", "compression"),
    ("expansion_start", "expansion"),
    ("displacement_", "expansion"),
    ("failed_breakout_", "failed_breakout"),
    ("false_breakdown", "failed_breakout"),
    ("breakout_trap", "failed_breakout"),
    ("breakout_bull", "breakout"),
    ("breakout_bear", "breakout"),
    ("sr_break_", "breakout"),
    ("sr_rejection_", "rejection"),
    ("liquidity_sweep", "rejection"),
    ("failed_liquidity_grab", "rejection"),
    ("role_reversal_", "retest"),
    ("internal_bos_", "continuation"),
    ("external_bos_", "continuation"),
    ("internal_choch_", "reversal"),
    ("external_choch_", "reversal"),
    ("mss_", "reversal"),
    ("trend_exhaustion_", "reversal"),
    ("structural_reversal_", "reversal"),
]


def token_for(name: str) -> str | None:
    for prefix, tok in _PREFIX:
        if name.startswith(prefix):
            return tok
    return None


def shocks(bars: Bars, lookback: int = 500, z: float = 4.0) -> np.ndarray:
    """Bars whose absolute log return exceeds ``z`` robust sigma, using only
    the previous ``lookback`` returns (median absolute deviation)."""
    r = np.abs(np.diff(np.log(bars.close), prepend=np.nan))
    out = []
    for i in range(100, len(r)):
        past = r[max(1, i - lookback) : i]
        past = past[np.isfinite(past)]
        med = np.median(past)
        mad = np.median(np.abs(past - med)) * 1.4826
        if mad > 0 and np.isfinite(r[i]) and (r[i] - med) / mad > z:
            out.append(i)
    return np.array(out, dtype=int)


def tokenize(bars: Bars) -> list[tuple[int, str]]:
    """(confirmation bar, token), sorted, at most one token kind per bar."""
    seen: set[tuple[int, str]] = set()
    events = structure.detect(bars) + sr.detect(bars) + liquidity.interactions(bars)
    for e in events:
        tok = token_for(e.name)
        if tok is not None:
            seen.add((int(e.confirm), tok))
    for i in shocks(bars):
        seen.add((int(i), "volatility_shock"))
    return sorted(seen)


def sentences(
    tokens: list[tuple[int, str]], *, length: int, gap: int
) -> dict[tuple[str, ...], list[int]]:
    """Sentence -> confirmation bars (the bar of its last token)."""
    out: dict[tuple[str, ...], list[int]] = {}
    n = len(tokens)
    for a in range(n):
        chain = [tokens[a]]
        b = a + 1

        def extend(chain: list[tuple[int, str]], start: int) -> None:
            if len(chain) == length:
                words = tuple(t for _, t in chain)
                if len(set(words)) > 1:
                    out.setdefault(words, []).append(chain[-1][0])
                return
            for k in range(start, n):
                if tokens[k][0] - chain[-1][0] > gap:
                    break
                if tokens[k][0] == chain[-1][0]:
                    continue
                extend(chain + [tokens[k]], k + 1)

        extend(chain, b)
    return {k: sorted(set(v)) for k, v in out.items()}


def discover(
    ctx: StudyContext,
    *,
    gap: int = 12,
    min_support: int = 40,
    max_sentences: int = 40,
) -> list[dict[str, Any]]:
    tokens = tokenize(ctx.bars)
    split = chrono_split(len(ctx.research))
    train_tokens = [t for t in tokens if t[0] < split.train.stop]
    mined: dict[tuple[str, ...], list[int]] = {}
    for length in (2, 3):
        for words, bars_ in sentences(train_tokens, length=length, gap=gap).items():
            if len(bars_) >= min_support:
                mined[words] = bars_
    # Most supported first; selection used the training split only.
    chosen = sorted(mined, key=lambda w: (-len(mined[w]), w))[:max_sentences]
    full = {
        length: sentences(tokens, length=length, gap=gap)
        for length in {len(w) for w in chosen} or {2}
    }
    cands = [
        {
            "key": f"grammar:{ctx.label}:{'>'.join(w)}:gap{gap}",
            "idx": np.array([i for i in full[len(w)].get(w, []) if i < len(ctx.bars) - 1]),
            "dirs": None,
            "sentence": list(w),
        }
        for w in chosen
    ]
    if not cands:
        return []
    signed = {g["key"]: g for g in evaluate(ctx, cands, family="grammar")}
    moved = {g["key"]: g for g in evaluate(ctx, cands, family="grammar", magnitude=True)}
    out = []
    for c in cands:
        s, m = signed[c["key"]], moved[c["key"]]
        best = s if _rank(s["grade"]) >= _rank(m["grade"]) else m
        out.append(
            {
                **ctx.head(),
                "kind": "grammar_sequence",
                "key": c["key"],
                "title": f"{ctx.instrument} {ctx.timeframe} sequence " + " > ".join(c["sentence"]),
                "algorithm": "token sequences from Phase 09 detectors",
                "algorithm_version": VERSION,
                "sentence": c["sentence"],
                "gap": gap,
                "_idx": c["idx"],
                "occurrences": int(len(c["idx"])),
                "training_support": int(len(mined[tuple(c["sentence"])])),
                "outcomes": {
                    "signed_move": {
                        "grade": s["grade"],
                        "direction": s["direction"],
                        "reasons": s["reasons"],
                        "confidence": s["confidence"],
                        "holdout": s["holdout"],
                    },
                    "absolute_move": {
                        "grade": m["grade"],
                        "reasons": m["reasons"],
                        "confidence": m["confidence"],
                        "holdout": m["holdout"],
                    },
                },
                "grade": best["grade"],
                "confidence": best["confidence"],
                "feasibility": best["feasibility"],
                "limitations": LIMITATIONS
                + [
                    "tokens inherit each detector's written definition; a token name is a label "
                    "for a rule, not a claim about market intent",
                    "a sequence's grade is the better of its two outcomes; each is reported",
                ],
            }
        )
    return out


def vocabulary(bars: Bars) -> dict[str, int]:
    return dict(Counter(t for _, t in tokenize(bars)))


_ORDER = {
    "rejected": -1,
    "inconclusive": 0,
    "requires_more_data": 0,
    "experimental": 1,
    "preliminary": 2,
    "statistically_supported": 3,
    "out_of_sample_validated": 4,
    "walk_forward_validated": 5,
    "robust_under_adversarial_testing": 6,
}


def _rank(grade: str) -> int:
    return _ORDER.get(grade, 0)


def replicate(ctx: StudyContext, sentence: list[str], gap: int) -> np.ndarray:
    """Confirmation bars of a stored sentence on another dataset."""
    found = sentences(tokenize(ctx.bars), length=len(sentence), gap=gap).get(tuple(sentence), [])
    return np.array([i for i in found if i < len(ctx.bars) - 1], dtype=int)
