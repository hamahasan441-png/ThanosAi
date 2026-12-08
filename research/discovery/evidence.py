"""Shared evidence for event-style findings.

An event is "known" at its confirmation index. Its outcome is the forward
return from that bar's close over ``horizon`` bars, in units of ATR, so
results compare across instruments. The baseline is every eligible bar's
forward return; significance is a permutation test against that baseline,
then the finding is split chronologically so the later 30% acts as an
out-of-sample check.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import asdict, dataclass, field

import numpy as np

from research.discovery import stats
from research.discovery.bars import Bars
from research.discovery.features import atr

MIN_EVENTS = 20


@dataclass
class Evidence:
    horizon: int
    direction: int
    n: int
    mean_fwd_atr: float
    baseline_mean_atr: float
    edge_atr: float
    hit_rate: float
    baseline_hit_rate: float
    p_value: float
    permutation_p: float
    q_value: float | None
    ci95: tuple[float, float]
    in_sample_edge: float
    out_of_sample_edge: float
    out_of_sample_n: int
    adverse_rate: float
    effect_size: float


@dataclass
class PatternRecord:
    pattern_id: str
    name: str
    family: str
    instrument: str
    timeframe: str
    definition: str
    params: dict[str, object]
    occurrences: list[dict[str, object]]
    evidence: Evidence | None
    failure_conditions: list[str]
    significance: str
    confidence: str
    dataset: str
    series: str
    created_at: float = field(default_factory=time.time)
    notes: list[str] = field(default_factory=list)

    def to_dict(self, max_occurrences: int = 200) -> dict[str, object]:
        out = asdict(self)
        out["occurrence_count"] = len(self.occurrences)
        out["occurrences"] = self.occurrences[-max_occurrences:]
        return out


def pattern_id(name: str, params: dict[str, object], dataset: str) -> str:
    blob = json.dumps({"n": name, "p": params, "d": dataset}, sort_keys=True, default=str)
    return "pat_" + hashlib.sha256(blob.encode()).hexdigest()[:16]


def forward_atr_returns(bars: Bars, horizon: int, atr_n: int = 14) -> np.ndarray:
    a = atr(bars, atr_n)
    out = np.full(len(bars), np.nan)
    if len(bars) > horizon:
        with np.errstate(invalid="ignore", divide="ignore"):
            out[:-horizon] = (bars.close[horizon:] - bars.close[:-horizon]) / a[:-horizon]
    return out


def evaluate(
    bars: Bars,
    confirm_idx: np.ndarray,
    direction: int | np.ndarray,
    *,
    horizon: int = 10,
    seed: int = 0,
    n_perm: int = 2000,
    oos_fraction: float = 0.3,
) -> Evidence | None:
    """Return None when there are fewer than MIN_EVENTS usable events.

    ``direction`` is one sign for every event or one sign per event. The null
    keeps the same direction vector and draws random eligible bars, so a
    pattern that is mostly long is compared with random longs, not with zero.
    """
    fwd = forward_atr_returns(bars, horizon)
    eligible = np.flatnonzero(np.isfinite(fwd))
    idx = np.asarray(confirm_idx, dtype=int)
    dirs = np.broadcast_to(np.where(np.asarray(direction) >= 0, 1, -1), idx.shape).astype(float)
    keep = (idx >= 0) & (idx < len(bars))
    idx, dirs = idx[keep], dirs[keep]
    keep = np.isfinite(fwd[idx])
    idx, dirs = idx[keep], dirs[keep]
    if len(idx) < MIN_EVENTS or len(eligible) <= len(idx):
        return None
    sample = dirs * fwd[idx]
    base_all = fwd[eligible]
    base_mean = float(dirs.mean() * base_all.mean())
    # Analytic random-subset null (see stats.random_subset_p); the seeded
    # permutation count is kept as a cross-check in the record.
    p = stats.random_subset_p(fwd[idx], dirs, base_all)
    if n_perm:
        rng = np.random.default_rng(seed)
        observed = abs(sample.mean() - base_mean)
        hits = 0
        for _ in range(n_perm):
            draw = rng.choice(base_all, size=len(idx), replace=False)
            if abs(float(np.mean(dirs * draw)) - base_mean) >= observed:
                hits += 1
        perm_p = (hits + 1) / (n_perm + 1)
    else:
        perm_p = float("nan")
    cut = int(len(bars) * (1 - oos_fraction))
    edges = []
    for mask, bmask in ((idx < cut, eligible < cut), (idx >= cut, eligible >= cut)):
        if mask.any() and bmask.any():
            edges.append(float(sample[mask].mean() - dirs[mask].mean() * base_all[bmask].mean()))
        else:
            edges.append(float("nan"))
    sd = float(np.std(base_all, ddof=1)) or 1.0
    base_hit = float(
        np.mean(dirs > 0) * np.mean(base_all > 0) + np.mean(dirs < 0) * np.mean(base_all < 0)
    )
    return Evidence(
        horizon=horizon,
        direction=int(np.sign(dirs.sum())) or 1,
        n=int(len(idx)),
        mean_fwd_atr=float(sample.mean()),
        baseline_mean_atr=base_mean,
        edge_atr=float(sample.mean() - base_mean),
        hit_rate=float(np.mean(sample > 0)),
        baseline_hit_rate=base_hit,
        p_value=float(p),
        permutation_p=float(perm_p),
        q_value=None,
        ci95=stats.bootstrap_ci(sample, seed=seed, n_boot=1000),
        in_sample_edge=edges[0],
        out_of_sample_edge=edges[1],
        out_of_sample_n=int(np.sum(idx >= cut)),
        adverse_rate=float(np.mean(sample < -1.0)),
        effect_size=float((sample.mean() - base_mean) / sd),
    )


def grade(ev: Evidence | None, alpha: float = 0.05) -> tuple[str, str]:
    """(significance, confidence) after q-values are filled in.

    high:     q < alpha, n >= 100, out-of-sample edge has the same sign
    moderate: q < alpha, n >= 30, out-of-sample edge has the same sign
    low:      p < alpha but fails correction or out-of-sample
    none:     everything else, including too few events
    """
    if ev is None:
        return "insufficient_events", "none"
    q = ev.q_value if ev.q_value is not None else ev.p_value
    same_sign = (
        np.isfinite(ev.out_of_sample_edge)
        and np.sign(ev.out_of_sample_edge) == np.sign(ev.edge_atr)
        and ev.out_of_sample_n >= 5
    )
    if q < alpha and same_sign and ev.n >= 100:
        return "significant_after_correction", "high"
    if q < alpha and same_sign and ev.n >= 30:
        return "significant_after_correction", "moderate"
    if ev.p_value < alpha:
        return "nominal_only", "low"
    return "not_significant", "none"


def apply_correction(records: list[PatternRecord], alpha: float = 0.05) -> None:
    """Benjamini-Hochberg across every record in this batch, then grade."""
    with_ev = [r for r in records if r.evidence is not None]
    qs = stats.benjamini_hochberg([r.evidence.p_value for r in with_ev])  # type: ignore[union-attr]
    for rec, q in zip(with_ev, qs, strict=True):
        rec.evidence.q_value = float(q)  # type: ignore[union-attr]
    for rec in records:
        rec.significance, rec.confidence = grade(rec.evidence, alpha)
        rec.notes.append(
            f"multiple-testing: Benjamini-Hochberg over {len(with_ev)} tests in this batch"
        )
