"""Statistical safeguards for autonomous discovery.

Reused from earlier phases: Benjamini-Hochberg and Holm, bootstrap
intervals, the probabilistic and deflated Sharpe (``research.discovery.stats``),
purged k-fold and the minimum detectable effect
(``research.intelligence.validation``). Added here:

* BH with an explicit family size, so the number of trials already spent on
  a dataset (from the trial ledger) widens the correction instead of each
  batch being corrected on its own;
* the probability of backtest overfitting (combinatorially symmetric
  cross-validation, Bailey et al. 2016);
* purged and embargoed cross-validation of a selection procedure;
* power, minimum sample size and minimum track-record length.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable
from statistics import NormalDist
from typing import Any

import numpy as np

from research.discovery import stats
from research.intelligence.validation import mde, purged_kfold

_N = NormalDist()


def bh_with_m(pvalues: list[float], m: int | None = None) -> list[float]:
    """BH q-values when the family has ``m`` >= len(pvalues) members; the
    untested members are treated as p = 1, which is the conservative choice."""
    p = np.asarray(pvalues, dtype=float)
    k = len(p)
    if k == 0:
        return []
    m = max(k, int(m or k))
    p = np.where(np.isfinite(p), p, 1.0)
    order = np.argsort(p)
    ranked = p[order] * m / np.arange(1, k + 1)
    q = np.minimum.accumulate(ranked[::-1])[::-1]
    out = np.empty(k)
    out[order] = np.clip(q, 0, 1)
    return out.tolist()


def power(n: int, effect: float, sd: float, alpha: float = 0.05) -> float:
    """Power of a two-sided z test of a mean shift ``effect`` with ``n`` events."""
    if n <= 1 or not np.isfinite(sd) or sd <= 0 or not np.isfinite(effect):
        return 0.0
    z_a = _N.inv_cdf(1 - alpha / 2)
    shift = abs(effect) * math.sqrt(n) / sd
    return float(_N.cdf(shift - z_a) + _N.cdf(-shift - z_a))


def min_sample(effect: float, sd: float, alpha: float = 0.05, target: float = 0.8) -> int | None:
    if not np.isfinite(sd) or sd <= 0 or not effect or not np.isfinite(effect):
        return None
    z = _N.inv_cdf(1 - alpha / 2) + _N.inv_cdf(target)
    return int(math.ceil((z * sd / abs(effect)) ** 2))


def min_track_record(sr: float, skew: float, kurt: float, benchmark: float = 0.0) -> float | None:
    """Minimum track record length (periods) for PSR(benchmark) >= 0.95."""
    if not np.isfinite(sr) or sr <= benchmark:
        return None
    z = _N.inv_cdf(0.95)
    return float(1 + (1 - skew * sr + (kurt - 1) / 4 * sr**2) * (z / (sr - benchmark)) ** 2)


def feasibility(n: int, sd: float, alpha: float = 0.05, target_effect: float = 0.1) -> dict:
    """Can a test with ``n`` events detect ``target_effect`` (ATR units)?"""
    detectable = mde(n, sd, alpha)
    need = min_sample(target_effect, sd, alpha)
    return {
        "n": int(n),
        "outcome_sd": None if not np.isfinite(sd) else float(sd),
        "mde": None if not np.isfinite(detectable) else float(detectable),
        "power_at_target": power(n, target_effect, sd, alpha),
        "required_n_for_target": need,
        "target_effect": target_effect,
        "feasible": bool(n >= 30 and need is not None and n >= need),
    }


def pbo(perf: np.ndarray, splits: int = 8, max_combinations: int = 70) -> dict[str, Any]:
    """Probability of backtest overfitting by CSCV.

    ``perf`` is a (T, N) matrix: per-period returns of N candidate
    configurations. The rows are cut into ``splits`` blocks; for each half
    of the blocks the best in-sample configuration is ranked out of sample.
    PBO is the share of combinations where that configuration falls below
    the out-of-sample median (logit <= 0).
    """
    perf = np.asarray(perf, dtype=float)
    if perf.ndim != 2 or perf.shape[1] < 2 or perf.shape[0] < splits * 4:
        return {"pbo": None, "reason": "need at least 2 configurations and 4 rows per block"}
    perf = np.nan_to_num(perf, nan=0.0)
    blocks = np.array_split(np.arange(perf.shape[0]), splits)
    combos = list(itertools.combinations(range(splits), splits // 2))
    if len(combos) > max_combinations:
        rng = np.random.default_rng(0)
        pick = rng.choice(len(combos), size=max_combinations, replace=False)
        combos = [combos[i] for i in sorted(pick)]

    def sharpe(x: np.ndarray) -> np.ndarray:
        sd = x.std(axis=0, ddof=1)
        return np.where(sd > 0, x.mean(axis=0) / np.where(sd > 0, sd, 1), 0.0)

    logits = []
    degradation = []
    for combo in combos:
        ins = np.concatenate([blocks[i] for i in combo])
        oos = np.concatenate([blocks[i] for i in range(splits) if i not in combo])
        s_in, s_out = sharpe(perf[ins]), sharpe(perf[oos])
        best = int(np.argmax(s_in))
        rank = (np.argsort(np.argsort(s_out))[best] + 1) / (perf.shape[1] + 1)
        logits.append(math.log(rank / (1 - rank)))
        degradation.append((float(s_in[best]), float(s_out[best])))
    logits_a = np.array(logits)
    return {
        "pbo": float(np.mean(logits_a <= 0)),
        "combinations": len(combos),
        "configurations": int(perf.shape[1]),
        "median_logit": float(np.median(logits_a)),
        "in_vs_out_sharpe": {
            "in_sample_mean": float(np.mean([d[0] for d in degradation])),
            "out_of_sample_mean": float(np.mean([d[1] for d in degradation])),
        },
        "method": "CSCV (Bailey, Borwein, Lopez de Prado, Zhu 2016)",
    }


def purged_cv_selection(
    n: int,
    select: Callable[[np.ndarray], Any],
    score: Callable[[Any, slice], float],
    *,
    k: int = 5,
    embargo: int = 20,
) -> dict[str, Any]:
    """Cross-validate a whole selection procedure: ``select`` refits on the
    purged training mask of each fold, ``score`` measures the chosen rule on
    the held-out fold. A procedure that only memorises noise scores ~0."""
    folds = []
    for train_mask, fold in purged_kfold(n, k, embargo):
        chosen = select(train_mask)
        folds.append({"fold": [fold.start, fold.stop], "score": float(score(chosen, fold))})
    vals = np.array([f["score"] for f in folds if np.isfinite(f["score"])])
    return {
        "folds": folds,
        "mean": float(vals.mean()) if len(vals) else None,
        "positive_share": float(np.mean(vals > 0)) if len(vals) else None,
        "embargo": embargo,
    }


def bootstrap(values: np.ndarray, seed: int = 0) -> list[float] | None:
    v = np.asarray(values, dtype=float)
    v = v[np.isfinite(v)]
    if len(v) < 5:
        return None
    lo, hi = stats.bootstrap_ci(v, seed=seed, n_boot=1000)
    return [lo, hi]


def deflated_sharpe(returns: np.ndarray, trials: int, sr_var: float) -> dict[str, Any]:
    r = np.asarray(returns, dtype=float)
    r = r[np.isfinite(r)]
    if len(r) < 10 or r.std(ddof=1) == 0:
        return {"dsr": None, "reason": "fewer than 10 returns or no variation"}
    sr = float(r.mean() / r.std(ddof=1))
    sk, ku = stats.skew_kurt(r)
    return {
        "per_period_sharpe": sr,
        "dsr": float(stats.deflated_sharpe(sr, len(r), sk, ku, max(1, trials), sr_var)),
        "psr": float(stats.probabilistic_sharpe(sr, len(r), sk, ku)),
        "trials": int(trials),
        "min_track_record": min_track_record(sr, sk, ku),
    }
