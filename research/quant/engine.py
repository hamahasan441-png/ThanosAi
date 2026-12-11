"""Universal market data engine (M20): one catalogue and one resolver over every source.

The providers (Binance, Dukascopy candles, Dukascopy ticks, MT5 exports), the
stored dataset versions with their provenance and quality, and the live and
extension feeds already exist side by side. This module reads them together:

- ``catalogue`` lists, per instrument and timeframe, every source that can
  serve it with its capabilities (spread, taker flow, ticks, live following),
  every stored version with its quality state and columns, and every feed.
- ``resolve`` answers "which source gives this instrument and timeframe with
  these properties?" with a provider and the reason it was chosen, or a
  refusal that names what each candidate lacks.

Nothing here fetches, writes or ranks data quality beyond what the quality
gate recorded. A capability is what the provider publishes; it is not a claim
that a particular stored version carries it (the version's own columns say
that).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

from research.discovery.bars import timeframe_seconds
from research.discovery.datasets import DatasetStore
from research.quant import instruments
from research.quant.feeds import FeedService
from research.quant.providers import Provider
from research.quant.store import QuantStore

NEEDS = ("spread", "flow", "ticks", "follow")
_NEED_TYPES = {
    "spread": "spread_observations",
    "flow": "taker_buy_volume",
    "ticks": "tick_data",
}
_NEED_TEXT = {
    "spread": "quoted spreads",
    "flow": "taker-buy volume (signed order flow)",
    "ticks": "tick data",
    "follow": "live following of closed bars",
}


class EngineError(ValueError):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


def _columns(root: Path, dataset_id: str, version: str) -> set[str]:
    """Optional columns of a stored version, from the npz directory (no arrays are read)."""
    path = root / dataset_id / version / "bars.npz"
    try:
        with np.load(path) as data:
            return set(data.files)
    except (OSError, ValueError):
        return set()


class MarketDataEngine:
    def __init__(
        self,
        store: QuantStore,
        datasets: DatasetStore,
        providers: dict[str, Provider],
        feeds: FeedService | None = None,
    ) -> None:
        self.store = store
        self.datasets = datasets
        self.providers = providers
        self.feeds = feeds

    # ------------------------------------------------------------ sources
    def _source(self, mapping: instruments.ProviderSymbol) -> dict[str, Any]:
        p = self.providers.get(mapping.provider_id)
        types = set(mapping.data_types)
        out: dict[str, Any] = {
            "provider_id": mapping.provider_id,
            "provider_symbol": mapping.symbol,
            "price_side": mapping.price_side,
            "timeframes": list(mapping.timeframes),
            "data_types": sorted(types),
            "capabilities": {
                "spread": "spread_observations" in types,
                "flow": "taker_buy_volume" in types,
                "ticks": "tick_data" in types,
                "follow": bool(p and p.followable),
            },
            "installed": p is not None,
        }
        if p is None:
            out.update(configured=False, configuration_note="provider is not installed here",
                       live_tested=False, historical_coverage="")
            return out
        ok, why = p.configured()
        summary = self.store.provider_summary(p.id)
        out.update(
            configured=ok,
            configuration_note=why,
            live_tested=bool(summary["live_tested"]),
            historical_coverage=p.coverage,
        )
        return out

    # ---------------------------------------------------------- catalogue
    def catalogue(self, instrument: str | None = None) -> dict[str, Any]:
        wanted = instruments.normalize(instrument) if instrument else None
        states = self.store.assessment_states()
        prov = self.store.provenance_all()
        stored: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for d in self.datasets.list():
            if wanted and d["instrument"] != wanted:
                continue
            key = f"{d['dataset_id']}@{d['version']}"
            cols = _columns(self.datasets.root, str(d["dataset_id"]), str(d["version"]))
            p = prov.get(key)
            stored.setdefault((str(d["instrument"]), str(d["timeframe"])), []).append(
                {
                    "dataset": key,
                    "rows": d["rows"],
                    "start": d["start"],
                    "end": d["end"],
                    "series": d["series"],
                    "parent": d["parent"],
                    "accepted": d["accepted"],
                    "quality_state": states.get(key, "not_assessed"),
                    "provider": p["provider_id"] if p else d["source"],
                    "has_provenance": p is not None,
                    "spread": "spread" in cols,
                    "flow": "buy_volume" in cols,
                }
            )
        feeds: dict[tuple[str, str], list[dict[str, Any]]] = {}
        if self.feeds is not None:
            for f in self.feeds.list(limit=200):
                if wanted and f["instrument"] != wanted:
                    continue
                feeds.setdefault((f["instrument"], f["timeframe"]), []).append(
                    {
                        k: f[k]
                        for k in ("feed_id", "provider_id", "status", "cursor", "extends",
                                  "until", "last_snapshot", "rows")
                    }
                )
        entries = []
        keys: set[tuple[str, str]] = set(stored) | set(feeds)
        known = [i for i in instruments.INSTRUMENTS.values() if not wanted or i.symbol == wanted]
        for inst in known:
            for m in inst.providers:
                for tf in m.timeframes:
                    keys.add((inst.symbol, tf))
        for sym, tf in sorted(keys):
            inst_obj = instruments.INSTRUMENTS.get(sym)
            sources = (
                [self._source(m) for m in inst_obj.providers if tf in m.timeframes]
                if inst_obj
                else []
            )
            versions = sorted(stored.get((sym, tf), []), key=lambda r: (r["end"] or 0))
            usable = [v for v in versions if v["accepted"] and v["series"] == "historical"]
            entries.append(
                {
                    "instrument": sym,
                    "asset_class": inst_obj.asset_class if inst_obj else None,
                    "registered": inst_obj is not None,
                    "timeframe": tf,
                    "sources": sources,
                    "datasets": versions,
                    "feeds": feeds.get((sym, tf), []),
                    "freshest": usable[-1]["dataset"] if usable else None,
                    "freshest_end": usable[-1]["end"] if usable else None,
                }
            )
        return {
            "metadata_version": instruments.metadata_version(),
            "entries": entries,
            "note": (
                "capabilities are what each provider publishes; a stored version's own "
                "spread and flow flags say what it carries"
            ),
        }

    # ------------------------------------------------------------ resolve
    def resolve(
        self,
        instrument: str,
        timeframe: str,
        needs: list[str] | tuple[str, ...] = (),
        start: int | None = None,
        end: int | None = None,
    ) -> dict[str, Any]:
        unknown = [n for n in needs if n not in NEEDS]
        if unknown:
            raise EngineError("invalid_request", f"unknown needs {unknown}; use {list(NEEDS)}")
        if start is not None and end is not None and end <= start:
            raise EngineError("invalid_request", "end must be after start")
        try:
            inst = instruments.get(instrument)
        except instruments.InstrumentError as exc:
            raise EngineError("unknown_instrument", str(exc), 404) from exc
        tf = timeframe.upper()
        candidates = []
        for m in inst.providers:
            src = self._source(m)
            missing = []
            if tf not in m.timeframes:
                missing.append(f"does not serve {tf}")
            for n in needs:
                if not src["capabilities"][n]:
                    missing.append(f"does not publish {_NEED_TEXT[n]}")
            if not src["installed"]:
                missing.append("is not installed here")
            elif not src["configured"]:
                missing.append(f"is not configured: {src['configuration_note']}")
            candidates.append({**src, "ok": not missing, "missing": missing})
        ok = [c for c in candidates if c["ok"]]
        # Prefer a provider with a recorded live acquisition, then one that can follow,
        # then the order of the instrument registry (stable, documented, not a quality score).
        order = {c["provider_id"]: i for i, c in enumerate(candidates)}
        ok.sort(key=lambda c: (not c["live_tested"], not c["capabilities"]["follow"],
                               order[c["provider_id"]]))
        chosen = ok[0] if ok else None
        if chosen is None:
            reason = "no source serves this: " + "; ".join(
                f"{c['provider_id']} {', '.join(c['missing'])}" for c in candidates
            )
        else:
            parts = [f"{chosen['provider_id']} serves {inst.symbol} {tf}"]
            if needs:
                parts.append("with " + ", ".join(_NEED_TEXT[n] for n in needs))
            parts.append("live tested" if chosen["live_tested"] else "not yet live tested")
            reason = "; ".join(parts)
        covering = []
        entry = next(
            (e for e in self.catalogue(inst.symbol)["entries"] if e["timeframe"] == tf), None
        )
        for v in (entry or {}).get("datasets", []):
            if not v["accepted"] or v["series"] != "historical":
                continue
            if "spread" in needs and not v["spread"]:
                continue
            if "flow" in needs and not v["flow"]:
                continue
            if start is not None and (v["start"] is None or v["start"] > start):
                continue
            if end is not None and (v["end"] is None or v["end"] < end - timeframe_seconds(tf)):
                continue
            covering.append(v["dataset"])
        return {
            "instrument": inst.symbol,
            "timeframe": tf,
            "needs": list(needs),
            "range": [start, end],
            "chosen": chosen["provider_id"] if chosen else None,
            "reason": reason,
            "candidates": [
                {k: c[k] for k in ("provider_id", "ok", "missing", "capabilities",
                                   "live_tested", "price_side")}
                for c in candidates
            ],
            "stored_versions_covering": covering,
        }

