"""A verified Infinity equation as a causal trading signal (M15).

The Phase 08 strategy spec gains one condition kind, ``finding``, whose
value at bar t is

    s_t = x_t . c - center

where ``x_t`` is the stored structure (``structure_spec``: sparse terms, a
GP tree or a linear M14 template) built from the Infinity causal state at
the close of bar t, ``c`` are the stored coefficients and ``center`` is a
constant fixed when the strategy was invented (the training-split median of
``x . c``). Nothing is refitted when the signal is evaluated: the
coefficients are frozen, so a backtest, a walk-forward window or a paper
batch reads the same function. The intercept of the original fit is not
used: it is the mean drift, and a direction rule built on it would be a
buy-and-hold bet, not the finding.

Only the single-instrument state is supported. Derived features (M10) and
cross-asset inputs need other datasets and are refused here, so the
signal depends on the bars it is evaluated on and nothing else; the paper
engine's prefix check (``trading.paper._not_causal``) tests that.

This module is imported lazily by ``research.discovery.strategy`` so the
Phase 08 package has no import-time dependency on Infinity.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

VERSION = "15.0"
KEYS = {"record", "structure_spec", "window", "center", "target", "version"}
TARGETS = ("next_ret",)
KINDS = ("sparse", "gp", "template")


class SignalError(ValueError):
    pass


def _num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def check(sig: Any) -> dict[str, Any]:
    """Return the signal definition if it can be evaluated; raise otherwise."""
    if not isinstance(sig, dict):
        raise SignalError("finding must be an object")
    if set(sig) != KEYS:
        raise SignalError(f"finding needs exactly the keys {sorted(KEYS)}")
    if not isinstance(sig["record"], str) or not 1 <= len(sig["record"]) <= 64:
        raise SignalError("finding.record must name the source record")
    if sig["target"] not in TARGETS:
        raise SignalError(f"finding.target must be one of {TARGETS}: a direction needs a return")
    if sig["version"] != VERSION:
        raise SignalError(f"finding.version must be {VERSION}")
    if not isinstance(sig["window"], int) or isinstance(sig["window"], bool) \
            or not 2 <= sig["window"] <= 500:
        raise SignalError("finding.window must be an integer in [2, 500]")
    if not _num(sig["center"]):
        raise SignalError("finding.center must be a finite number")
    spec = sig["structure_spec"]
    if not isinstance(spec, dict) or spec.get("kind") not in KINDS:
        raise SignalError(f"finding.structure_spec.kind must be one of {KINDS}")
    coef = spec.get("coefficients")
    if not isinstance(coef, list) or not coef or not all(_num(c) for c in coef):
        raise SignalError("finding.structure_spec needs finite coefficients")
    if spec["kind"] in ("sparse", "template"):
        terms = spec.get("terms")
        if not isinstance(terms, list) or len(terms) != len(coef) \
                or not all(isinstance(t, str) for t in terms):
            raise SignalError("finding.structure_spec terms and coefficients must match")
    elif not isinstance(spec.get("tree"), list) or len(coef) != 1:
        raise SignalError("a gp structure needs a tree and one coefficient")
    if spec["kind"] == "template":
        from research.infinity.templates import TEMPLATES

        t = TEMPLATES.get(str(spec.get("template")))
        if t is None or not t.verifiable_by_m9:
            raise SignalError("only a linear, non-nested M14 template can be a signal")
    if len(coef) > 12:
        raise SignalError("finding.structure_spec has more than 12 terms")
    return sig


def raw(sig: dict[str, Any], bars: Any) -> np.ndarray:
    """``x . c`` at the close of every bar (NaN while inputs warm up)."""
    from research.infinity.engine import state
    from research.infinity.mathlab import _design

    check(sig)
    st = state(bars, window=int(sig["window"]))
    x = _design(sig["structure_spec"], st["variables"], st["targets"][sig["target"]].dimension)
    if x is None:
        raise SignalError("the stored structure cannot be built from the state variables")
    coef = np.asarray(sig["structure_spec"]["coefficients"], dtype=float)
    with np.errstate(all="ignore"):
        out = x @ coef
    out[~np.isfinite(out)] = np.nan
    return out


def values(sig: dict[str, Any], bars: Any) -> np.ndarray:
    return raw(sig, bars) - float(sig["center"])
