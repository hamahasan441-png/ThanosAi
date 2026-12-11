"""Cross-disciplinary model templates (Infinity M14, directive section 9).

A template is a model from physics, control theory or game theory, written
as one pre-specified, falsifiable claim about market bars. It is not a
search. The theory fixes the functional form and the predicted direction;
the data may only refit coefficients or estimate one exponent. Each template
says which market quantity plays which role, what it predicts, which
baseline it must beat and how it fails.

M23 adds two families. ``flow``: Kyle's price impact on the taker-buy
volume that Binance publishes (bars with ``buy_volume``). ``breaks``:
drift regimes found by PELT change points, offered under the
``structural_break`` question kind rather than ``template``.

Three templates are linear in state variables (``linear``). Their structure
is stored as ``{"kind": "template", ...}`` and ``mathlab._design`` rebuilds
it, so ``replicate()`` and the M9 verifier treat it like any equation. The
others are scaling, event, level or (M21) physics tests read against
surrogate data; they are stored as ``model_test`` records, which the M9
verifier does not accept yet.

Every test has a placebo: the same test on data from which exactly the
claimed structure was removed (a shifted target, randomised signs, shuffled
order, Gaussianised tails, rescaled price levels, an IAAFT surrogate). A placebo that passes
invalidates the cycle, as for every other Infinity kind.

Nothing here reads the knowledge store, calls a provider or touches trading.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from research.discovery.bars import Bars
from research.infinity import physics
from research.infinity.mathlab import Variable, null_p, r2, splits
from research.intelligence import regimes
from research.quant import microstructure

VERSION = "infinity-templates-3"
DISCIPLINES = ("physics", "control", "game_theory", "statistics")
# Families offered under the structural_break question kind (M23); every
# other template belongs to the template kind.
BREAK_FAMILIES = ("breaks",)
BREAK_BLOCK = 50  # bars per sign block of the drift-regime null
BREAK_MIN_SEGMENT = 100
BREAK_RUNS = 39
SPLIT = 0.6  # chronological: first 60% train, last 40% test (non-linear tests)
MIN_ROWS = 600


class TemplateError(ValueError):
    pass


@dataclass(frozen=True)
class Template:
    id: str
    discipline: str
    model: str
    reference: str
    mapping: dict[str, str]
    prediction: str
    baseline: str
    falsification: str
    placebo: str
    required_data: tuple[str, ...]
    family: str  # linear, scaling, events, tail, levels, spread, physics, flow, breaks,
    #               unavailable
    target: str | None = None
    terms: tuple[str, ...] = ()
    signs: tuple[int, ...] = ()
    inputs: tuple[str, ...] = ()
    lookback: int = 0
    limitations: tuple[str, ...] = field(default_factory=tuple)
    # The claim is a nested comparison (one term adds skill beyond another),
    # which a test of the whole equation does not check.
    nested: bool = False
    min_rows: int = MIN_ROWS

    @property
    def linear(self) -> bool:
        return self.family == "linear"

    @property
    def question_kind(self) -> str:
        return "structural_break" if self.family in BREAK_FAMILIES else "template"

    @property
    def verifiable_by_m9(self) -> bool:
        """M9 rebuilds and stresses the whole fixed equation, so it can only
        verify a template whose claim is that equation."""
        return self.linear and not self.nested

    def testable(self, bars: Bars | None = None) -> tuple[bool, str]:
        """Whether this template can run on ``bars`` (or on stored OHLCV
        bars in general when ``bars`` is None), and why not."""
        if self.family == "unavailable":
            return False, self.limitations[0]
        if self.family == "spread":
            if bars is None:
                return False, ("needs quoted spreads: only Dukascopy tick datasets (M19) carry "
                               "a measured spread")
            sp = bars.spread
            if sp is None or np.isfinite(sp).mean() < 0.95 or not np.nanmax(sp) > 0:
                return False, "these bars carry no usable spread"
        if self.family == "flow":
            if bars is None:
                return False, ("needs signed order flow (taker buy volume): only datasets whose "
                               "provider publishes it (Binance, M20) carry it")
            f = microstructure.signed_flow(bars)
            if f is None or f["coverage"] < 0.95:
                return False, "these bars carry no signed order flow (taker buy volume)"
        if bars is not None and len(bars) < self.min_rows:
            return False, f"needs at least {self.min_rows} bars"
        if bars is not None and self.family == "physics":
            return physics.check_ties(_returns(bars))
        return True, ""

    def describe(self) -> dict[str, Any]:
        ok, why = self.testable()
        return {
            "id": self.id,
            "discipline": self.discipline,
            "model": self.model,
            "reference": self.reference,
            "mapping": dict(self.mapping),
            "prediction": self.prediction,
            "baseline": self.baseline,
            "falsification": self.falsification,
            "placebo": self.placebo,
            "required_data": list(self.required_data),
            "family": self.family,
            "question_kind": self.question_kind,
            "verifiable_by_m9": self.verifiable_by_m9,
            "testable_on_stored_ohlcv": ok,
            "not_testable_reason": why or None,
            "limitations": list(self.limitations),
            "version": VERSION,
        }


_LIN_LIMITS = (
    "a linear, one-step reading of a continuous-time model",
    "coefficients are refitted; only the predicted sign and the out-of-sample skill are tested",
)

TEMPLATES: dict[str, Template] = {
    t.id: t
    for t in (
        Template(
            id="physics.ou_volatility",
            discipline="physics",
            model="Ornstein-Uhlenbeck (Langevin) mean reversion",
            reference="Uhlenbeck and Ornstein (1930)",
            mapping={"state x": "relative bar range (high - low) / close",
                     "drift": "pull of x towards its long-run mean"},
            prediction="next_range = a + phi * range_rel with 0 < phi < 1 "
                       "(persistent but mean-reverting volatility)",
            baseline="the same regression on circularly shifted targets (no persistence)",
            falsification="phi <= 0 (no persistence), phi >= 1 on the training split "
                          "(no mean reversion), or no out-of-sample skill above the null",
            placebo="the target circularly shifted by a third of the sample",
            required_data=("high", "low", "close"),
            family="linear",
            target="next_range",
            terms=("range_rel",),
            signs=(1,),
            inputs=("range", "close"),
            lookback=1,
            limitations=(*_LIN_LIMITS,
                         "volatility persistence is a known stylised fact: passing works as a "
                         "positive control, not a discovery"),
        ),
        Template(
            id="physics.anomalous_diffusion",
            discipline="physics",
            model="anomalous diffusion: Var(k-bar displacement) grows as k^(2H)",
            reference="Hurst (1951); Mandelbrot and Van Ness (1968)",
            mapping={"displacement": "sum of k log returns",
                     "H": "Hurst exponent; 0.5 is ordinary diffusion (a random walk)"},
            prediction="H differs from 0.5 with the same side on the training and test splits "
                       "(H > 0.5 persistent, H < 0.5 anti-persistent)",
            baseline="the same estimate on returns with randomised signs, which keeps "
                     "volatility clustering and removes any linear dependence (H = 0.5)",
            falsification="|H - 0.5| within the sign-randomised null on either split, or the "
                          "two splits on opposite sides of 0.5",
            placebo="returns with randomised signs",
            required_data=("close",),
            family="scaling",
            limitations=("aggregated-variance estimator over k = 1..32 bars; biased on short "
                         "series",
                         "detects linear dependence only; volatility clustering alone gives "
                         "H = 0.5 by construction of the null"),
        ),
        Template(
            id="physics.omori_aftershocks",
            discipline="physics",
            model="Omori-Utsu aftershock law: rate after a main shock decays as (t + c)^(-p)",
            reference="Omori (1894); Utsu (1961)",
            mapping={"main shock": "a bar whose |log return| exceeds the training 99th "
                                   "percentile",
                     "aftershock": "a later bar above the training 95th percentile",
                     "t": "bars since the main shock"},
            prediction="after main shocks the aftershock rate exceeds its base rate and the "
                       "excess decays with p > 0 on both splits",
            baseline="main-shock times circularly shifted against the series",
            falsification="no excess rate above the shifted null, or p <= 0",
            placebo="returns in shuffled order (no clustering)",
            required_data=("close",),
            family="events",
            limitations=("this is volatility clustering seen as event decay: a known stylised "
                         "fact, so passing works as a positive control",
                         "c is fixed at 1 bar; p is a log-log slope over six lag bins"),
        ),
        Template(
            id="physics.power_law_tail",
            discipline="physics",
            model="power-law (Pareto) tails of statistical physics",
            reference="Mandelbrot (1963); Gopikrishnan et al. (1998); Clauset et al. (2009)",
            mapping={"x": "|log return| above the training 90th percentile",
                     "alpha": "tail exponent"},
            prediction="above the threshold a Pareto law describes |returns| better than a "
                       "Gaussian tail, on the training split and out of sample",
            baseline="a Gaussian tail (truncated normal) fitted by maximum likelihood to the "
                     "same training exceedances; Pareto against exponential is reported too",
            falsification="the Vuong log-likelihood ratio does not favour the Pareto law over "
                          "the Gaussian tail at alpha on either split",
            placebo="returns mapped to a Gaussian with the same order and scale",
            required_data=("close",),
            family="tail",
            limitations=("clustered exceedances break the independence the plain Vuong test "
                         "assumes, so its variance comes from sums over 50-bar blocks",
                         "the exponential comparison is reported but not required: with "
                         "about 150 exceedances it had no power on Student t(3) data",
                         "heavy tails are a known stylised fact"),
        ),
        Template(
            id="control.p_feedback",
            discipline="control",
            model="proportional negative feedback towards a set-point",
            reference="Minorsky (1922); standard PID control",
            mapping={"set-point": "20-bar simple moving average of the close",
                     "error e": "log(close) - log(SMA20)",
                     "control action": "next bar's log return"},
            prediction="next_ret = a - Kp * e with Kp > 0 (prices are pulled back towards "
                       "the set-point)",
            baseline="the same regression on circularly shifted targets",
            falsification="Kp <= 0 (the sign contradicts negative feedback) or no "
                          "out-of-sample skill above the null",
            placebo="the target circularly shifted by a third of the sample",
            required_data=("close",),
            family="linear",
            target="next_ret",
            terms=("dev20",),
            signs=(-1,),
            inputs=("close",),
            lookback=20,
            limitations=(*_LIN_LIMITS,
                         "a negative coefficient is also what bid-ask bounce produces at "
                         "short horizons; the M9 sign stage tests for it"),
        ),
        Template(
            id="control.pi_feedback",
            discipline="control",
            model="proportional-integral controller",
            reference="Minorsky (1922); standard PID control",
            mapping={"error e": "log(close) - log(SMA20)",
                     "integral": "sum of e over the last 20 bars",
                     "control action": "next bar's log return"},
            prediction="next_ret = a - Kp * e - Ki * sum(e) with Kp, Ki > 0, and the integral "
                       "term adds out-of-sample skill beyond the proportional term",
            baseline="the proportional model alone, and the integral column circularly shifted",
            falsification="either coefficient has the wrong sign, the integral adds no skill "
                          "above its shifted null, or no skill above the shifted-target null",
            placebo="the target circularly shifted by a third of the sample",
            required_data=("close",),
            family="linear",
            target="next_ret",
            terms=("dev20", "idev20"),
            signs=(-1, -1),
            inputs=("close",),
            lookback=39,
            limitations=(*_LIN_LIMITS,
                         "the claim is that the integral adds skill beyond P; M9 tests whole "
                         "equations only, so this is stored as a model_test and not verified"),
            nested=True,
        ),
        Template(
            id="game_theory.focal_points",
            discipline="game_theory",
            model="Schelling focal points: coordination on salient levels",
            reference="Schelling (1960); Osler (2003)",
            mapping={"players": "traders placing limit and stop orders",
                     "focal point": "round price levels (multiples of a step set by the "
                                    "price scale)",
                     "observable": "bar highs and lows"},
            prediction="bar highs and lows end within 2% of a step of a round level more "
                       "often than at 99 offset grids, on both splits",
            baseline="the same count at 99 grids offset by 5-95% of a step",
            falsification="the round-level count is not above the offset grids at alpha on "
                          "either split",
            placebo="the same test on prices rescaled by 1.0371, so round levels lose their "
                    "salience",
            required_data=("high", "low", "close"),
            family="levels",
            limitations=("the step is 10^(floor(log10(median close)) - 2): 100 for a 40,000 "
                         "price, 0.01 for a 1.08 price; other salient levels are not tested",
                         "high and low come from the data source's aggregation; a source that "
                         "rounds prices would create clustering"),
        ),
        Template(
            id="game_theory.glosten_milgrom",
            discipline="game_theory",
            model="Glosten-Milgrom adverse selection",
            reference="Glosten and Milgrom (1985)",
            mapping={"informed trading": "recent absolute return",
                     "market-maker response": "next bar's relative quoted spread"},
            prediction="next relative spread = a + b * |log return| with b > 0",
            baseline="the same regression on a circularly shifted spread",
            falsification="b <= 0 or no out-of-sample skill above the null",
            placebo="the spread circularly shifted by a third of the sample",
            required_data=("close", "spread"),
            family="spread",
            limitations=("needs quoted spreads: the Dukascopy tick datasets (M19) carry the "
                         "ask minus bid at each minute's first quote; bars are bid-side",
                         "the spread is quoted, not the effective spread of real trades"),
        ),
        Template(
            id="game_theory.kyle_lambda",
            discipline="game_theory",
            model="Kyle (1985) informed trading: price impact linear in signed order flow",
            reference="Kyle (1985)",
            mapping={"order flow": "taker-buy minus taker-sell volume of the bar, in units of "
                                   "the training split's median bar volume",
                     "lambda": "log return per unit of net taker buying"},
            prediction="the bar's log return = a + lambda * signed flow with lambda > 0, "
                       "with out-of-sample skill",
            baseline="the same regression on circularly shifted flow (its autocorrelation "
                     "kept, its link to the same bar's return removed); the regression on "
                     "unsigned volume is reported and must be beaten",
            falsification="lambda <= 0, test R² within the shifted-flow null, or test R² not "
                          "above that of unsigned volume",
            placebo="the flow's sign randomised per bar",
            required_data=("close", "volume", "taker buy volume"),
            family="flow",
            limitations=("contemporaneous price impact within a bar: it explains the bar's "
                         "own return and forecasts nothing, so no strategy can use it",
                         "the aggressor side is the exchange's classification; only Binance "
                         "datasets (M20) carry it"),
        ),
        Template(
            id="statistics.drift_regimes",
            discipline="statistics",
            model="structural breaks in drift: the mean of volatility-standardised returns is "
                  "piecewise constant between change points",
            reference="Killick, Fearnhead and Eckley (2012) PELT; Hamilton (1989)",
            mapping={"series": "log return divided by a causal EWMA volatility (lambda 0.94), "
                               "demeaned on each split and prewhitened with an AR(1)",
                     "segments": "PELT optimal segmentation in the mean, penalty 2 log n, at "
                                 "least 100 bars per segment",
                     "statistic": "penalised cost reduction (gain) of the segmentation over "
                                  "one constant mean"},
            prediction="the gain exceeds that of block sign-flipped surrogates on the training "
                       "and test splits",
            baseline="39 surrogates of the prewhitened series with the sign of every 50-bar "
                     "block randomised: the volatility path and the dependence within a block "
                     "are kept, drift regimes longer than a block are removed",
            falsification="the gain within the surrogate null (p > alpha) on either split",
            placebo="the returns with every 50-bar block's sign randomised",
            required_data=("close",),
            family="breaks",
            min_rows=2000,
            limitations=("retrospective segmentation: the claim is that drift regimes exist, "
                         "not when the next one starts",
                         "dependence beyond the AR(1) prewhitening and longer than a block "
                         "(long memory) also raises the gain",
                         "variance breaks are not offered as a claim: no null separates "
                         "abrupt variance shifts from smooth volatility clustering; the regime "
                         "timeline shows them descriptively"),
        ),
        Template(
            id="physics.multifractality",
            discipline="physics",
            model="multifractal scaling: fluctuations of order q scale with exponents h(q) "
                  "that differ across q",
            reference="Kantelhardt et al. (2002); Mandelbrot, Fisher and Calvet (1997)",
            mapping={"profile": "cumulative sum of demeaned log returns",
                     "h(q)": "generalised Hurst exponent from MF-DFA, q = -3..3",
                     "width": "h(-3) - h(3); near 0 for a monofractal"},
            prediction="the width h(-3) - h(3) exceeds that of shuffled surrogates (same "
                       "returns, no order: multifractality of the distribution alone) and of "
                       "phase-randomised surrogates (same linear correlations, Gaussian "
                       "values) on the training and test splits",
            baseline="39 shuffled and 39 phase-randomised surrogates of the same returns "
                     "(Kantelhardt et al. 2002); heavy tails alone widen the spectrum of a "
                     "finite sample, so the width is read only against them",
            falsification="the width within either surrogate null (p > alpha) on either split, "
                          "or the test width at or below the larger surrogate median",
            placebo="an IAAFT surrogate of the returns (values and linear correlations kept, "
                    "nonlinear structure removed)",
            required_data=("close",),
            family="physics",
            min_rows=10000,
            limitations=("MF-DFA of order 1 on up to 16,384 of the most recent returns of each "
                         "split, scales 16 bars to a quarter of the segment",
                         "the width of one finite realisation of a true multifractal varies "
                         "widely; calibrated power reaches 0.8 only from about 20,000 bars, so "
                         "the template needs 10,000",
                         "volatility clustering is a known source of multifractal scaling in "
                         "returns: passing works as a positive control, not a discovery",
                         "at most 39 surrogates per null"),
        ),
        Template(
            id="physics.nonlinear_dependence",
            discipline="physics",
            model="nonlinear serial dependence (BDS test against IAAFT surrogates)",
            reference="Brock, Dechert, Scheinkman and LeBaron (1996); Theiler et al. (1992)",
            mapping={"W_m": "BDS statistic of log returns at embedding dimension m = 2, 3, "
                            "radius one standard deviation",
                     "statistic": "mean of |W_2| and |W_3|"},
            prediction="returns depend on their past beyond what a linear Gaussian process with "
                       "the same spectrum and value distribution allows: the statistic exceeds "
                       "the IAAFT surrogates on both splits",
            baseline="39 IAAFT surrogates, which keep the value distribution and the linear "
                     "autocorrelation",
            falsification="the statistic within the IAAFT null on either split, or the test "
                          "value at or below the surrogate median",
            placebo="an IAAFT surrogate of the returns",
            required_data=("close",),
            family="physics",
            min_rows=1500,
            limitations=("BDS on the most recent 1,000 returns of each split (an O(n^2) "
                         "statistic)",
                         "volatility clustering alone makes BDS large: passing is a positive "
                         "control, not evidence that the direction of returns is predictable",
                         "says nothing about which nonlinearity is present"),
        ),
        Template(
            id="physics.entropy_deficit",
            discipline="physics",
            model="ordinal-pattern entropy deficit (permutation entropy)",
            reference="Bandt and Pompe (2002); Zunino et al. (2009)",
            mapping={"pattern": "rank order of 4 consecutive log returns (24 patterns)",
                     "PE": "Shannon entropy of the pattern frequencies, normalised to [0, 1]"},
            prediction="the order of consecutive returns is less random than a linear process "
                       "with the same spectrum and values allows: PE lies below the IAAFT "
                       "surrogates on both splits",
            baseline="39 IAAFT surrogates",
            falsification="PE within the IAAFT null on either split, or the test PE at or above "
                          "the surrogate median",
            placebo="an IAAFT surrogate of the returns",
            required_data=("close",),
            family="physics",
            min_rows=1500,
            limitations=("order 4, delay 1, on the most recent 2,048 returns of each split",
                         "tied returns keep their time order, as in Bandt and Pompe; markets "
                         "with many zero returns create ties, which the surrogates share",
                         "an ordinal deficit is not a forecast"),
        ),
        Template(
            id="physics.low_dim_chaos",
            discipline="physics",
            model="low-dimensional deterministic chaos",
            reference="Grassberger and Procaccia (1983); Rosenstein, Collins and De Luca (1993); "
                      "Theiler et al. (1992)",
            mapping={"state": "delay vectors of log returns, lag 1",
                     "D2": "correlation dimension for m = 2..6, Theiler window 10 bars",
                     "lambda1": "largest Lyapunov exponent per bar, m = 3"},
            prediction="returns come from a low-dimensional deterministic system: D2 saturates "
                       "below the embedding dimension and the data limit, lambda1 > 0, and D2 "
                       "at m = 6 lies below the IAAFT surrogates, on both splits",
            baseline="39 IAAFT surrogates, run only when D2 saturates and lambda1 > 0",
            falsification="D2 keeps growing with m, lambda1 <= 0, or D2 within the IAAFT null, "
                          "on either split",
            placebo="an IAAFT surrogate of the returns",
            required_data=("close",),
            family="physics",
            min_rows=1500,
            limitations=("the most recent 1,000 returns of each split; the Eckmann-Ruelle "
                         "limit 2 log10(N) = 6 bounds the dimensions that can be measured",
                         "noise also gives lambda1 > 0 with Rosenstein's method, so lambda1 is "
                         "only a necessary condition",
                         "measurement noise hides low-dimensional dynamics: a rejection does "
                         "not prove that none exist"),
        ),
    )
}

ORDER = tuple(TEMPLATES)


def get(template_id: str) -> Template:
    try:
        return TEMPLATES[template_id]
    except KeyError as exc:
        raise TemplateError(f"unknown template {template_id!r}; use {list(TEMPLATES)}") from exc


def catalogue() -> list[dict[str, Any]]:
    return [TEMPLATES[k].describe() for k in ORDER]


def offered(bars: Bars | None = None, chosen: tuple[str, ...] | list[str] | None = None,
            kind: str | None = None) -> tuple[list[str], list[dict[str, str]]]:
    """Template ids that can run on ``bars`` and those refused, with reasons.
    With ``kind``, only the templates of that question kind."""
    ids = list(chosen) if chosen else list(ORDER)
    run, refused = [], []
    for i in ids:
        t = get(i)
        if kind is not None and t.question_kind != kind:
            continue
        ok, why = t.testable(bars)
        (run.append(i) if ok else refused.append({"template": i, "reason": why}))
    return run, refused


# ------------------------------------------------------------ linear columns
def _sma(x: np.ndarray, w: int) -> np.ndarray:
    out = np.full(x.shape, np.nan)
    if x.size < w:
        return out
    c = np.cumsum(np.insert(x, 0, 0.0))
    out[w - 1:] = (c[w:] - c[:-w]) / w
    return out


def _rolling_sum(x: np.ndarray, w: int) -> np.ndarray:
    out = np.full(x.shape, np.nan)
    ok = np.isfinite(x)
    if x.size < w:
        return out
    z = np.where(ok, x, 0.0)
    c = np.cumsum(np.insert(z, 0, 0.0))
    k = np.cumsum(np.insert(ok.astype(float), 0, 0.0))
    s = c[w:] - c[:-w]
    full = (k[w:] - k[:-w]) == w
    out[w - 1:] = np.where(full, s, np.nan)
    return out


def column(name: str, variables: list[Variable]) -> np.ndarray | None:
    """One causal design column, computed from state variables only (its
    value at t uses bars up to and including t)."""
    v = {x.name: x.values for x in variables}
    with np.errstate(divide="ignore", invalid="ignore"):
        if name == "range_rel":
            if "range" not in v or "close" not in v:
                return None
            return np.where(v["close"] > 0, v["range"] / v["close"], np.nan)
        if name in ("dev20", "idev20"):
            if "close" not in v:
                return None
            c = v["close"].astype(float)
            dev = np.where(c > 0, np.log(c) - np.log(_sma(c, 20)), np.nan)
            return dev if name == "dev20" else _rolling_sum(dev, 20)
    return None


def design(spec: dict[str, Any], variables: list[Variable]) -> np.ndarray | None:
    """The design matrix of a stored template structure (``kind`` template)."""
    t = TEMPLATES.get(str(spec.get("template")))
    if t is None or not t.linear or tuple(spec.get("terms", ())) != t.terms:
        return None
    cols = [column(n, variables) for n in t.terms]
    if any(c is None for c in cols):
        return None
    return np.column_stack(cols)


def spec_of(t: Template, coefficients: list[float]) -> dict[str, Any]:
    return {
        "kind": "template",
        "template": t.id,
        "terms": list(t.terms),
        "coefficients": [float(c) for c in coefficients],
        "predicted_signs": list(t.signs),
        "inputs": list(t.inputs),
        "lookback": t.lookback,
        "version": VERSION,
    }


# ------------------------------------------------------------ helpers
def _ok(x: np.ndarray) -> np.ndarray:
    return x[np.isfinite(x)]


def _fit(x: np.ndarray, y: np.ndarray, rows: np.ndarray) -> np.ndarray | None:
    m = rows & np.isfinite(y) & np.isfinite(x).all(axis=1)
    if m.sum() < 50:
        return None
    a = np.column_stack([np.ones(m.sum()), x[m]])
    return np.linalg.lstsq(a, y[m], rcond=None)[0]


def _r2_on(x: np.ndarray, y: np.ndarray, c: np.ndarray, te: slice, base: float) -> float:
    pred = c[0] + x @ c[1:]
    return r2(y[te], pred[te], base)


def _status(train_ok: bool, test_ok: bool, contradicted: bool) -> str:
    if train_ok and test_ok:
        return "statistically_interesting"
    if contradicted or not train_ok:
        return "rejected"
    return "inconclusive"


def _norm_sf(z: float) -> float:
    return 0.5 * math.erfc(z / math.sqrt(2.0))


def _returns(bars: Bars) -> np.ndarray:
    c = bars.close.astype(float)
    r = np.full(c.shape, np.nan)
    with np.errstate(divide="ignore", invalid="ignore"):
        r[1:] = np.log(c[1:] / c[:-1])
    return r


# ------------------------------------------------------------ linear test
def _linear(t: Template, variables: list[Variable], y: np.ndarray, *, alpha: float,
            null_runs: int, seed: int) -> dict[str, Any]:
    x = np.column_stack([column(n, variables) for n in t.terms])
    n = y.shape[0]
    tr_s, _, te = splits(n)
    tr = np.zeros(n, dtype=bool)
    tr[tr_s] = True
    c = _fit(x, y, tr)
    if c is None:
        return {"status": "rejected", "reasons": ["too few finite rows to fit"],
                "primary_p": 1.0}
    base = float(np.nanmean(y[tr]))
    score = _r2_on(x, y, c, te, base)
    rng = np.random.default_rng(seed + 104729)
    lo = max(1, n // 10)
    null = []
    for s in rng.integers(lo, n - lo, size=null_runs):
        yy = np.roll(y, int(s))
        cc = _fit(x, yy, tr)
        null.append(_r2_on(x, yy, cc, te, float(np.nanmean(yy[tr]))) if cc is not None
                    else -math.inf)
    null = [v if np.isfinite(v) else -math.inf for v in null]
    p = null_p(score, null) if np.isfinite(score) else 1.0
    coef = [float(v) for v in c[1:]]
    sign_ok = all(np.sign(a) == s for a, s in zip(coef, t.signs, strict=True))
    reasons: list[str] = []
    extra: dict[str, Any] = {}
    if not sign_ok:
        reasons.append(f"fitted signs {np.sign(coef).astype(int).tolist()} contradict the "
                       f"predicted {list(t.signs)}")
    if t.id == "physics.ou_volatility" and coef and coef[0] >= 1:
        reasons.append(f"phi = {coef[0]:.3g} >= 1: no mean reversion")
        sign_ok = False
    if t.id == "control.pi_feedback":
        xp = x[:, :1]
        cp = _fit(xp, y, tr)
        r2p = _r2_on(xp, y, cp, te, base) if cp is not None else -math.inf
        gain = score - r2p
        nulls = []
        for s in rng.integers(lo, n - lo, size=null_runs):
            xx = np.column_stack([x[:, 0], np.roll(x[:, 1], int(s))])
            cc = _fit(xx, y, tr)
            nulls.append((_r2_on(xx, y, cc, te, base) - r2p) if cc is not None else -math.inf)
        pn = null_p(gain, [v if np.isfinite(v) else -math.inf for v in nulls]) \
            if np.isfinite(gain) else 1.0
        extra = {"proportional_test_r2": float(r2p), "integral_gain_r2": float(gain),
                 "integral_null_p": float(pn)}
        if pn > alpha or not gain > 0:
            reasons.append(f"the integral term adds no skill beyond P (gain {gain:.3g}, "
                           f"p={pn:.3g})")
    if p > alpha:
        reasons.append(f"does not beat the shifted-target null (p={p:.3g})")
    if not score > 0:
        reasons.append(f"no out-of-sample improvement (test R² {score:.3g})")
    passed = not reasons
    status = "statistically_interesting" if passed else (
        "rejected" if (p > alpha or not sign_ok) else "inconclusive")
    return {
        "status": status,
        "reasons": reasons,
        "primary_p": float(p),
        "statistic": {"test_r2": float(score), "null_runs": null_runs},
        "parameters": {"intercept": float(c[0]),
                       **{f"coef_{n}": v for n, v in zip(t.terms, coef, strict=True)}},
        "predicted_signs": list(t.signs),
        "signs_as_predicted": bool(sign_ok),
        "structure_spec": spec_of(t, coef),
        "fitting": {"train": "first 60%", "test": "last 20%", "read_once": True},
        **extra,
    }


# ------------------------------------------------------------ scaling
KS = (1, 2, 4, 8, 16, 32)


def hurst(r: np.ndarray) -> float:
    r = _ok(r)
    v, ks = [], []
    for k in KS:
        m = r.size // k
        if m < 20:
            break
        s = r[: m * k].reshape(m, k).sum(axis=1)
        var = float(np.var(s, ddof=1))
        if var > 0:
            v.append(math.log(var))
            ks.append(math.log(k))
    if len(v) < 3:
        return float("nan")
    return float(np.polyfit(ks, v, 1)[0] / 2.0)


def _signflip(r: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    return r * rng.choice((-1.0, 1.0), size=r.size)


def _scaling_split(r: np.ndarray, rng: np.random.Generator, runs: int) -> dict[str, Any]:
    h = hurst(r)
    null = [abs(hurst(_signflip(_ok(r), rng)) - 0.5) for _ in range(runs)]
    p = null_p(abs(h - 0.5), null) if np.isfinite(h) else 1.0
    return {"H": h, "p": float(p)}


def _scaling(r: np.ndarray, *, alpha: float, null_runs: int, seed: int) -> dict[str, Any]:
    rng = np.random.default_rng(seed + 7919)
    k = int(r.size * SPLIT)
    a, b = _scaling_split(r[:k], rng, null_runs), _scaling_split(r[k:], rng, null_runs)
    same = np.isfinite(a["H"]) and np.isfinite(b["H"]) and \
        np.sign(a["H"] - 0.5) == np.sign(b["H"] - 0.5)
    reasons = []
    if a["p"] > alpha:
        reasons.append(f"training H = {a['H']:.3g} is within the sign-randomised null "
                       f"(p={a['p']:.3g})")
    if b["p"] > alpha:
        reasons.append(f"test H = {b['H']:.3g} is within the null (p={b['p']:.3g})")
    if not same:
        reasons.append("training and test H lie on opposite sides of 0.5")
    status = _status(a["p"] <= alpha, b["p"] <= alpha and same, not same)
    side = "persistent (H > 0.5)" if a["H"] > 0.5 else "anti-persistent (H < 0.5)"
    return {"status": status, "reasons": reasons, "primary_p": a["p"],
            "statistic": {"train": a, "test": b, "scales": list(KS)},
            "parameters": {"H_train": a["H"], "H_test": b["H"]},
            "direction": side if np.isfinite(a["H"]) else None}


# ------------------------------------------------------------ events
BINS = ((1, 1), (2, 3), (4, 7), (8, 15), (16, 31), (32, 63))


def _after(events: np.ndarray, hit: np.ndarray, lo: int, hi: int) -> float:
    """Mean of ``hit`` over lags lo..hi after each event."""
    idx = np.flatnonzero(events)
    vals = []
    for lag in range(lo, hi + 1):
        j = idx + lag
        j = j[j < hit.size]
        if j.size:
            vals.append(hit[j].mean())
    return float(np.mean(vals)) if vals else float("nan")


def _omori_split(a: np.ndarray, main: float, after: float, rng: np.random.Generator,
                 runs: int) -> dict[str, Any]:
    events = a > main
    hit = (a > after).astype(float)
    base = float(hit.mean())
    if events.sum() < 5:
        return {"events": int(events.sum()), "excess": float("nan"), "p": 1.0,
                "decay_p": float("nan")}
    excess = _after(events, hit, 1, 63) - base
    n = a.size
    null = [_after(np.roll(events, int(s)), hit, 1, 63) - base
            for s in rng.integers(64, max(65, n - 64), size=runs)]
    p = null_p(excess, null)
    xs, ys = [], []
    for lo, hi in BINS:
        e = _after(events, hit, lo, hi) - base
        if np.isfinite(e) and e > 0:
            xs.append(math.log((lo + hi) / 2.0 + 1.0))
            ys.append(math.log(e))
    decay = float(-np.polyfit(xs, ys, 1)[0]) if len(xs) >= 3 else float("nan")
    return {"events": int(events.sum()), "base_rate": base, "excess": float(excess),
            "p": float(p), "decay_p": decay}


def _events(r: np.ndarray, *, alpha: float, null_runs: int, seed: int) -> dict[str, Any]:
    rng = np.random.default_rng(seed + 6151)
    a = np.abs(np.nan_to_num(r, nan=0.0))
    k = int(a.size * SPLIT)
    main = float(np.quantile(a[:k], 0.99))
    after = float(np.quantile(a[:k], 0.95))
    tr = _omori_split(a[:k], main, after, rng, null_runs)
    te = _omori_split(a[k:], main, after, rng, null_runs)
    reasons = []

    def good(s: dict[str, Any]) -> bool:
        return bool(s["p"] <= alpha and np.isfinite(s["decay_p"]) and s["decay_p"] > 0)

    for name, s in (("training", tr), ("test", te)):
        if s["p"] > alpha:
            reasons.append(f"{name} excess rate {s['excess']:.3g} is within the shifted "
                           f"null (p={s['p']:.3g})")
        elif not (np.isfinite(s["decay_p"]) and s["decay_p"] > 0):
            reasons.append(f"{name} excess does not decay (p exponent {s['decay_p']:.3g})")
    contradicted = np.isfinite(te["decay_p"]) and te["decay_p"] <= 0 and te["p"] <= alpha
    return {"status": _status(good(tr), good(te), bool(contradicted)), "reasons": reasons,
            "primary_p": tr["p"],
            "statistic": {"train": tr, "test": te, "main_shock_threshold": main,
                          "aftershock_threshold": after, "c": 1},
            "parameters": {"omori_p_train": tr["decay_p"], "omori_p_test": te["decay_p"]}}


# ------------------------------------------------------------ tails
TAIL_Q = 0.90


BLOCK = 50


def _ll_pareto(y: np.ndarray, u: float, al: float) -> np.ndarray:
    return math.log(al) + al * math.log(u) - (al + 1) * np.log(y)


def _ll_exponential(y: np.ndarray, u: float, lam: float) -> np.ndarray:
    return math.log(lam) - lam * (y - u)


def _ll_gauss(y: np.ndarray, u: float, sigma: float) -> np.ndarray:
    # |x| of a centred Gaussian, truncated below at u.
    tail = max(_norm_sf(u / sigma), 1e-300)
    return -math.log(sigma) - 0.5 * math.log(2 * math.pi) - y**2 / (2 * sigma**2) - \
        math.log(tail)


def _fit_gauss(y: np.ndarray, u: float) -> float:
    grid = np.exp(np.linspace(math.log(u / 5), math.log(u * 20), 400))
    ll = [float(_ll_gauss(y, u, g).sum()) for g in grid]
    return float(grid[int(np.argmax(ll))])


def _vuong(d: np.ndarray, block: int = BLOCK) -> tuple[float, float]:
    """Vuong z of per-bar log-likelihood differences (zero on bars below
    the threshold). The variance comes from sums over blocks of ``block``
    bars, so clustered exceedances do not inflate the statistic."""
    m = d.size // block
    if m < 10:
        return float("nan"), 1.0
    s = d[: m * block].reshape(m, block).sum(axis=1)
    sd = float(s.std(ddof=1))
    if sd == 0:
        return float("nan"), 1.0
    z = float(s.sum() / (math.sqrt(m) * sd))
    return z, _norm_sf(z)


def _tail(r: np.ndarray, *, alpha: float) -> dict[str, Any]:
    a = np.abs(np.nan_to_num(r, nan=0.0))
    k = int(a.size * SPLIT)
    u = float(np.quantile(a[:k], TAIL_Q))
    parts = {"train": a[:k], "test": a[k:]}
    counts = {n: int((x > u).sum()) for n, x in parts.items()}
    if u <= 0 or min(counts.values()) < 30:
        return {"status": "rejected", "primary_p": 1.0,
                "reasons": [f"too few exceedances ({counts['train']} train, "
                            f"{counts['test']} test; 30 needed)"],
                "statistic": {}, "parameters": {}}
    ytr = parts["train"][parts["train"] > u]
    al = float(ytr.size / np.log(ytr / u).sum())
    lam = float(1.0 / (ytr - u).mean())
    sig = _fit_gauss(ytr, u)
    split = {}
    for name, x in parts.items():
        m = x > u
        y = x[m]
        dg, de = np.zeros(x.size), np.zeros(x.size)
        dg[m] = _ll_pareto(y, u, al) - _ll_gauss(y, u, sig)
        de[m] = _ll_pareto(y, u, al) - _ll_exponential(y, u, lam)
        zg, pg = _vuong(dg)
        ze, pe = _vuong(de)
        split[name] = {"z_vs_gaussian": zg, "p_vs_gaussian": pg, "z_vs_exponential": ze,
                       "p_vs_exponential": pe, "exceedances": int(m.sum())}
    ptr, pte = split["train"]["p_vs_gaussian"], split["test"]["p_vs_gaussian"]
    reasons = []
    if ptr > alpha:
        reasons.append(f"training Vuong z = {split['train']['z_vs_gaussian']:.3g} does not "
                       f"favour the Pareto law over a Gaussian tail (p={ptr:.3g})")
    if pte > alpha:
        reasons.append(f"test Vuong z = {split['test']['z_vs_gaussian']:.3g} does not "
                       f"favour the Pareto law over a Gaussian tail (p={pte:.3g})")
    zte = split["test"]["z_vs_gaussian"]
    contradicted = bool(np.isfinite(zte) and zte < 0 and _norm_sf(-zte) <= alpha)
    return {"status": _status(ptr <= alpha, pte <= alpha, contradicted), "reasons": reasons,
            "primary_p": float(ptr),
            "statistic": {"threshold": u, "threshold_quantile": TAIL_Q, **split,
                          "vuong_block_bars": BLOCK, "gating_alternative": "gaussian",
                          "exponential_comparison": "reported, not required (low power)"},
            "parameters": {"tail_alpha": al, "exponential_rate": lam, "gaussian_sigma": sig}}


# ------------------------------------------------------------ levels
OFFSETS = np.linspace(0.05, 0.95, 99)
BAND = 0.02


def step_for(price: float) -> float:
    if not price > 0:
        raise TemplateError("prices must be positive")
    return 10.0 ** (math.floor(math.log10(price)) - 2)


def _count(x: np.ndarray, step: float, offset: float) -> int:
    frac = np.mod(x / step - offset, 1.0)
    return int(((frac <= BAND) | (frac >= 1 - BAND)).sum())


def _levels_split(x: np.ndarray, step: float) -> dict[str, Any]:
    x = _ok(x)
    obs = _count(x, step, 0.0)
    null = [_count(x, step, float(o)) for o in OFFSETS]
    p = null_p(float(obs), [float(v) for v in null])
    return {"round": obs, "offset_mean": float(np.mean(null)),
            "ratio": float(obs / np.mean(null)) if np.mean(null) > 0 else float("nan"),
            "p": float(p), "extremes": int(x.size)}


def _levels(high: np.ndarray, low: np.ndarray, close: np.ndarray, *,
            alpha: float) -> dict[str, Any]:
    k = int(close.size * SPLIT)
    step = step_for(float(np.nanmedian(close[:k])))
    tr = _levels_split(np.concatenate((high[:k], low[:k])), step)
    te = _levels_split(np.concatenate((high[k:], low[k:])), step)
    reasons = []
    for name, s in (("training", tr), ("test", te)):
        if s["p"] > alpha:
            reasons.append(f"{name} round-level count {s['round']} is not above the offset "
                           f"grids (mean {s['offset_mean']:.1f}, p={s['p']:.3g})")
    return {"status": _status(tr["p"] <= alpha, te["p"] <= alpha, False), "reasons": reasons,
            "primary_p": tr["p"],
            "statistic": {"step": step, "band_fraction_of_step": BAND, "train": tr,
                          "test": te, "offset_grids": int(OFFSETS.size)},
            "parameters": {"step": step, "round_ratio_train": tr["ratio"],
                           "round_ratio_test": te["ratio"]}}


# ------------------------------------------------------------ spread
def _spread(bars: Bars, *, alpha: float, null_runs: int, seed: int,
            shift: int = 0) -> dict[str, Any]:
    c = bars.close.astype(float)
    sp = bars.spread.astype(float) if bars.spread is not None else np.full(c.shape, np.nan)
    with np.errstate(divide="ignore", invalid="ignore"):
        rel = np.where(c > 0, sp / c, np.nan)
    if shift:
        rel = np.roll(rel, shift)
    y = np.full(c.shape, np.nan)
    y[:-1] = rel[1:]
    x = np.abs(_returns(bars)).reshape(-1, 1)
    n = c.size
    tr_s, _, te = splits(n)
    tr = np.zeros(n, dtype=bool)
    tr[tr_s] = True
    cf = _fit(x, y, tr)
    if cf is None:
        return {"status": "rejected", "primary_p": 1.0, "reasons": ["too few rows"],
                "statistic": {}, "parameters": {}}
    base = float(np.nanmean(y[tr]))
    score = _r2_on(x, y, cf, te, base)
    rng = np.random.default_rng(seed + 3571)
    null = []
    for s in rng.integers(max(1, n // 10), n - max(1, n // 10), size=null_runs):
        yy = np.roll(y, int(s))
        cc = _fit(x, yy, tr)
        null.append(_r2_on(x, yy, cc, te, float(np.nanmean(yy[tr]))) if cc is not None
                    else -math.inf)
    p = null_p(score, [v if np.isfinite(v) else -math.inf for v in null]) \
        if np.isfinite(score) else 1.0
    b = float(cf[1])
    reasons = []
    if not b > 0:
        reasons.append(f"b = {b:.3g} <= 0 contradicts adverse selection")
    if p > alpha:
        reasons.append(f"does not beat the shifted-spread null (p={p:.3g})")
    if not score > 0:
        reasons.append(f"no out-of-sample improvement (test R² {score:.3g})")
    status = "statistically_interesting" if not reasons else (
        "rejected" if (p > alpha or b <= 0) else "inconclusive")
    return {"status": status, "reasons": reasons, "primary_p": float(p),
            "statistic": {"test_r2": float(score)},
            "parameters": {"intercept": float(cf[0]), "b": b}}


# ------------------------------------------------------------ flow (M23)
def flow_columns(bars: Bars, scale: float | None = None) -> tuple[np.ndarray, np.ndarray, float]:
    """(signed flow, unsigned volume), both in units of ``scale`` (the median
    bar volume of the first 60% of rows unless given), and the scale."""
    f = microstructure.signed_flow(bars)
    v = np.asarray(bars.volume, dtype=float)
    q = f["signed"] if f is not None else np.full(v.shape, np.nan)
    if scale is None:
        k = int(v.size * SPLIT)
        ok = np.isfinite(q[:k]) & (v[:k] > 0)
        scale = float(np.median(v[:k][ok])) if ok.any() else float("nan")
    with np.errstate(divide="ignore", invalid="ignore"):
        return q / scale, np.where(np.isfinite(q), v / scale, np.nan), float(scale)


def _flow(bars: Bars, *, alpha: float, null_runs: int, seed: int,
          flip: bool = False) -> dict[str, Any]:
    x, vol, scale = flow_columns(bars)
    if flip:
        x = x * np.random.default_rng(seed + 4_000_037).choice((-1.0, 1.0), size=x.size)
    y = _returns(bars)
    n = y.size
    tr_s, _, te = splits(n)
    tr = np.zeros(n, dtype=bool)
    tr[tr_s] = True
    cf = _fit(x.reshape(-1, 1), y, tr)
    cu = _fit(vol.reshape(-1, 1), y, tr)
    if cf is None or cu is None or not np.isfinite(scale):
        return {"status": "rejected", "primary_p": 1.0, "reasons": ["too few rows"],
                "statistic": {}, "parameters": {}}
    base = float(np.nanmean(y[tr]))
    m = np.isfinite(x) & np.isfinite(y)
    score = _r2_on(np.nan_to_num(x).reshape(-1, 1), np.where(m, y, np.nan), cf, te, base)
    unsigned = _r2_on(np.nan_to_num(vol).reshape(-1, 1), np.where(m, y, np.nan), cu, te, base)
    rng = np.random.default_rng(seed + 6151)
    null = []
    for s in rng.integers(max(1, n // 10), n - max(1, n // 10), size=null_runs):
        xx = np.roll(x, int(s))
        cc = _fit(xx.reshape(-1, 1), y, tr)
        mm = np.isfinite(xx) & np.isfinite(y)
        null.append(_r2_on(np.nan_to_num(xx).reshape(-1, 1), np.where(mm, y, np.nan), cc, te,
                           base) if cc is not None else -math.inf)
    p = null_p(score, [v if np.isfinite(v) else -math.inf for v in null]) \
        if np.isfinite(score) else 1.0
    lam = float(cf[1])
    hac = microstructure.ols_hac(x[tr], y[tr])
    reasons = []
    if not lam > 0:
        reasons.append(f"lambda = {lam:.3g} <= 0 contradicts price impact")
    if p > alpha:
        reasons.append(f"does not beat the shifted-flow null (p={p:.3g})")
    if not score > 0:
        reasons.append(f"no out-of-sample skill (test R² {score:.3g})")
    elif not score > unsigned:
        reasons.append(f"test R² {score:.3g} is not above unsigned volume's {unsigned:.3g}")
    status = "statistically_interesting" if not reasons else (
        "rejected" if (p > alpha or lam <= 0) else "inconclusive")
    return {"status": status, "reasons": reasons, "primary_p": float(p),
            "statistic": {"test_r2": float(score), "unsigned_volume_test_r2": float(unsigned),
                          "flow_unit": "median bar volume of the training rows",
                          "hac_t_train": hac["t_slope"], "hac_lags": hac["hac_lags"]},
            "parameters": {"intercept": float(cf[0]), "lambda": lam, "flow_scale": scale,
                           "lambda_se_hac_train": hac["se_slope"]}}


# ------------------------------------------------------------ breaks (M23)
def block_signflip(r: np.ndarray, rng: np.random.Generator, block: int = BREAK_BLOCK
                   ) -> np.ndarray:
    signs = rng.choice((-1.0, 1.0), size=-(-r.size // block))
    return r * np.repeat(signs, block)[: r.size]


def drift_series(r: np.ndarray, phi: float | None = None) -> tuple[np.ndarray, float]:
    """Returns divided by a causal EWMA volatility, demeaned, then
    prewhitened with an AR(1) (``phi`` estimated here unless given), so
    short-range autocorrelation is not read as drift regimes."""
    z = regimes.ewma_standardised(np.nan_to_num(r))
    z = z[np.isfinite(z)]
    z = z - z.mean()
    if phi is None:
        phi = float(np.dot(z[1:], z[:-1]) / np.dot(z, z)) if z.size > 2 and z.any() else 0.0
    e = z[1:] - phi * z[:-1]
    return e - e.mean(), float(phi)


def drift_gain(e: np.ndarray, penalty: float | None = None) -> tuple[float, float, int]:
    """PELT's penalised gain in the mean of ``e``; the penalty used; the
    number of change points."""
    pen = 2.0 * math.log(max(e.size, 2)) if penalty is None else float(penalty)
    out = regimes.pelt(e, cost="mean", penalty=pen, min_size=BREAK_MIN_SEGMENT)
    return float(out["gain"]), pen, len(out["change_points"])


def drift_split(r: np.ndarray, rng: np.random.Generator, runs: int,
                penalty: float | None = None, phi: float | None = None) -> dict[str, Any]:
    e, phi = drift_series(r[np.isfinite(r)], phi)
    g, pen, k = drift_gain(e, penalty)
    null = [drift_gain(block_signflip(e, rng), pen)[0] for _ in range(runs)]
    return {"gain": g, "change_points": k, "penalty": pen, "ar1_phi": phi,
            "p": float(null_p(g, null)), "null_median": float(np.median(null)),
            "rows": int(e.size)}


def _breaks(r: np.ndarray, *, alpha: float, null_runs: int, seed: int) -> dict[str, Any]:
    runs = min(null_runs, BREAK_RUNS)
    rng = np.random.default_rng(seed + 130_363)
    x = r[np.isfinite(r)]
    k = int(x.size * SPLIT)
    tr, te = drift_split(x[:k], rng, runs), drift_split(x[k:], rng, runs)
    reasons = [f"{name} gain {s['gain']:.4g} is within the block sign-flip null "
               f"(p={s['p']:.3g})" for name, s in (("training", tr), ("test", te))
               if s["p"] > alpha]
    return {"status": _status(tr["p"] <= alpha, te["p"] <= alpha, False), "reasons": reasons,
            "primary_p": tr["p"],
            "statistic": {"train": tr, "test": te, "surrogates_per_null": runs,
                          "block_bars": BREAK_BLOCK, "min_segment": BREAK_MIN_SEGMENT},
            "parameters": {"gain_train": tr["gain"], "gain_test": te["gain"],
                           "penalty_train": tr["penalty"], "ar1_phi_train": tr["ar1_phi"],
                           "change_points_train": tr["change_points"],
                           "change_points_test": te["change_points"]}}


# ------------------------------------------------------------ physics (M21)
def _physics(t: Template, r: np.ndarray, *, alpha: float, null_runs: int, seed: int
             ) -> dict[str, Any]:
    """A physics claim on each split against its own surrogates
    (``research.infinity.physics``)."""
    claim = t.id.split(".", 1)[1]
    runs = min(null_runs, physics.RUNS)
    rng = np.random.default_rng(seed + 104_729)
    x = r[np.isfinite(r)]
    k = int(x.size * SPLIT)
    tr = physics.split_test(claim, x[:k], rng, runs)
    te = physics.split_test(claim, x[k:], rng, runs)

    def good(s: dict[str, Any]) -> bool:
        ok = s["p"] <= alpha and not s["wrong_side"]
        if claim == "low_dim_chaos":
            ok = ok and s["saturation"]["saturated"] and s["lambda1"] > 0
        return bool(ok)

    reasons = []
    for name, s in (("training", tr), ("test", te)):
        if claim == "low_dim_chaos" and not s["saturation"]["saturated"]:
            reasons.append(f"{name}: {s['saturation']['reason']}")
        elif claim == "low_dim_chaos" and not s["lambda1"] > 0:
            reasons.append(f"{name}: lambda1 = {s['lambda1']:.3g} is not positive")
        elif s["p"] > alpha:
            reasons.append(f"{name} value {s['value']:.4g} is within the surrogate null "
                           f"(p={s['p']:.3g})")
        elif s["wrong_side"]:
            reasons.append(f"{name} value {s['value']:.4g} is on the wrong side of the "
                           f"surrogate median")
    return {"status": _status(good(tr), good(te), bool(te["wrong_side"])), "reasons": reasons,
            "primary_p": tr["p"],
            "statistic": {"train": tr, "test": te, "surrogates_per_null": runs,
                          "physics_version": physics.VERSION},
            "parameters": {"value_train": tr["value"], "value_test": te["value"]}}


# ------------------------------------------------------------ entry point
def _placebo_bars(t: Template, bars: Bars, seed: int) -> Bars:
    """``bars`` with exactly the structure ``t`` claims removed."""
    rng = np.random.default_rng(seed + 2_000_003)
    r = np.nan_to_num(_returns(bars), nan=0.0)
    if t.family == "physics":
        r = physics.iaaft(r, rng)
    elif t.family == "breaks":
        r = block_signflip(r, rng)
    elif t.family == "scaling":
        r = _signflip(r, rng)
    elif t.family == "events":
        r = rng.permutation(r)
    elif t.family == "tail":
        ranks = np.argsort(np.argsort(r))
        z = np.array([_probit((i + 0.5) / r.size) for i in ranks])
        r = z * float(np.std(r))
    else:
        return bars
    c = float(bars.close[0]) * np.exp(np.cumsum(r))
    return Bars(instrument=bars.instrument, timeframe=bars.timeframe, t=bars.t, open=c,
                high=c, low=c, close=c, volume=bars.volume, source=bars.source,
                series=bars.series, meta={**bars.meta, "placebo": t.id})


def _probit(p: float) -> float:
    # Acklam's rational approximation; |error| < 1.2e-9, enough for ranks.
    a = (-3.969683028665376e01, 2.209460984245205e02, -2.759285104469687e02,
         1.383577518672690e02, -3.066479806614716e01, 2.506628277459239e00)
    b = (-5.447609879822406e01, 1.615858368580409e02, -1.556989798598866e02,
         6.680131188771972e01, -1.328068155288572e01)
    c = (-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e00,
         -2.549671010229297e00, 4.374664141464968e00, 2.938163982698783e00)
    d = (7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e00,
         3.754408661907416e00)
    if p < 0.02425:
        q = math.sqrt(-2 * math.log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / \
            ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
    if p > 1 - 0.02425:
        return -_probit(1 - p)
    q = p - 0.5
    s = q * q
    return (((((a[0] * s + a[1]) * s + a[2]) * s + a[3]) * s + a[4]) * s + a[5]) * q / \
        (((((b[0] * s + b[1]) * s + b[2]) * s + b[3]) * s + b[4]) * s + 1)


def run(
    template_id: str,
    st: dict[str, Any],
    bars: Bars,
    *,
    alpha: float = 0.05,
    null_runs: int = 99,
    seed: int = 0,
    placebo: bool = False,
) -> dict[str, Any]:
    """One template test on one series. ``st`` is ``engine.state(bars)``;
    ``bars`` must be the same rows. With ``placebo`` the test runs on data
    from which the claimed structure was removed."""
    t = get(template_id)
    ok, why = t.testable(bars)
    common = {"template": t.id, "discipline": t.discipline, "family": t.family,
              "placebo": placebo, "version": VERSION}
    if not ok:
        return {**common, "status": "not_testable", "reasons": [why], "primary_p": None}
    if t.linear:
        y = st["targets"][t.target].values
        if placebo:
            y = np.roll(y, y.size // 3)
        res = _linear(t, st["variables"], y, alpha=alpha, null_runs=null_runs, seed=seed)
    elif t.family == "spread":
        res = _spread(bars, alpha=alpha, null_runs=null_runs, seed=seed,
                      shift=len(bars) // 3 if placebo else 0)
    elif t.family == "flow":
        res = _flow(bars, alpha=alpha, null_runs=null_runs, seed=seed, flip=placebo)
    elif t.family == "levels":
        b = bars
        if placebo:
            f = 1.0371
            b = Bars(instrument=bars.instrument, timeframe=bars.timeframe, t=bars.t,
                     open=bars.open * f, high=bars.high * f, low=bars.low * f,
                     close=bars.close * f, volume=bars.volume, source=bars.source,
                     series=bars.series, meta=bars.meta)
        res = _levels(b.high.astype(float), b.low.astype(float), b.close.astype(float),
                      alpha=alpha)
    else:
        b = _placebo_bars(t, bars, seed) if placebo else bars
        r = _returns(b)
        if t.family == "scaling":
            res = _scaling(r, alpha=alpha, null_runs=null_runs, seed=seed)
        elif t.family == "physics":
            res = _physics(t, r, alpha=alpha, null_runs=null_runs, seed=seed)
        elif t.family == "breaks":
            res = _breaks(r, alpha=alpha, null_runs=null_runs, seed=seed)
        elif t.family == "events":
            res = _events(r, alpha=alpha, null_runs=null_runs, seed=seed)
        else:
            res = _tail(r, alpha=alpha)
    return {**common, "rows": len(bars), "model": t.model, "prediction": t.prediction,
            "baseline": t.baseline, "falsification": t.falsification,
            "limitations": list(t.limitations), **res}


def replicate(result: dict[str, Any], st: dict[str, Any], bars: Bars, *, alpha: float = 0.05,
              null_runs: int = 99, seed: int = 0) -> dict[str, Any]:
    """The same template on other data. A linear structure keeps its terms
    and must keep its signs; any other template must pass again on the same
    side (H) or with the same decay (Omori) or favour (tail)."""
    t = get(result["template"])
    if t.verifiable_by_m9:
        from research.infinity.mathlab import replicate as fixed

        y = st["targets"][t.target]
        out = fixed(result["structure_spec"], st["variables"], y, null_runs=null_runs,
                    alpha=alpha, seed=seed)
        out["template"] = t.id
        return out
    again = run(t.id, st, bars, alpha=alpha, null_runs=null_runs, seed=seed)
    reasons = list(again.get("reasons", []))
    if t.family == "scaling" and again.get("parameters"):
        h0 = result["parameters"].get("H_train")
        h1 = again["parameters"].get("H_train")
        if h0 is not None and h1 is not None and np.sign(h0 - 0.5) != np.sign(h1 - 0.5):
            reasons.append("H lies on the other side of 0.5")
    if again["status"] == "statistically_interesting" and not reasons:
        status = "reproduced"
    elif again["status"] == "not_testable":
        status = "inconclusive"
    else:
        status = "rejected" if again["status"] == "rejected" or reasons else "inconclusive"
    return {"status": status, "reasons": reasons, "p": again.get("primary_p"),
            "parameters": again.get("parameters", {}), "template": t.id, "rows": len(bars)}
