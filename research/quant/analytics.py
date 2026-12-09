"""Performance, risk and evidence analytics over Phase 08 backtest results.

The backtester, the statistics and the adversarial suite are reused from
``research.discovery``. This module only summarises their output and labels
the evidence. Statistical support does not establish profitability or
tradability; tradability is never assessed here.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from research.discovery import stats
from research.discovery.backtest import BacktestResult

EVIDENCE_LABELS = (
    "insufficient_evidence",
    "exploratory",
    "statistically_supported",
    "out_of_sample_validated",
    "robust_under_adversarial_testing",
)
MIN_TRADES = 30
ALPHA = 0.05
DSR_PASS = 0.95


def periods_per_year(session: str, step_seconds: int) -> float:
    """Bars per year: crypto trades every day, the FX week has about 260 days."""
    days = 365.0 if session == "crypto_24x7" else 260.0
    return days * 86400 / step_seconds


def _f(x: Any) -> float | None:
    if x is None:
        return None
    x = float(x)
    if math.isnan(x):
        return None
    if math.isinf(x):
        return None
    return round(x, 6)


def _bar_returns(res: BacktestResult) -> np.ndarray:
    eq = res.equity[np.isfinite(res.equity)]
    if len(eq) < 2:
        return np.zeros(0)
    return np.diff(eq) / eq[:-1]


def performance(
    res: BacktestResult,
    *,
    t: np.ndarray,
    session: str,
    step_seconds: int,
    gross: BacktestResult | None = None,
) -> dict[str, Any]:
    per_year = periods_per_year(session, step_seconds)
    rets = _bar_returns(res)
    eq = res.equity[np.isfinite(res.equity)]
    pnl = np.array([tr.pnl for tr in res.trades])
    r_mult = np.array([tr.r_multiple for tr in res.trades])
    wins, losses = pnl[pnl > 0], pnl[pnl < 0]
    a, b = res.start_index, res.start_index + len(res.equity)
    span_s = float(t[min(b, len(t)) - 1] - t[a]) if b - a > 1 else 0.0
    years = span_s / (365.25 * 86400)
    net = float(eq[-1] / res.initial_equity - 1) if len(eq) else 0.0
    max_dd = stats.max_drawdown(np.concatenate(([res.initial_equity], eq))) if len(eq) else 0.0
    cagr = None
    cagr_note = ""
    if years >= 1.0 and net > -1:
        cagr = (1 + net) ** (1 / years) - 1
    else:
        cagr_note = f"window is {years:.2f} years; CAGR is not annualised from less than one year"
    peak_money = max_dd * float(np.max(eq)) if len(eq) else 0.0
    out = {
        "net_return": _f(net),
        "gross_return": _f(gross.metrics["total_return"]) if gross is not None else None,
        "gross_definition": "same rules with zero spread, slippage and commission",
        "max_drawdown": _f(max_dd),
        "cagr": _f(cagr),
        "cagr_note": cagr_note,
        "profit_factor": _f(wins.sum() / -losses.sum())
        if len(losses) and losses.sum() < 0
        else None,
        "win_rate": _f(np.mean(pnl > 0)) if len(pnl) else None,
        "average_win": _f(wins.mean()) if len(wins) else None,
        "average_loss": _f(losses.mean()) if len(losses) else None,
        "expectancy": _f(pnl.mean()) if len(pnl) else None,
        "expectancy_r": _f(r_mult.mean()) if len(r_mult) else None,
        "sharpe": _f(stats.sharpe(rets, per_year)),
        "sortino": _f(stats.sortino(rets, per_year)),
        "calmar": _f(cagr / max_dd) if cagr is not None and max_dd > 0 else None,
        "recovery_factor": _f((eq[-1] - res.initial_equity) / peak_money)
        if peak_money > 0
        else None,
        "trades": len(res.trades),
        "trades_per_30_days": _f(len(res.trades) / (span_s / (30 * 86400))) if span_s > 0 else None,
        "exposure": _f(res.metrics.get("exposure")),
        "average_holding_bars": _f(np.mean([tr.bars_held for tr in res.trades]))
        if res.trades
        else None,
        "average_holding_hours": _f(
            np.mean([tr.bars_held for tr in res.trades]) * step_seconds / 3600
        )
        if res.trades
        else None,
        "long_trades": sum(1 for tr in res.trades if tr.direction > 0),
        "short_trades": sum(1 for tr in res.trades if tr.direction < 0),
        "annualisation_bars_per_year": round(per_year, 2),
        "window_years": round(years, 4),
    }
    return out


def _drawdown_series(eq: np.ndarray) -> np.ndarray:
    peak = np.maximum.accumulate(eq)
    return (peak - eq) / np.where(peak == 0, 1, peak)


def risk(
    res: BacktestResult, *, session: str, step_seconds: int, instrument: str
) -> dict[str, Any]:
    per_year = periods_per_year(session, step_seconds)
    rets = _bar_returns(res)
    eq = res.equity[np.isfinite(res.equity)]
    pnl = np.array([tr.pnl for tr in res.trades])
    dd = _drawdown_series(eq) if len(eq) else np.zeros(0)
    longest = cur = 0
    for x in dd:
        cur = cur + 1 if x > 0 else 0
        longest = max(longest, cur)
    streak = worst_streak = 0
    for p in pnl:
        streak = streak + 1 if p < 0 else 0
        worst_streak = max(worst_streak, streak)
    v95, es95 = stats.var_cvar(rets, 0.95) if len(rets) else (0.0, 0.0)
    v99, es99 = stats.var_cvar(rets, 0.99) if len(rets) else (0.0, 0.0)
    sk, ku = stats.skew_kurt(rets) if len(rets) else (0.0, 3.0)
    gains = np.sort(pnl[pnl > 0])[::-1]
    top5 = float(gains[:5].sum() / gains.sum()) if gains.sum() > 0 else None
    trade_r = np.array([tr.r_multiple for tr in res.trades])
    return {
        "drawdown_distribution": {
            "max": _f(dd.max()) if len(dd) else None,
            "p50": _f(np.quantile(dd, 0.5)) if len(dd) else None,
            "p90": _f(np.quantile(dd, 0.9)) if len(dd) else None,
            "p99": _f(np.quantile(dd, 0.99)) if len(dd) else None,
            "longest_underwater_bars": int(longest),
        },
        "return_distribution": {
            "bars": int(len(rets)),
            "mean": _f(rets.mean()) if len(rets) else None,
            "std": _f(rets.std(ddof=1)) if len(rets) > 1 else None,
            "skew": _f(sk),
            "kurtosis": _f(ku),
            "quantiles": {
                q: _f(np.quantile(rets, float(q))) for q in ("0.01", "0.05", "0.5", "0.95", "0.99")
            }
            if len(rets)
            else {},
        },
        "trade_r_distribution": {
            q: _f(np.quantile(trade_r, float(q))) for q in ("0.05", "0.25", "0.5", "0.75", "0.95")
        }
        if len(trade_r)
        else {},
        "tail": {
            "var95_per_bar": _f(v95),
            "expected_shortfall95_per_bar": _f(es95),
            "var99_per_bar": _f(v99),
            "expected_shortfall99_per_bar": _f(es99),
        },
        "volatility_annualised": _f(rets.std(ddof=1) * math.sqrt(per_year))
        if len(rets) > 1
        else None,
        "profit_concentration_top5_trades": _f(top5),
        "max_consecutive_losses": int(worst_streak),
        "exposure_by_instrument": {instrument: _f(res.metrics.get("exposure"))},
    }


def trade_pvalue(res: BacktestResult) -> tuple[float, int]:
    """Two-sided one-sample t-test of mean R-multiple against zero."""
    r = np.array([tr.r_multiple for tr in res.trades])
    if len(r) < 3:
        return 1.0, len(r)
    _, p = stats.one_sample_t(r)
    return float(p), len(r)


def deflated(res: BacktestResult, trials: int, sr_var: float) -> dict[str, Any]:
    rets = _bar_returns(res)
    if len(rets) < 3 or rets.std(ddof=1) == 0:
        return {
            "deflated_sharpe_probability": None,
            "trials": trials,
            "reason": "no return variation",
        }
    sr = float(rets.mean() / rets.std(ddof=1))
    sk, ku = stats.skew_kurt(rets)
    return {
        "deflated_sharpe_probability": _f(
            stats.deflated_sharpe(sr, len(rets), sk, ku, max(1, trials), sr_var)
        ),
        "probabilistic_sharpe": _f(stats.probabilistic_sharpe(sr, len(rets), sk, ku)),
        "per_bar_sharpe": _f(sr),
        "trials": trials,
        "trial_sharpe_variance": _f(sr_var),
    }


def per_bar_sharpe(res: BacktestResult) -> float:
    rets = _bar_returns(res)
    if len(rets) < 3 or rets.std(ddof=1) == 0:
        return 0.0
    return float(rets.mean() / rets.std(ddof=1))


def correct(pvalues: list[float]) -> dict[str, list[float]]:
    if not pvalues:
        return {"benjamini_hochberg": [], "holm": []}
    return {"benjamini_hochberg": stats.benjamini_hochberg(pvalues), "holm": stats.holm(pvalues)}


def evidence_label(
    *,
    trades: int,
    q_value: float | None,
    dsr: float | None,
    oos: dict[str, Any] | None = None,
    adversarial: dict[str, Any] | None = None,
    synthetic: bool = False,
) -> dict[str, Any]:
    """The strongest label the numbers support, with every reason recorded."""
    reasons: list[str] = []
    if synthetic:
        return {
            "label": "exploratory",
            "tradability": "not_assessed",
            "reasons": ["synthetic series: not market evidence"],
        }
    if trades < MIN_TRADES:
        return {
            "label": "insufficient_evidence",
            "tradability": "not_assessed",
            "reasons": [f"{trades} trades; at least {MIN_TRADES} are needed"],
        }
    label = "exploratory"
    supported = q_value is not None and q_value < ALPHA and dsr is not None and dsr > DSR_PASS
    if q_value is None or q_value >= ALPHA:
        reasons.append(f"multiple-testing adjusted p {q_value} is not below {ALPHA}")
    if dsr is None or dsr <= DSR_PASS:
        reasons.append(f"deflated Sharpe probability {dsr} is not above {DSR_PASS}")
    if supported:
        label = "statistically_supported"
        if oos is not None:
            if oos.get("passed"):
                label = "out_of_sample_validated"
            else:
                reasons.append(
                    "out-of-sample segment did not confirm: " + str(oos.get("reason", ""))
                )
        if label == "out_of_sample_validated" and adversarial is not None:
            if adversarial.get("verdict") == "survived":
                label = "robust_under_adversarial_testing"
            else:
                reasons.append(
                    "adversarial tests failed: " + ", ".join(adversarial.get("failed", []))
                )
    reasons.append(
        "statistical support is not profitability; costs, capacity and execution "
        "are not assessed for tradability"
    )
    return {"label": label, "tradability": "not_assessed", "reasons": reasons}
