# ruff: noqa: E501  (one descriptive entry per line keeps the catalogue reviewable)
"""Market Science Knowledge System (master intelligence prompt, section 3).

A versioned, structured and extensible catalogue of the nine market-science
domains. Every entry says:

* which data it needs (``data_required``) and whether OHLCV bars alone can
  support it (``inferable_from_ohlcv``);
* its epistemic status: ``definition``, ``method``, ``assumption`` or
  ``hypothesis``;
* its limitations and failure conditions;
* which existing implementation (if any) provides the measurement;
* the ``correlation_group`` for indicators, so correlated indicators are not
  counted as independent evidence.

No entry asserts a market fact as proven. Behavioural explanations and
order-flow interpretations are hypotheses. Descriptions are method
definitions, not fabricated citations or performance claims.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from typing import Any

CATALOG_VERSION = "1.0"

DATA_SOURCES = (
    "ohlcv",
    "volume",
    "quotes",
    "ticks",
    "order_book",
    "fundamentals",
    "macro_calendar",
    "news",
    "sentiment",
    "positioning",
    "exchange_rules",
    "portfolio",
    "execution",
)
EPISTEMIC_STATUSES = ("definition", "method", "assumption", "hypothesis")

_DOMAINS = (
    ("market_structure", "Market structure",
     "Swing structure, trends, regimes, levels, zones and multi-timeframe context."),
    ("price_action", "Price action",
     "Candles, momentum, volatility, rejection, gaps, swings and range behaviour."),
    ("liquidity_order_flow", "Liquidity and order flow",
     "Bid/ask, depth, spread, volume, aggressive flow, absorption and impact."),
    ("technical_analysis", "Technical analysis",
     "Indicators, chart patterns, combinations and their failure conditions."),
    ("quantitative_finance", "Quantitative finance and statistics",
     "Inference, distributions, time series, Bayesian reasoning and overfitting controls."),
    ("fundamental_macro", "Fundamental and macroeconomic analysis",
     "Macro releases, policy, yields, earnings and supply/demand fundamentals."),
    ("behavioral_finance", "Behavioural finance",
     "Behavioural explanations, kept as hypotheses unless measured evidence exists."),
    ("market_microstructure", "Market microstructure",
     "Exchange rules, order types, fees, spread, impact, fills and liquidity limits."),
    ("risk_portfolio", "Risk management and portfolio theory",
     "Sizing, drawdown, tail risk, diversification, leverage and risk of ruin."),
)

_ENTRIES: list[dict[str, Any]] = []


def _mk(
    domain: str,
    slug: str,
    name: str,
    summary: str,
    data: list[str],
    status: str,
    limitations: list[str],
    failures: list[str] | None = None,
    *,
    inferable: bool | None = None,
    implementation: str | None = None,
    group: str | None = None,
) -> None:
    if inferable is None:
        inferable = set(data) <= {"ohlcv", "volume"}
    failures = list(failures or [])
    _ENTRIES.append(
        {
            "id": f"{domain}.{slug}",
            "domain": domain,
            "name": name,
            "summary": summary,
            "data_required": data,
            "inferable_from_ohlcv": bool(inferable),
            "epistemic_status": status,
            "limitations": limitations,
            "failure_conditions": failures,
            "implementation": implementation,
            "correlation_group": group,
        }
    )


# --------------------------------------------------------------- A. structure
D = "market_structure"
_mk(D, "higher_highs_higher_lows", "Higher highs and higher lows",
    "Swing sequence where each confirmed high and low exceeds the previous one.",
    ["ohlcv"], "definition",
    ["Depends on the swing lookback and confirmation rule; different settings label different swings."],
    ["A later bar breaks below the last higher low."], implementation="research.intelligence.structure")
_mk(D, "lower_highs_lower_lows", "Lower highs and lower lows",
    "Swing sequence where each confirmed high and low is below the previous one.",
    ["ohlcv"], "definition",
    ["Depends on the swing lookback and confirmation rule; labels are confirmed after the fact."],
    ["A later bar breaks above the last lower high."], implementation="research.intelligence.structure")
_mk(D, "trend_identification", "Trend identification",
    "Classifies the direction of the confirmed swing sequence or a trend feature.",
    ["ohlcv"], "method",
    ["Any trend label is lagging and timeframe-specific; a trend on one timeframe can be noise on another."],
    ["Price crosses back through the structure that defined the trend."],
    implementation="research.intelligence.structure")
_mk(D, "regime_classification", "Market regime classification",
    "Assigns a documented regime label (trending, range, volatility state) from measured features.",
    ["ohlcv", "volume"], "hypothesis",
    ["Regime labels are estimates; the map from features to labels is a model, not an observed fact.",
     "Low-confidence or insufficient-evidence states must be reported, not forced into a label."],
    ["Features move outside the range used to define the regime or uncertainty stays high."],
    implementation="research.intelligence.regimes")
_mk(D, "break_of_structure", "Break of structure (BOS)",
    "A confirmed close beyond the last structural swing in the trend direction.",
    ["ohlcv"], "method",
    ["Rule-based; a close beyond a swing can be a false break in low liquidity."],
    ["Price closes back inside the prior structure."], implementation="research.intelligence.structure")
_mk(D, "change_of_character", "Change of character (CHoCH)",
    "The first confirmed structure break against the prior trend.",
    ["ohlcv"], "method",
    ["Can occur repeatedly inside a range; needs context and confirmation."],
    ["Structure resumes the prior trend and makes a new extreme."],
    implementation="research.intelligence.structure")
_mk(D, "support_and_resistance", "Support and resistance",
    "Price levels where prior swings or touches cluster.",
    ["ohlcv"], "method",
    ["Levels are constructed from a lookback and touch rule; they are zones, not exact prices."],
    ["Price closes decisively beyond the level."], implementation="research.intelligence.sr")
_mk(D, "supply_and_demand_zones", "Supply and demand zones",
    "Price areas around impulsive moves or order blocks where supply or demand is inferred.",
    ["ohlcv", "volume", "order_book"], "hypothesis",
    ["The inference of resting orders from candles alone is unverified; real depth needs order-book data."],
    ["Price trades through the zone and holds beyond it."], implementation="research.intelligence.zones")
_mk(D, "consolidation_and_distribution", "Consolidation and distribution",
    "A range where price moves sideways; 'distribution' is an interpretive label.",
    ["ohlcv", "volume"], "hypothesis",
    ["Range detection is measurable; calling it accumulation or distribution requires flow evidence."],
    ["Price breaks out of the range and holds outside it."],
    implementation="research.intelligence.regimes")
_mk(D, "accumulation_and_expansion", "Accumulation and expansion",
    "A claimed cycle of quiet absorption followed by a directional move.",
    ["ohlcv", "volume", "order_book"], "hypothesis",
    ["Accumulation cannot be confirmed from OHLCV alone; it needs flow, volume or positioning evidence."],
    ["No expansion follows within the stated window, or the range fails on the other side."])
_mk(D, "breakouts_and_false_breakouts", "Breakouts and false breakouts",
    "A confirmed move beyond a range or level, and its failure to hold.",
    ["ohlcv", "volume"], "method",
    ["Breakout thresholds are arbitrary; low-volume breaks fail more often in many markets (a hypothesis to test)."],
    ["Price returns inside the prior range."], implementation="research.intelligence.structure")
_mk(D, "multi_timeframe_structure", "Multi-timeframe structure",
    "Structure evaluated on several timeframes using only closed higher-timeframe bars.",
    ["ohlcv"], "method",
    ["Higher-timeframe data must be aligned on closed bars only, or future information leaks."],
    ["Aligned higher-timeframe structure changes direction."], implementation="research.intelligence.mtf")

# -------------------------------------------------------------- B. price action
D = "price_action"
_mk(D, "candlestick_analysis", "Candlestick analysis",
    "Reads an OHLC bar's body, wicks and range.",
    ["ohlcv"], "definition",
    ["One candle summarises four prices; it does not show the intrabar path."],
    ["The next bar's path contradicts the candle's implication."], implementation="research.intelligence.candles")
_mk(D, "candle_formations", "Candle formations",
    "Named multi-candle shapes (engulfing, pin bar, inside/outside bar) with fixed rules.",
    ["ohlcv"], "method",
    ["Formation names are definitions; their predictive value must be tested, not assumed."],
    ["The pattern's invalidation level is breached."], implementation="research.intelligence.candles")
_mk(D, "price_momentum", "Price momentum",
    "The speed and persistence of recent price changes.",
    ["ohlcv"], "method",
    ["Momentum measures the past; it can reverse sharply and is correlated with momentum indicators."],
    ["Momentum crosses back through its baseline."], implementation="research.discovery.features")
_mk(D, "volatility_expansion_contraction", "Volatility expansion and contraction",
    "Measured range or return dispersion rising or falling relative to its own history.",
    ["ohlcv"], "method",
    ["Volatility clusters but expansion does not imply direction; realised measures lag."],
    ["Volatility returns inside its prior range."], implementation="research.intelligence.structure")
_mk(D, "rejection_and_acceptance", "Rejection and acceptance",
    "Price probing a level and closing back away from it (rejection) or trading beyond it (acceptance).",
    ["ohlcv"], "method",
    ["Confirmation is only at bar close; wicks alone do not show order flow."],
    ["A later close accepts beyond the level."], implementation="research.intelligence.candles")
_mk(D, "market_gaps", "Market gaps",
    "A bar whose range does not overlap the prior bar's range.",
    ["ohlcv"], "definition",
    ["A gap can be a session boundary or a data gap; data quality checks must exclude missing bars."],
    ["Price trades back through the gap."], implementation="research.intelligence.candles")
_mk(D, "price_displacement", "Price displacement",
    "An impulsive move that leaves a visible imbalance or fair value gap.",
    ["ohlcv"], "method",
    ["Displacement thresholds are rule-based; the gap's fill is not guaranteed."],
    ["Price fills the gap and continues through it."], implementation="research.intelligence.structure")
_mk(D, "swing_analysis", "Swing analysis",
    "Confirmed pivot highs and lows with a fixed lookback and confirmation bar.",
    ["ohlcv"], "method",
    ["Pivots are confirmed only after the lookback; the last swing is provisional until confirmed."],
    ["A new extreme replaces the provisional swing."], implementation="research.intelligence.structure")
_mk(D, "range_behavior", "Range behaviour",
    "Price oscillation between a measured high and low, including contraction and expansion.",
    ["ohlcv"], "method",
    ["Range edges depend on the window; breakout vs range is always a matter of threshold."],
    ["A confirmed close outside the range."], implementation="research.intelligence.structure")
_mk(D, "trend_continuation_and_reversal", "Trend continuation and reversal",
    "Whether a pullback resumes the prior trend or starts a new one.",
    ["ohlcv"], "hypothesis",
    ["Continuation and reversal are outcome labels; describing them in advance is a prediction to test."],
    ["The prior trend extreme is exceeded (continuation) or the reversal fails."])

# --------------------------------------------------- C. liquidity & order flow
D = "liquidity_order_flow"
_mk(D, "bid_ask_behavior", "Bid and ask behaviour",
    "Quoted bid and ask prices and the way they change.",
    ["quotes", "ticks"], "method",
    ["OHLCV candles do not contain bid or ask; quotes are required."],
    ["The quote stream stops or becomes stale."])
_mk(D, "order_book_depth", "Order book depth",
    "Resting limit orders at each price level of the order book.",
    ["order_book", "ticks"], "method",
    ["Depth is not inferable from OHLCV candles; snapshot depth can also be spoofed or cancelled."],
    ["The book changes before the price reaches the level."])
_mk(D, "spread_analysis", "Spread analysis",
    "The difference between the best ask and best bid, measured from quotes or tick data.",
    ["quotes", "ticks"], "method",
    ["Never derive spread from OHLCV candles. A fixed spread is a labelled assumption, a measured spread needs quotes."],
    ["The quote stream is stale or the spread regime changes."], implementation="research.quant.microstructure")
_mk(D, "liquidity_concentration", "Liquidity concentration",
    "The share of visible liquidity clustered at nearby price levels.",
    ["order_book", "ticks"], "method",
    ["Needs order-book snapshots; price sweeps alone do not show resting liquidity."],
    ["Hidden or refreshed orders absorb the flow."])
_mk(D, "volume_analysis", "Volume analysis",
    "Traded volume and its deviation from its own recent distribution.",
    ["volume", "ohlcv"], "method",
    ["Volume depends on the venue and contract; crypto and FX venue volume are not comparable."],
    ["Volume dries up or the feed reports zero volume on active bars."],
    implementation="research.discovery.features", inferable=True)
_mk(D, "aggressive_buying_selling", "Aggressive buying and selling",
    "Market orders that take liquidity on the bid or ask side.",
    ["ticks", "order_book", "quotes"], "method",
    ["Not known from OHLCV candles. Exchange taker-buy volume or signed tick data is required."],
    ["The signed-flow classification method changes or the venue stops reporting it."],
    implementation="research.quant.microstructure")
_mk(D, "order_flow_imbalance", "Order flow imbalance",
    "The difference between aggressive buying and selling over a window.",
    ["ticks", "order_book"], "method",
    ["Needs quote/order-book or exchange aggressor flags; a candle-based proxy is only a hypothesis."],
    ["The imbalance measure flips sign."], implementation="research.quant.microstructure")
_mk(D, "absorption", "Absorption",
    "Large aggressive flow that moves price little, suggesting replenishing limits.",
    ["ticks", "order_book"], "method",
    ["Requires trade and quote data; candles cannot distinguish absorption from a quiet market."],
    ["Price moves sharply with the next flow."])
_mk(D, "market_impact", "Market impact",
    "The price change caused by executing a given order size.",
    ["ticks", "order_book", "execution"], "method",
    ["Needs sizes and quote responses; OHLCV alone cannot estimate it reliably."],
    ["Liquidity changes or the order is split across venues."])
_mk(D, "slippage", "Slippage",
    "The difference between an intended execution price and the achieved price.",
    ["execution", "ticks", "quotes"], "method",
    ["Only recorded executions or tick replay with a stated fill rule measure it."],
    ["The fill model or latency assumption changes."], implementation="research.trading.replay")
_mk(D, "liquidity_sweeps", "Liquidity sweeps",
    "A price move through a prior swing or level that reverses quickly.",
    ["ohlcv", "volume"], "method",
    ["A sweep is a price-behaviour proxy for taking liquidity; actual resting orders are not observed without depth data."],
    ["Price holds beyond the swept level."], implementation="research.intelligence.liquidity", inferable=True)

# ------------------------------------------------------- D. technical analysis
D = "technical_analysis"
_mk(D, "moving_averages", "Moving averages (SMA, EMA)",
    "The mean of the last n closes (SMA) or an exponentially weighted mean (EMA).",
    ["ohlcv"], "method",
    ["Lagging by construction; whipsaws in ranges; correlated with other trend indicators."],
    ["Price crosses the average back and forth without trend."],
    implementation="research.discovery.features", group="trend")
_mk(D, "rsi", "Relative Strength Index (RSI)",
    "A bounded oscillator from average gains and losses over n bars.",
    ["ohlcv"], "method",
    ["Lagging and regime-dependent; overbought or oversold is not a reversal signal by itself; correlated with momentum indicators."],
    ["RSI re-enters its middle band."], implementation="research.discovery.features.rsi", group="momentum")
_mk(D, "macd", "MACD",
    "The difference of two EMAs with a signal line and histogram.",
    ["ohlcv"], "method",
    ["Made of moving averages, so it is correlated with trend indicators and lags turning points."],
    ["The histogram crosses zero back."], implementation="research.discovery.features.macd", group="trend")
_mk(D, "atr", "Average True Range (ATR)",
    "A smoothed measure of bar range including gaps.",
    ["ohlcv"], "method",
    ["Lagging; underestimates gap risk; correlated with other volatility measures."],
    ["Realised range stays below the ATR estimate."],
    implementation="research.discovery.features.atr", group="volatility")
_mk(D, "bollinger_bands", "Bollinger Bands",
    "A moving average with upper and lower bands at k rolling standard deviations.",
    ["ohlcv"], "method",
    ["Assumes a stable local mean and variance; touch of a band is not a reversal signal; correlated with volatility and trend indicators."],
    ["Price closes outside the bands and volatility expands."],
    implementation="research.discovery.features.bollinger", group="volatility")
_mk(D, "vwap", "Volume-weighted average price (VWAP)",
    "The session-anchored average price weighted by volume.",
    ["ohlcv", "volume"], "method",
    ["Depends on reliable venue volume and the session definition; resets each session in this repository."],
    ["The session resets or volume data is missing."],
    implementation="research.discovery.features.vwap", group="volume_price", inferable=True)
_mk(D, "volume_indicators", "Volume indicators",
    "Measures such as on-balance volume and volume z-scores.",
    ["volume", "ohlcv"], "method",
    ["Dependent on volume quality and venue; correlated with other volume measures."],
    ["Volume data is missing or stale."], implementation="research.discovery.features", group="volume",
    inferable=True)
_mk(D, "momentum_indicators", "Momentum indicators",
    "Rate of change or momentum over n bars.",
    ["ohlcv"], "method",
    ["Lagging and correlated with RSI; can whipsaw in ranges."],
    ["Momentum crosses back through zero."], implementation="research.discovery.features.roc",
    group="momentum")
_mk(D, "trend_indicators", "Trend indicators",
    "Measures such as the slope of a moving average or an efficiency ratio.",
    ["ohlcv"], "method",
    ["Lagging; correlated with moving averages and MACD; ranges give false trend readings."],
    ["Efficiency ratio falls and the slope flattens."],
    implementation="research.discovery.features.efficiency_ratio", group="trend")
_mk(D, "volatility_indicators", "Volatility indicators",
    "Realised return dispersion, band width or range ratios.",
    ["ohlcv"], "method",
    ["Overlapping definitions measure largely the same thing; correlated with ATR and Bollinger Bands."],
    ["Volatility mean-reverts below the estimate."],
    implementation="research.discovery.features.rolling_std", group="volatility")
_mk(D, "chart_patterns", "Chart patterns",
    "Named price shapes with explicit definitions and detection rules.",
    ["ohlcv"], "method",
    ["Pattern names are human labels; selected after seeing the chart, they suffer selection bias."],
    ["The pattern's invalidation boundary is crossed."], implementation="research.discovery.chart",
    group="price_structure")
_mk(D, "indicator_combinations", "Indicator combinations",
    "Combining indicators after removing correlated copies.",
    ["ohlcv", "volume"], "method",
    ["Correlated indicators (for example RSI, ROC and MACD momentum) are not independent evidence; count groups, not indicators."],
    ["The groups disagree or the combination is fitted to the sample."],
    implementation="research.knowledge.catalog.independent_groups")

# ------------------------------------------------- E. quantitative finance
D = "quantitative_finance"
_mk(D, "probability_theory", "Probability theory",
    "Rules for combining uncertainty about events and returns.",
    ["ohlcv"], "method",
    ["Model probabilities are assumptions unless calibrated against outcomes."],
    ["Calibration tests reject the stated probabilities."])
_mk(D, "statistical_inference", "Statistical inference",
    "Estimating population properties from a finite sample with uncertainty.",
    ["ohlcv"], "method",
    ["Serial dependence and overlapping labels shrink the effective sample size."],
    ["The sample or sampling assumptions change."])
_mk(D, "hypothesis_testing", "Hypothesis testing",
    "A pre-specified null and alternative with a decision rule.",
    ["ohlcv"], "method",
    ["A p-value is not the probability that the hypothesis is true; tests must be fixed before outcomes are read."],
    ["The test was chosen after looking at the data."], implementation="research.intelligence.hypotheses")
_mk(D, "confidence_intervals", "Confidence intervals",
    "An interval estimate that quantifies sampling uncertainty.",
    ["ohlcv"], "method",
    ["Intervals assume a sampling model; bootstrap intervals need serial dependence handling."],
    ["Out-of-sample values fall repeatedly outside the interval."],
    implementation="research.discovery.stats")
_mk(D, "distribution_analysis", "Distribution analysis",
    "Shape of returns: tails, skew and kurtosis.",
    ["ohlcv"], "method",
    ["Financial returns are heavy-tailed; normal assumptions understate tail risk."],
    ["A regime change alters the tail shape."])
_mk(D, "correlation_and_covariance", "Correlation and covariance",
    "Co-movement measures between series.",
    ["ohlcv"], "method",
    ["Correlation is not causation and is unstable over time; overlapping windows inflate significance."],
    ["Correlation breaks down out of sample."], implementation="research.intelligence.crossmarket")
_mk(D, "regression", "Regression",
    "Fits a relationship between variables with explicit functional form.",
    ["ohlcv"], "method",
    ["Omitted variables, multicollinearity and outliers can drive the fit; it does not establish causation."],
    ["Out-of-sample fit collapses."])
_mk(D, "time_series_analysis", "Time-series analysis",
    "Methods for ordered, dependent observations.",
    ["ohlcv"], "method",
    ["Order and autocorrelation must be modelled; shuffling destroys the dependence structure."],
    ["Stationarity or dependence structure changes."])
_mk(D, "autocorrelation", "Autocorrelation",
    "Correlation of a series with its own lags.",
    ["ohlcv"], "method",
    ["Small autocorrelations can be statistically detectable yet too small to trade after costs."],
    ["Lag correlation changes sign out of sample."], implementation="research.amqi_x.rigor")
_mk(D, "stationarity", "Stationarity",
    "A series whose distribution does not drift over time.",
    ["ohlcv"], "method",
    ["Many price series are non-stationary; returns are more stationary than levels but still regime-dependent."],
    ["Structural breaks or unit-root tests reject stationarity."])
_mk(D, "volatility_modeling", "Volatility modelling",
    "Models of time-varying volatility such as GARCH-style processes.",
    ["ohlcv"], "method",
    ["Model choice and parameter instability matter; past volatility does not bound future losses."],
    ["Residual diagnostics show remaining dependence."])
_mk(D, "monte_carlo_simulation", "Monte Carlo simulation",
    "Repeated simulation from a stated data-generating process with a fixed seed.",
    ["ohlcv"], "method",
    ["Results are conditional on the assumed process; a seed makes runs reproducible, not the model correct."],
    ["The simulated distribution differs from realised outcomes."],
    implementation="research.discovery.stats")
_mk(D, "bayesian_reasoning", "Bayesian reasoning",
    "Updates prior odds with likelihood ratios from recorded evidence.",
    ["ohlcv"], "method",
    ["Posterior odds depend on the prior and on likelihood ratios that must be justified; a small p-value is only a bound."],
    ["Prior or likelihood assumptions are unstated or data-dependent."],
    implementation="research.infinity.hypothesis")
_mk(D, "multiple_testing_correction", "Multiple-testing correction",
    "Controls false discoveries across many tests (for example Benjamini-Hochberg or Holm).",
    ["ohlcv"], "method",
    ["The correction family must include every trial actually run, including repeats and failed runs."],
    ["The family is undercounted or chosen after the results."], implementation="research.amqi_x.rigor")
_mk(D, "statistical_significance", "Statistical significance",
    "A result unlikely under the null at a stated error rate.",
    ["ohlcv"], "method",
    ["Significance is not profitability, effect size or causality; large samples make tiny effects significant."],
    ["The effect vanishes out of sample or after costs."])
_mk(D, "robustness_testing", "Robustness testing",
    "Checks that a result survives perturbations and adversarial variants.",
    ["ohlcv"], "method",
    ["A robustness suite covers only the perturbations it contains."],
    ["Any perturbation removes the effect."], implementation="research.discovery.adversarial")
_mk(D, "parameter_sensitivity", "Parameter sensitivity",
    "How results change across neighbouring parameter values.",
    ["ohlcv"], "method",
    ["A flat surface can still be overfit if the whole grid was searched on the same data."],
    ["Performance exists only at one isolated setting."], implementation="research.infinity.sensitivity")
_mk(D, "overfitting_detection", "Overfitting detection",
    "Controls such as out-of-sample tests, purged CV and the deflated Sharpe ratio.",
    ["ohlcv"], "method",
    ["No test proves absence of overfitting; hidden trials defeat the correction."],
    ["Selection used test data or trials are missing from the ledger."],
    implementation="research.trading.validation")
_mk(D, "economic_vs_statistical_significance", "Economic vs statistical significance",
    "Separates a statistically detectable effect from one that survives costs and risk.",
    ["ohlcv", "execution"], "method",
    ["Needs measured or explicitly labelled costs and realistic execution; significance alone is not tradability."],
    ["Costs erase the edge or drawdown is unacceptable."])

# ----------------------------------------------------- F. fundamental & macro
D = "fundamental_macro"
_mk(D, "inflation", "Inflation",
    "Measured change in a price index (CPI, PPI or deflator) for a stated economy.",
    ["fundamentals"], "method",
    ["Use only point-in-time values: publication time, availability time, market and source are required; revisions change history."],
    ["A revision or a different index definition changes the reading."])
_mk(D, "interest_rates", "Interest rates",
    "Policy rates and market yields for a stated currency and tenor.",
    ["fundamentals"], "method",
    ["Policy decisions are scheduled but their timing and surprise need the calendar; avoid using later revisions."],
    ["The rate path moves against the observation."])
_mk(D, "central_bank_policy", "Central bank policy",
    "Official decisions, statements and policy stance.",
    ["macro_calendar", "news"], "method",
    ["Statements are qualitative; record source, publication time and availability time; do not use leaked or later-known text."],
    ["Later official minutes contradict the recorded interpretation."])
_mk(D, "employment_data", "Employment data",
    "Labour-market releases such as payrolls and unemployment.",
    ["fundamentals", "macro_calendar"], "method",
    ["Frequently revised; use the vintage available at the decision time and record the market."],
    ["Revisions change the direction of the release."])
_mk(D, "gdp", "Gross domestic product",
    "Measured output growth for a stated economy and period.",
    ["fundamentals"], "method",
    ["Released with a lag and revised; availability time, not the reference period end, decides when it can be used."],
    ["Revisions change the reading."])
_mk(D, "monetary_policy", "Monetary policy",
    "Central-bank actions and stance on money, rates and liquidity.",
    ["macro_calendar", "fundamentals"], "method",
    ["Policy effects are lagged and confounded with other events; timing must come from availability timestamps."],
    ["Policy shifts against the stated expectation."])
_mk(D, "fiscal_policy", "Fiscal policy",
    "Government spending, taxation and borrowing decisions.",
    ["news", "macro_calendar", "fundamentals"], "method",
    ["Announcements and implementation differ; record the official source and availability time."],
    ["The announced measure is revised or not implemented."])
_mk(D, "currency_strength", "Currency strength",
    "Relative performance of currencies, usually measured against a basket or cross rates.",
    ["ohlcv"], "method",
    ["Basket choice and base currency change the reading; it is a derived measure, not a fundamental fact."])
_mk(D, "bond_yields", "Bond yields",
    "Market yields on government or corporate bonds by maturity.",
    ["fundamentals", "quotes"], "method",
    ["Yield curves need clean tenor data and a stated quote time; missing data must not be filled with a zero."],
    ["The curve inverts or the data source becomes stale."])
_mk(D, "economic_calendar", "Economic calendars",
    "Scheduled release times, consensus and actual values.",
    ["macro_calendar"], "method",
    ["Scheduled times and consensus are vendor data; record the source and the timestamp of each value. Never use later actuals before release."],
    ["The release is delayed or the schedule changes."])
_mk(D, "corporate_earnings", "Corporate earnings",
    "Reported revenue, profit and guidance for a listed company.",
    ["fundamentals", "news"], "method",
    ["Record the report time and availability time; pre-announcements and restatements affect history."],
    ["A restatement changes the figures."])
_mk(D, "financial_statements", "Financial statements",
    "Balance sheet, income statement and cash-flow statement of an entity.",
    ["fundamentals"], "method",
    ["Accounting definitions, reporting lag and restatements matter; use the version available at the decision time."],
    ["Restatement or a change in accounting basis."])
_mk(D, "supply_and_demand_fundamentals", "Supply and demand fundamentals",
    "Physical or economic supply, demand, inventories and flows for a market.",
    ["fundamentals", "news"], "hypothesis",
    ["Data coverage is often partial and revised; the causal link from a fundamental balance to price is a hypothesis to test."],
    ["Price moves against the implied balance for longer than the thesis horizon."])
_mk(D, "geopolitical_events", "Geopolitical and economic events",
    "Wars, sanctions, elections and policy shocks that may affect markets.",
    ["news", "macro_calendar"], "hypothesis",
    ["Event classification and timing are uncertain; impact attribution is a hypothesis, not a fact."],
    ["Markets show no measurable reaction or the event is revised."])

# ------------------------------------------------------ G. behavioural finance
D = "behavioral_finance"
_BLIMIT = ["Behavioural explanations are hypotheses unless supported by measurable evidence (positioning, flows or surveys)."]
_mk(D, "fear_and_greed", "Fear and greed",
    "Aggregate emotional state claimed to drive risk appetite.",
    ["sentiment", "positioning", "news"], "hypothesis",
    _BLIMIT + ["Not observable from OHLCV alone; a survey or positioning series is required."],
    ["Measured positioning does not match the claimed emotion."])
_mk(D, "herd_behavior", "Herd behaviour",
    "Participants copying the actions of others.",
    ["positioning", "volume", "news"], "hypothesis",
    _BLIMIT + ["Needs positioning or flow data; volume alone is not proof of herding."],
    ["Flows reverse while the narrative stays the same."])
_mk(D, "loss_aversion", "Loss aversion",
    "Preference for avoiding losses over acquiring equal gains.",
    ["positioning", "sentiment"], "hypothesis",
    _BLIMIT + ["Primarily studied experimentally; not directly measurable in market prices."],
    ["Observed behaviour is risk-seeking in losses as the hypothesis predicts."])
_mk(D, "confirmation_bias", "Confirmation bias",
    "Seeking information that supports a prior view.",
    ["news", "sentiment"], "hypothesis",
    _BLIMIT + ["Mostly a hypothesis about analysts and agents; this system must guard against it in its own reasoning."],
    ["Evidence review finds disconfirming data was ignored."])
_mk(D, "overconfidence", "Overconfidence",
    "Overestimating the accuracy of one's judgement.",
    ["positioning", "volume"], "hypothesis",
    _BLIMIT + ["Needs account-level or survey data; turnover is only an indirect proxy."],
    ["Calibration of forecasts is not better than a baseline."])
_mk(D, "momentum_chasing", "Momentum chasing",
    "Buying after rises or selling after falls.",
    ["positioning", "volume", "ticks"], "hypothesis",
    _BLIMIT + ["Needs flow or positioning data; correlation with past returns is not proof."],
    ["Flows buy before declines, not after rises."])
_mk(D, "panic_selling", "Panic selling",
    "Rapid, disorderly selling under stress.",
    ["volume", "ticks", "order_book"], "hypothesis",
    _BLIMIT + ["A price drop with high volume does not prove panic; bid-ask and flow data help."],
    ["Liquidity stays normal and selling is orderly."])
_mk(D, "behavioral_market_cycles", "Behavioural market cycles",
    "Claimed recurring cycle of optimism and pessimism.",
    ["sentiment", "positioning", "ohlcv"], "hypothesis",
    _BLIMIT + ["Cycle definitions are vague; a fixed, pre-registered rule is required before testing."],
    ["A pre-registered cycle rule fails out of sample."])
_mk(D, "retail_vs_institutional_behavior", "Retail and institutional participant behaviour",
    "Differences attributed to participant type.",
    ["positioning", "news", "ticks"], "hypothesis",
    _BLIMIT + ["Participant identity is not in OHLCV data; it needs classified flows or reports."],
    ["Flow data does not separate participants as assumed."])

# ------------------------------------------------- H. market microstructure
D = "market_microstructure"
_mk(D, "exchange_mechanics", "Exchange mechanics",
    "Matching rules, sessions and operational rules of a venue.",
    ["exchange_rules"], "definition",
    ["Rules differ by venue and can change; record the venue and the rules version."],
    ["The venue changes its rules."])
_mk(D, "tick_size", "Tick size",
    "The minimum price increment of an instrument on a venue.",
    ["exchange_rules"], "definition",
    ["Must come from the instrument specification, not be assumed from decimals."],
    ["The venue changes the tick size."])
_mk(D, "lot_size", "Lot size",
    "The minimum and step trade size (or contract multiplier).",
    ["exchange_rules"], "definition",
    ["Needs the venue instrument spec; a missing value stays missing."],
    ["The contract specification changes."])
_mk(D, "trading_sessions", "Trading sessions",
    "Open, close and maintenance periods of a market.",
    ["exchange_rules", "ohlcv"], "definition",
    ["Session calendars include holidays and DST rules; session gaps are not missing data."],
    ["A holiday or session change is not in the calendar."],
    implementation="research.intelligence.sessions")
_mk(D, "order_types", "Order types",
    "Market, limit, stop and other order instructions.",
    ["exchange_rules", "execution"], "definition",
    ["Execution outcome depends on the venue and the order book at that moment."],
    ["The order type behaves differently in a gap or auction."])
_mk(D, "execution_models", "Execution models",
    "Rules that map an order to fills (next open, limit fill, tick-by-tick).",
    ["quotes", "ticks", "order_book"], "method",
    ["Fill assumptions must be stated; a candle backtest cannot show queue position or partial fills without tick data."],
    ["Real fills differ from the stated model."], implementation="research.trading.replay")
_mk(D, "maker_taker_fees", "Maker and taker fees",
    "Exchange fees paid for providing or taking liquidity.",
    ["exchange_rules"], "definition",
    ["Fee schedules depend on venue, volume tier and instrument; they must be labelled assumptions when not recorded."],
    ["The fee tier or schedule changes."])
_mk(D, "spread", "Bid-ask spread",
    "Cost of crossing between best bid and best ask.",
    ["quotes", "ticks"], "method",
    ["Never derive the spread from OHLCV candles; a fixed spread is a labelled assumption, not a measurement."],
    ["Quotes are stale, crossed or from another venue."], implementation="research.quant.microstructure")
_mk(D, "market_impact", "Market impact",
    "Price response to order flow and order size.",
    ["ticks", "order_book"], "method",
    ["Estimated impact is model-dependent and can change with liquidity conditions."],
    ["Liquidity or volatility regime changes."])
_mk(D, "partial_fills", "Partial fills",
    "An order filling only part of its size.",
    ["ticks", "order_book", "execution"], "method",
    ["Not observable from candles; needs order-level or tick replay assumptions."],
    ["The remaining size is never filled or fills later."])
_mk(D, "liquidity_constraints", "Liquidity constraints",
    "Limits on position size from available liquidity and venue rules.",
    ["order_book", "exchange_rules"], "method",
    ["Visible depth understates hidden liquidity and changes quickly."],
    ["The position cannot be exited at the assumed size."])
_mk(D, "exchange_specific_behavior", "Exchange-specific behaviour",
    "Venue effects such as funding, auctions, halts and data quirks.",
    ["exchange_rules", "ticks", "ohlcv"], "definition",
    ["Behaviour is venue-specific; do not generalise from one exchange to another."],
    ["A venue changes its mechanics or the symbol mapping."])

# ---------------------------------------------------------- I. risk & portfolio
D = "risk_portfolio"
_mk(D, "position_sizing", "Position sizing",
    "Converting risk per trade and stop distance into order size.",
    ["ohlcv", "portfolio"], "method",
    ["Size depends on the stop and instrument spec; gaps can exceed the stop distance."],
    ["Slippage or a gap makes the realised loss exceed the planned risk."],
    implementation="research.trading.risk", inferable=True)
_mk(D, "risk_per_trade", "Risk per trade",
    "Fraction of equity put at risk between entry and stop.",
    ["ohlcv", "portfolio"], "definition",
    ["A hard limit bounds plans, not outcomes; correlated positions can add risk."],
    ["Correlated positions compound risk beyond the limit."],
    implementation="research.trading.risk", inferable=True)
_mk(D, "risk_reward", "Risk/reward",
    "Ratio of target distance to stop distance.",
    ["ohlcv", "portfolio"], "definition",
    ["A high ratio with a low hit rate can still lose; ratio alone says nothing about expectancy."],
    ["The realised win rate makes expectancy negative."], inferable=True)
_mk(D, "maximum_drawdown", "Maximum drawdown",
    "The largest peak-to-trough fall of the equity curve.",
    ["ohlcv", "portfolio"], "method",
    ["A historical maximum is a sample minimum; future drawdowns can be larger."],
    ["Equity falls further than the historical maximum."],
    implementation="research.discovery.stats", inferable=True)
_mk(D, "expected_shortfall", "Expected shortfall (CVaR)",
    "The mean loss in the tail beyond a quantile.",
    ["ohlcv", "portfolio"], "method",
    ["Estimated from a finite sample; the tail can be heavier than observed."],
    ["Tail losses exceed the estimate."], implementation="research.discovery.stats", inferable=True)
_mk(D, "value_at_risk", "Value at Risk (VaR)",
    "A quantile loss estimate over a horizon and confidence level.",
    ["ohlcv", "portfolio"], "method",
    ["VaR says nothing about the size of losses beyond the quantile; estimation error matters."],
    ["Realised losses exceed VaR more often than stated."],
    implementation="research.discovery.stats", inferable=True)
_mk(D, "volatility_adjusted_exposure", "Volatility-adjusted exposure",
    "Scaling exposure inversely with a volatility estimate.",
    ["ohlcv", "portfolio"], "method",
    ["Uses a lagging volatility estimate; leverage can rise when past volatility was low."],
    ["Volatility jumps and the position becomes larger than intended."], inferable=True)
_mk(D, "portfolio_diversification", "Portfolio diversification",
    "Combining positions whose risks do not move perfectly together.",
    ["ohlcv", "portfolio"], "method",
    ["Diversification benefits shrink in stress when correlations rise."],
    ["Correlations converge to one."], implementation="research.discovery.portfolio", inferable=True)
_mk(D, "correlation_risk", "Correlation risk",
    "The risk that positions move together and concentrate exposure.",
    ["ohlcv", "portfolio"], "method",
    ["Unknown correlation must count as full correlation; estimates are unstable."],
    ["Positioning becomes one directional bet."], inferable=True)
_mk(D, "concentration_risk", "Concentration risk",
    "Excessive exposure to one instrument, sector or direction.",
    ["portfolio"], "method",
    ["Needs an explicit exposure limit; missing data must not be treated as zero exposure."],
    ["Exposure exceeds the limit."])
_mk(D, "leverage_risk", "Leverage risk",
    "The amplification of gains and losses from borrowed exposure.",
    ["portfolio", "exchange_rules"], "method",
    ["Leverage can make a temporary move permanent by forcing liquidation."],
    ["Margin calls or liquidation occur."])
_mk(D, "capital_preservation", "Capital preservation",
    "Prioritising survival of the account over return maximisation.",
    ["portfolio"], "assumption",
    ["A design principle, not a guarantee; it must be implemented as hard limits."],
    ["A risk limit is overridden or missing."])
_mk(D, "risk_of_ruin", "Risk of ruin",
    "Probability of losing the capital needed to continue.",
    ["portfolio", "ohlcv"], "assumption",
    ["Depends on the assumed edge and independence; both are uncertain."],
    ["Losses cluster beyond the independence assumption."], inferable=True)


# ------------------------------------------------------------------- helpers
def _norm_domain(domain: str | None) -> str | None:
    if domain is None:
        return None
    key = domain.strip().lower().replace("-", "_")
    known = {d[0] for d in _DOMAINS}
    if key not in known:
        raise KeyError(f"unknown domain {domain!r}; known: {sorted(known)}")
    return key


def domains() -> list[dict[str, str]]:
    """The nine domains in the fixed order of the master prompt."""
    return [
        {
            "id": key,
            "name": name,
            "description": desc,
            "entry_count": sum(1 for e in _ENTRIES if e["domain"] == key),
        }
        for key, name, desc in _DOMAINS
    ]


def entries(
    domain: str | None = None,
    *,
    data_source: str | None = None,
    status: str | None = None,
    group: str | None = None,
) -> list[dict[str, Any]]:
    """Filter the catalogue. Unknown filters return an empty list, except a
    malformed domain, which is an error."""
    dom = _norm_domain(domain)
    if data_source is not None and data_source not in DATA_SOURCES:
        raise KeyError(f"unknown data source {data_source!r}; known: {list(DATA_SOURCES)}")
    if status is not None and status not in EPISTEMIC_STATUSES:
        raise KeyError(f"unknown status {status!r}; known: {list(EPISTEMIC_STATUSES)}")
    out = []
    for e in _ENTRIES:
        if dom is not None and e["domain"] != dom:
            continue
        if data_source is not None and data_source not in e["data_required"]:
            continue
        if status is not None and e["epistemic_status"] != status:
            continue
        if group is not None and e["correlation_group"] != group:
            continue
        out.append({**e, "limitations": list(e["limitations"]),
                    "failure_conditions": list(e["failure_conditions"]),
                    "data_required": list(e["data_required"])})
    return out


def entry(entry_id: str) -> dict[str, Any] | None:
    for e in _ENTRIES:
        if e["id"] == entry_id:
            return {**e, "limitations": list(e["limitations"]),
                    "failure_conditions": list(e["failure_conditions"]),
                    "data_required": list(e["data_required"])}
    return None


def indicator_groups() -> dict[str, list[str]]:
    """Map each correlation group to the technical-analysis indicators in it."""
    out: dict[str, list[str]] = {}
    for e in _ENTRIES:
        if e["domain"] == "technical_analysis" and e["correlation_group"]:
            out.setdefault(e["correlation_group"], []).append(e["id"].split(".", 1)[1])
    return {k: sorted(v) for k, v in sorted(out.items())}


def independent_groups(indicators: Iterable[str]) -> list[str]:
    """Distinct independence groups for the named indicators.

    Correlated indicators share one group, so counting groups instead of
    indicators does not count the same information twice. Names that are not
    in the technical-analysis catalogue count as their own group.
    """
    by_name = {
        e["id"].split(".", 1)[1]: (e["correlation_group"] or e["id"].split(".", 1)[1])
        for e in _ENTRIES
        if e["domain"] == "technical_analysis"
    }
    return sorted({by_name.get(name, name) for name in indicators})


def catalog(
    domain: str | None = None,
    *,
    data_source: str | None = None,
    status: str | None = None,
) -> dict[str, Any]:
    """The versioned catalogue body (without a hash)."""
    return {
        "schema": "thanos.market_science_catalog.v1",
        "version": CATALOG_VERSION,
        "domains": domains(),
        "entries": entries(domain, data_source=data_source, status=status),
        "indicator_groups": indicator_groups(),
        "data_sources": list(DATA_SOURCES),
        "epistemic_statuses": list(EPISTEMIC_STATUSES),
        "notice": (
            "Method definitions and testable hypotheses, not market facts or trading signals. "
            "An entry marked inferable_from_ohlcv=false needs the named data source."
        ),
    }


def catalog_hash() -> str:
    body = catalog()
    return hashlib.sha256(
        json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
