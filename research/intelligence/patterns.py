"""Autonomous pattern laboratory: patterns without trader names.

Methods (all chosen on the training split, all counted in the correction):

* ``sax``: symbolic shapes of the z-normalised close over the last ``w`` bars
  (piecewise aggregate approximation plus Gaussian breakpoints). The whole
  selection procedure is also re-run under purged k-fold to measure the
  procedure itself, not one lucky word.
* ``dbscan``: density clusters of window embeddings (shape, volatility,
  close location, efficiency); noise points belong to no pattern.
* ``segments``: online piecewise-linear segmentation; a segment is final
  only when the next point breaks the fit, and the pattern is the sequence
  of the last three segment shapes.
* ``precursors``: discretised states that precede unusually large moves
  (magnitude, not direction), and states that precede failed breakouts.

Each candidate becomes a pattern with a dataset-independent DNA (definition,
features, algorithm, version) and a dataset-specific validation.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

import numpy as np

from research.discovery import stats
from research.discovery.bars import Bars, dataset_label
from research.discovery.discovery import Split, _edge, chrono_split
from research.discovery.evidence import forward_atr_returns
from research.discovery.features import atr, efficiency_ratio, rsi
from research.intelligence import candles, validation

VERSION = "9.1"
BREAKPOINTS = {3: [-0.43, 0.43], 4: [-0.674, 0.0, 0.674], 5: [-0.84, -0.25, 0.25, 0.84]}


def dna(
    algorithm: str, rule: dict[str, Any], name: str, definition: str, features: list[str]
) -> dict[str, Any]:
    blob = json.dumps({"a": algorithm, "r": rule}, sort_keys=True, default=str)
    return {
        "pattern_key": "pk_" + hashlib.sha256(blob.encode()).hexdigest()[:16],
        "name": name,
        "algorithm": algorithm,
        "algorithm_version": VERSION,
        "rule": rule,
        "definition": definition,
        "features": features,
    }


# --- SAX motifs ---------------------------------------------------------------
def sax_words(
    close: np.ndarray, window: int = 8, segments: int = 4, alphabet: int = 4
) -> np.ndarray:
    """Word for the window ending at each bar ('' before the first full window)."""
    n = len(close)
    out = np.full(n, "", dtype=object)
    if n < window or window % segments:
        return out
    w = np.lib.stride_tricks.sliding_window_view(close, window)
    mu = w.mean(axis=1, keepdims=True)
    sd = w.std(axis=1, keepdims=True)
    z = np.where(sd > 0, (w - mu) / np.where(sd > 0, sd, 1), 0.0)
    paa = z.reshape(len(z), segments, window // segments).mean(axis=2)
    sym = np.digitize(paa, BREAKPOINTS[alphabet])
    letters = np.array(list("abcde"))[sym]
    out[window - 1 :] = ["".join(r) for r in letters]
    return out


def _sax_select(
    words: np.ndarray, fwd: np.ndarray, mask: np.ndarray, min_support: int
) -> dict[str, float]:
    """Word -> direction chosen from rows in ``mask`` only."""
    picks = {}
    for word in np.unique(words[mask & (words != "")]):
        rows = np.flatnonzero(mask & (words == word) & np.isfinite(fwd))
        if len(rows) >= min_support:
            picks[str(word)] = 1.0 if fwd[rows].mean() >= 0 else -1.0
    return picks


def sax_candidates(
    bars: Bars,
    split: Split,
    fwd: np.ndarray,
    *,
    window: int = 8,
    segments: int = 4,
    alphabet: int = 4,
    min_support: int = 40,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    words = sax_words(bars.close, window, segments, alphabet)
    train = np.zeros(len(bars), dtype=bool)
    train[split.train] = True
    out = []
    for word, sign in _sax_select(words, fwd, train, min_support).items():
        idx = np.flatnonzero(words == word)
        d = dna(
            "patterns.sax",
            {"window": window, "segments": segments, "alphabet": alphabet, "word": word},
            f"motif_{word}_w{window}",
            f"z-normalised close over the last {window} bars, averaged into {segments} segments, "
            f"symbols by N(0,1) breakpoints {BREAKPOINTS[alphabet]} spell '{word}'",
            ["close"],
        )
        out.append({"dna": d, "idx": idx, "dirs": np.full(len(idx), sign), "complexity": segments})
    # Purged k-fold of the *procedure*: select words on the other folds,
    # measure them on the held-out fold.
    folds = []
    for train_mask, fold in validation.purged_kfold(split.validation.stop, 5, split.embargo):
        full_mask = np.zeros(len(bars), dtype=bool)
        full_mask[: len(train_mask)] = train_mask
        picks = _sax_select(words, fwd, full_mask, min_support)
        edges = []
        for word, sign in picks.items():
            idx = np.flatnonzero(words == word)
            e, n = _edge(fwd, idx, np.full(len(idx), sign), fold)
            if n >= 5 and np.isfinite(e):
                edges.append(e)
        folds.append(
            {
                "fold": [fold.start, fold.stop],
                "words": len(picks),
                "mean_edge_atr": float(np.mean(edges)) if edges else None,
            }
        )
    vals = [f["mean_edge_atr"] for f in folds if f["mean_edge_atr"] is not None]
    cv = {
        "method": "purged 5-fold: words and directions chosen on the other folds",
        "folds": folds,
        "mean_out_of_fold_edge_atr": float(np.mean(vals)) if vals else None,
        "positive_folds": int(sum(v > 0 for v in vals)),
    }
    return out, cv


# --- DBSCAN states -------------------------------------------------------------
def embeddings(bars: Bars, window: int = 12, segments: int = 4) -> np.ndarray:
    c = bars.close
    n = len(c)
    emb = np.full((n, segments + 3), np.nan)
    if n < window:
        return emb
    w = np.lib.stride_tricks.sliding_window_view(c, window)
    mu, sd = w.mean(axis=1, keepdims=True), w.std(axis=1, keepdims=True)
    z = np.where(sd > 0, (w - mu) / np.where(sd > 0, sd, 1), 0.0)
    emb[window - 1 :, :segments] = z.reshape(len(z), segments, window // segments).mean(axis=2)
    a = atr(bars)
    rng = bars.high - bars.low
    with np.errstate(invalid="ignore", divide="ignore"):
        emb[:, segments] = a / c
        emb[:, segments + 1] = np.where(rng > 0, (c - bars.low) / np.where(rng > 0, rng, 1), np.nan)
    emb[:, segments + 2] = efficiency_ratio(c, window)
    return emb


def dbscan(x: np.ndarray, eps: float, min_samples: int) -> np.ndarray:
    """Plain DBSCAN; labels -1 for noise."""
    n = len(x)
    d2 = ((x[:, None, :] - x[None, :, :]) ** 2).sum(axis=2)
    nbrs = [np.flatnonzero(row <= eps * eps) for row in d2]
    core = np.array([len(nb) >= min_samples for nb in nbrs])
    labels = np.full(n, -1)
    cid = 0
    for i in range(n):
        if labels[i] != -1 or not core[i]:
            continue
        stack = [i]
        labels[i] = cid
        while stack:
            j = stack.pop()
            if not core[j]:
                continue
            for k in nbrs[j]:
                if labels[k] == -1:
                    labels[k] = cid
                    stack.append(k)
        cid += 1
    return labels


def dbscan_candidates(
    bars: Bars,
    split: Split,
    fwd: np.ndarray,
    *,
    seed: int = 0,
    sample: int = 2500,
    min_samples: int = 25,
) -> list[dict[str, Any]]:
    emb = embeddings(bars)
    ok = np.isfinite(emb).all(axis=1)
    train_rows = np.flatnonzero(ok[: split.train.stop])
    if len(train_rows) < 200:
        return []
    rng = np.random.default_rng(seed)
    fit = np.sort(rng.choice(train_rows, size=min(sample, len(train_rows)), replace=False))
    mu, sd = emb[fit].mean(axis=0), emb[fit].std(axis=0) + 1e-12
    z = (emb - mu) / sd
    xf = z[fit]
    d2 = ((xf[:, None, :] - xf[None, :, :]) ** 2).sum(axis=2)
    kth = np.sqrt(np.sort(d2, axis=1)[:, min_samples])
    eps = float(np.percentile(kth, 30))
    labels = dbscan(xf, eps, min_samples)
    cores = {c: xf[labels == c] for c in set(labels.tolist()) if c >= 0}
    out = []
    full = np.full(len(bars), -1)
    rows = np.flatnonzero(ok)
    for c, pts in cores.items():
        if len(pts) < min_samples:
            continue
        # Assign every bar within eps of a cluster member (the rule is the
        # cluster's member set plus eps; it is fixed after training).
        for start in range(0, len(rows), 4000):
            chunk = rows[start : start + 4000]
            dist = np.sqrt(((z[chunk][:, None, :] - pts[None]) ** 2).sum(axis=2)).min(axis=1)
            sel = chunk[(dist <= eps) & (full[chunk] == -1)]
            full[sel] = c
    centers = {}
    for c, pts in cores.items():
        idx = np.flatnonzero(full == c)
        tr = idx[(idx < split.train.stop) & np.isfinite(fwd[idx])]
        if len(tr) < 40:
            continue
        sign = 1.0 if fwd[tr].mean() >= 0 else -1.0
        centers[c] = (pts.mean(axis=0) * sd + mu).round(4).tolist()
        d = dna(
            "patterns.dbscan",
            {
                "cluster": int(c),
                "eps": round(eps, 6),
                "fit_rows": int(len(fit)),
                "seed": seed,
                "center": centers[c],
            },
            f"state_cluster_{c}_s{seed}",
            "within eps (standardised on train) of a DBSCAN cluster of [4-segment shape of "
            "the last 12 closes, NATR14, close location, ER12]; cluster centre recorded in "
            "the rule",
            ["close", "high", "low"],
        )
        out.append({"dna": d, "idx": idx, "dirs": np.full(len(idx), sign), "complexity": 7})
    return out


# --- online segmentation --------------------------------------------------------
def online_segments(
    close: np.ndarray, a: np.ndarray, max_rmse_atr: float = 0.5, max_len: int = 60
) -> list[dict[str, Any]]:
    """Segments [start, end] that are final at ``known`` (the bar that broke
    the linear fit). Only past bars decide a segment's end."""
    out = []
    s = 0
    n = len(close)
    i = s + 2
    while i < n:
        seg = close[s : i + 1]
        x = np.arange(len(seg), dtype=float)
        slope, inter = np.polyfit(x, seg, 1) if len(seg) >= 2 else (0.0, seg[0])
        rmse = float(np.sqrt(np.mean((seg - (slope * x + inter)) ** 2)))
        unit = a[i] if np.isfinite(a[i]) and a[i] > 0 else None
        if unit is not None and (rmse > max_rmse_atr * unit or len(seg) > max_len):
            e = i - 1
            seg = close[s : e + 1]
            x = np.arange(len(seg), dtype=float)
            sl = np.polyfit(x, seg, 1)[0] if len(seg) >= 2 else 0.0
            move = sl * (len(seg) - 1) / unit
            shape = "U" if move >= 1 else ("D" if move <= -1 else "F")
            out.append(
                {"start": s, "end": e, "known": i, "shape": shape + ("L" if len(seg) >= 8 else "S")}
            )
            s = e
            i = s + 2
            continue
        i += 1
    return out


def segment_candidates(
    bars: Bars, split: Split, fwd: np.ndarray, *, min_support: int = 30
) -> list[dict[str, Any]]:
    segs = online_segments(bars.close, atr(bars))
    seqs: dict[str, list[int]] = {}
    for k in range(2, len(segs)):
        key = "-".join(s["shape"] for s in segs[k - 2 : k + 1])
        seqs.setdefault(key, []).append(segs[k]["known"])
    out = []
    for key, idx in seqs.items():
        idx_a = np.array(idx)
        tr = idx_a[(idx_a < split.train.stop) & np.isfinite(fwd[idx_a])]
        if len(tr) < min_support:
            continue
        sign = 1.0 if fwd[tr].mean() >= 0 else -1.0
        d = dna(
            "patterns.segments",
            {"sequence": key, "max_rmse_atr": 0.5, "max_len": 60},
            f"segseq_{key.replace('-', '_')}",
            "online linear segments (break when RMSE > 0.5 ATR or length > 60); shape U/D/F by "
            f"move >= 1 ATR, length S/L at 8 bars; the last three segments read {key}",
            ["close"],
        )
        out.append({"dna": d, "idx": idx_a, "dirs": np.full(len(idx_a), sign), "complexity": 3})
    return out


# --- precursors -----------------------------------------------------------------
def precursor_states(bars: Bars, split: Split) -> dict[str, np.ndarray]:
    """Causal discretised states; tercile cut points come from train only."""
    st = candles.states(bars)
    a = atr(bars)
    with np.errstate(invalid="ignore", divide="ignore"):
        feats = {
            "natr": a / bars.close,
            "er20": efficiency_ratio(bars.close, 20),
            "rsi14": rsi(bars.close, 14),
        }
    for name, x in feats.items():
        tr = x[split.train]
        tr = tr[np.isfinite(tr)]
        if len(tr) < 30:
            continue
        lo, hi = np.percentile(tr, [33.3, 66.7])
        st[f"{name}_low"] = np.nan_to_num(x, nan=np.inf) < lo
        st[f"{name}_high"] = np.nan_to_num(x, nan=-np.inf) > hi
    return st


def precursor_candidates(
    bars: Bars,
    split: Split,
    fwd: np.ndarray,
    *,
    horizon: int = 10,
    quantile: float = 0.9,
    min_support: int = 50,
    min_lift: float = 1.2,
) -> tuple[list[dict[str, Any]], np.ndarray]:
    # Magnitude on a fixed scale fitted on train. Dividing by the current ATR
    # would make "low ATR" look like a precursor of big moves on any series,
    # because a low ATR estimate inflates the ratio mechanically.
    lr = np.full(len(bars), np.nan)
    if len(bars) > horizon:
        lr[:-horizon] = np.log(bars.close[horizon:] / bars.close[:-horizon])
    scale = float(np.nanmedian(np.abs(lr[split.train]))) or 1.0
    mag = np.abs(lr) / scale
    tr_mag = mag[split.train]
    thr = float(np.nanpercentile(tr_mag, quantile * 100)) if np.isfinite(tr_mag).any() else np.inf
    large = mag >= thr
    base_rate = (
        float(np.mean(large[split.train][np.isfinite(tr_mag)]))
        if np.isfinite(tr_mag).any()
        else 0.0
    )
    out = []
    for name, s in precursor_states(bars, split).items():
        rows = np.flatnonzero(s[: split.train.stop] & np.isfinite(mag[: split.train.stop]))
        if len(rows) < min_support or base_rate <= 0:
            continue
        lift = float(np.mean(large[rows]) / base_rate)
        if lift < min_lift:
            continue
        idx = np.flatnonzero(s)
        d = dna(
            "patterns.precursor_large_move",
            {"state": name, "quantile": quantile},
            f"precursor_{name}",
            f"bar state '{name}' (causal; terciles fitted on train) followed by |forward move| "
            f"above the train {int(quantile * 100)}th percentile more often than average; "
            "magnitude = |log return over the horizon| / its train median",
            [name],
        )
        out.append(
            {
                "dna": d,
                "idx": idx,
                "dirs": np.ones(len(idx)),
                "complexity": 1,
                "magnitude": True,
                "train_lift": lift,
            }
        )
    return out, mag


def failed_breakout_precursors(
    bars: Bars, split: Split, structure_events: list[Any], alpha: float = 0.05
) -> list[dict[str, Any]]:
    """States at the break bar that separate failed from confirmed breakouts."""
    breaks = [
        (int(e.context.get("break_index", e.index)), e.name.startswith(("failed", "false")))
        for e in structure_events
        if e.name in ("breakout_bull", "breakout_bear", "failed_breakout_bull", "false_breakdown")
    ]
    if len(breaks) < 40:
        return []
    states = precursor_states(bars, split)
    idx = np.array([b for b, _ in breaks])
    failed = np.array([f for _, f in breaks])
    rows = []
    for name, s in states.items():
        on = s[idx]
        if on.sum() < 10 or (~on).sum() < 10:
            continue
        k1, n1, k2, n2 = (
            int(failed[on].sum()),
            int(on.sum()),
            int(failed[~on].sum()),
            int((~on).sum()),
        )
        p = (k1 + k2) / (n1 + n2)
        se = np.sqrt(p * (1 - p) * (1 / n1 + 1 / n2)) or 1.0
        rows.append(
            {
                "state": name,
                "failed_rate_with": k1 / n1,
                "failed_rate_without": k2 / n2,
                "n_with": n1,
                "p": stats.normal_sf_two_sided((k1 / n1 - k2 / n2) / se),
            }
        )
    qs = stats.benjamini_hochberg([r["p"] for r in rows]) if rows else []
    for r, q in zip(rows, qs, strict=True):
        r["q"] = float(q)
        r["significant"] = q < alpha
    return sorted(rows, key=lambda r: r["q"])


def dedupe(cands: list[dict[str, Any]], threshold: float = 0.7) -> None:
    """Mark a candidate as a duplicate when its events overlap (Jaccard) a
    simpler candidate's events; the simpler one is kept."""
    order = sorted(range(len(cands)), key=lambda i: (cands[i]["complexity"], -len(cands[i]["idx"])))
    kept: list[int] = []
    for i in order:
        a = set(cands[i]["idx"].tolist())
        dup = None
        for j in kept:
            b = set(cands[j]["idx"].tolist())
            if a and b and len(a & b) / len(a | b) >= threshold:
                dup = cands[j]["dna"]["pattern_key"]
                break
        cands[i]["duplicate_of"] = dup
        if dup is None:
            kept.append(i)


METHODS = ("sax", "dbscan", "segments", "precursors")


def discover(
    bars: Bars,
    *,
    methods: tuple[str, ...] | list[str] = METHODS,
    horizon: int = 10,
    seed: int = 0,
    split: Split | None = None,
    regime_labels: np.ndarray | None = None,
    structure_events: list[Any] | None = None,
) -> dict[str, Any]:
    split = split or chrono_split(len(bars))
    fwd = forward_atr_returns(bars, horizon)
    cands: list[dict[str, Any]] = []
    procedure_cv = None
    if "sax" in methods:
        c, procedure_cv = sax_candidates(bars, split, fwd)
        cands += c
    if "dbscan" in methods:
        cands += dbscan_candidates(bars, split, fwd, seed=seed)
    if "segments" in methods:
        cands += segment_candidates(bars, split, fwd)
    mag = None
    if "precursors" in methods:
        c, mag = precursor_candidates(bars, split, fwd, horizon=horizon)
        cands += c
    dedupe(cands)
    unique = [c for c in cands if c["duplicate_of"] is None]
    results = []
    for c in unique:
        v = validation.validate(
            bars,
            c["idx"],
            c["dirs"],
            horizon=horizon,
            split=split,
            seed=seed,
            fwd=mag if c.get("magnitude") else fwd,
        )
        results.append(v)
    validation.correct(results)
    label = dataset_label(bars)
    patterns = []
    for c, v in zip(unique, results, strict=True):
        level, reasons = validation.classify(v)
        idx = c["idx"]
        out = fwd if not c.get("magnitude") else mag
        regime_dist: dict[str, Any] = {}
        failing = []
        if regime_labels is not None and len(idx):
            for r in sorted({str(x) for x in regime_labels[idx]}):
                sel = idx[np.array([str(x) == r for x in regime_labels[idx]])]
                vals = (c["dirs"][0] if len(c["dirs"]) else 1) * out[sel]
                vals = vals[np.isfinite(vals)]
                regime_dist[r] = {
                    "share": round(len(sel) / len(idx), 4),
                    "n": int(len(vals)),
                    "mean_outcome_atr": float(vals.mean()) if len(vals) else None,
                }
                if len(vals) >= 20 and v["train"]["edge_atr"] * (vals.mean() - np.nanmean(out)) < 0:
                    failing.append(r)
        sign = int(c["dirs"][0]) if len(c["dirs"]) else 1
        patterns.append(
            {
                "dna": c["dna"],
                "instrument": bars.instrument,
                "timeframe": bars.timeframe,
                "dataset": label,
                "series": bars.series,
                "occurrences": [
                    {"index": int(i), "known_at": int(bars.t[i]) + bars.step} for i in idx[:200]
                ],
                "sample_size": int(len(idx)),
                "evidence": v,
                "evidence_level": level,
                "reasons": reasons,
                "regime_distribution": regime_dist,
                "expected_behavior": (
                    f"|move| over {horizon} bars {v['train']['edge_atr']:+.3f} train-median units "
                    "versus all bars (train)"
                    if c.get("magnitude")
                    else f"{'up' if sign > 0 else 'down'} {v['train']['edge_atr']:+.3f} ATR "
                    f"versus baseline over {horizon} bars (train)"
                ),
                "failure_conditions": [
                    f"regime {r}: outcome against the training edge" for r in failing
                ]
                + [
                    "fails if the out-of-sample edge changes sign",
                    "fails after costs if the edge is below round-trip spread in ATR",
                ],
                "train_lift": c.get("train_lift"),
            }
        )
    return {
        "methods": list(methods),
        "considered": len(cands),
        "duplicates": [
            {"pattern_key": c["dna"]["pattern_key"], "duplicate_of": c["duplicate_of"]}
            for c in cands
            if c["duplicate_of"]
        ],
        "patterns": patterns,
        "procedure_cv": procedure_cv,
        "failed_breakout_precursors": failed_breakout_precursors(
            bars, split, structure_events or []
        ),
        "split": split.to_dict(),
        "ladder": validation.LADDER_RULES,
    }
