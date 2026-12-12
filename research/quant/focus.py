"""Research focus: the pairs and timeframes the owner chose to research (M27).

A target is one registered instrument and one timeframe, for example EURUSD H1.
The focus holds at most three. Nothing autonomous runs outside it: an
autonomous Market Intelligence scan reads the focus instead of every stored
dataset, and while a focus is set, research requests on other instruments
are refused with ``outside_research_focus``.

A dataset serves a target when it is the target's instrument and its
timeframe divides the target's (M1 data can be resampled to H1; H4 data
cannot serve an H1 target). With no focus, a request that names its data
explicitly behaves as before M27.
"""

from __future__ import annotations

from typing import Any

from research.discovery.bars import timeframe_seconds
from research.quant import instruments
from research.quant.providers import Provider

TIMEFRAMES = ("M1", "M5", "M15", "M30", "H1", "H4", "D1")
MAX_TARGETS = 3


class FocusError(ValueError):
    def __init__(self, code: str, message: str, status_code: int = 400,
                 details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code
        self.details = details


def _derivable(native: tuple[str, ...]) -> dict[str, str]:
    """Each timeframe reachable from the provider's native ones, and from which."""
    out: dict[str, str] = {}
    for tf in TIMEFRAMES:
        if tf in native:
            out[tf] = tf
            continue
        step = timeframe_seconds(tf)
        for src in native:
            s = timeframe_seconds(src)
            if s < step and step % s == 0:
                out[tf] = src
                break
    return out


def options(providers: dict[str, Provider]) -> list[dict[str, Any]]:
    """Every registered instrument with the timeframes its sources can serve."""
    out = []
    for inst in instruments.INSTRUMENTS.values():
        by_tf: dict[str, list[dict[str, Any]]] = {}
        for m in inst.providers:
            prov = providers.get(m.provider_id)
            if prov is None:
                continue
            configured, _ = prov.configured()
            for tf, src in _derivable(m.timeframes).items():
                by_tf.setdefault(tf, []).append({
                    "provider_id": m.provider_id,
                    "native": tf == src,
                    "from_timeframe": src,
                    "price_side": m.price_side,
                    "configured": configured,
                    "followable": prov.followable,
                    "coverage": prov.coverage,
                })
        out.append({
            "instrument": inst.symbol,
            "name": inst.name,
            "asset_class": inst.asset_class,
            "timeframes": [{"timeframe": tf, "sources": by_tf[tf]}
                           for tf in TIMEFRAMES if tf in by_tf],
        })
    return out


def normalize(targets: list[dict[str, Any]]) -> list[dict[str, str]]:
    if len(targets) > MAX_TARGETS:
        raise FocusError("too_many_targets", f"a focus holds at most {MAX_TARGETS} targets")
    out: list[dict[str, str]] = []
    for t in targets:
        try:
            inst = instruments.get(str(t.get("instrument", "")))
        except instruments.InstrumentError as exc:
            raise FocusError("unknown_instrument", str(exc), 404) from exc
        tf = str(t.get("timeframe", "")).upper()
        if tf not in TIMEFRAMES:
            raise FocusError("invalid_timeframe", f"timeframe must be one of {TIMEFRAMES}")
        served = {x for m in inst.providers for x in _derivable(m.timeframes)}
        if tf not in served:
            raise FocusError("timeframe_not_served", f"no source serves {inst.symbol} {tf}")
        item = {"instrument": inst.symbol, "timeframe": tf}
        if item in out:
            raise FocusError("duplicate_target", f"{inst.symbol} {tf} is listed twice")
        out.append(item)
    return out


def serves(targets: list[dict[str, str]], instrument: str, timeframe: str) -> bool:
    """Whether data of ``instrument`` at ``timeframe`` can serve one of the targets."""
    try:
        sym = instruments.normalize(instrument)
    except instruments.InstrumentError:
        sym = instrument.upper()
    try:
        step = timeframe_seconds(timeframe)
    except ValueError:
        return False
    for t in targets:
        if t["instrument"] != sym:
            continue
        target = timeframe_seconds(t["timeframe"])
        if step <= target and target % step == 0:
            return True
    return False


def outside(targets: list[dict[str, str]], items: list[tuple[str, str]]) -> list[str]:
    """The ``instrument timeframe`` items that serve no target (empty when no focus)."""
    if not targets:
        return []
    return [f"{i} {tf}" for i, tf in items if not serves(targets, i, tf)]


def require(targets: list[dict[str, str]], items: list[tuple[str, str]], what: str) -> None:
    bad = outside(targets, items)
    if bad:
        names = ", ".join(f"{t['instrument']} {t['timeframe']}" for t in targets)
        raise FocusError(
            "outside_research_focus",
            f"{what} uses {', '.join(bad)}, outside the research focus ({names}); "
            "change the focus first",
            409,
            {"outside": bad, "targets": targets},
        )
