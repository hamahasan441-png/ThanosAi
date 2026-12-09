"""MT5 bridge wiring (Phase 13).

The bridge is read-only telemetry: ``research/trading/mt5.py`` defines the
protocol and has no order message. It is configured only when
``THANOS_MT5_BRIDGE_SECRET`` is set; otherwise its status is
``not_configured`` and every message is refused.

Closed bars the EA sends are appended to one dataset per terminal, symbol
and timeframe (``mt5.<terminal>.<symbol>.<tf>``). Each save is a new
immutable dataset version. Only bars newer than the last stored bar are
appended, so bar indices of earlier versions never shift. Bars whose
time basis is unknown are not stored as datasets.
"""

from __future__ import annotations

import re
import time
from typing import Any

import numpy as np

from app.config.settings import Settings
from research.discovery.bars import Bars
from research.discovery.datasets import DatasetError, DatasetStore
from research.trading.contracts import SymbolSpec
from research.trading.mt5 import Bridge
from research.trading.store import TradingStore

_SAFE = re.compile(r"[^A-Za-z0-9_.-]")


def mt5_dataset_id(terminal_id: str, symbol: str, timeframe: str) -> str:
    return _SAFE.sub("_", f"mt5.{terminal_id}.{symbol}.{timeframe}")[:80]


def latest_version(datasets: DatasetStore, dataset_id: str) -> dict[str, Any] | None:
    rows = [d for d in datasets.list() if d["dataset_id"] == dataset_id]
    return max(rows, key=lambda d: (d["end"] or 0, d["created_at"])) if rows else None


def build_bridge(settings: Settings, store: TradingStore, datasets: DatasetStore | None) -> Bridge:
    secret = settings.mt5_bridge_secret.get_secret_value() if settings.mt5_bridge_secret else None
    bridge = Bridge(
        store,
        secret,
        stale_s=settings.mt5_stale_seconds,
        heartbeat_timeout_s=settings.mt5_heartbeat_timeout_seconds,
        # The Phase 13 shared-secret signature only on explicit opt-in. The
        # v2 verifier (per-terminal keys) is attached by the security runtime.
        legacy_v1=settings.mt5_legacy_v1,
    )

    def on_bars(
        tid: str, symbol: str, tf: str, rows: list[dict[str, Any]], meta: dict[str, Any]
    ) -> dict[str, Any]:
        if datasets is None:
            return {"saved": False, "reason": "THANOS_RESEARCH_DATA_PATH is not set"}
        if meta.get("time_basis") != "utc_from_current_server_offset":
            return {"saved": False, "reason": "bar times were not converted to UTC by the EA"}
        did = mt5_dataset_id(tid, symbol, tf)
        prev = latest_version(datasets, did)
        old: Bars | None = None
        if prev is not None:
            try:
                old = datasets.load(did, prev["version"], allow_rejected=True)
            except DatasetError:
                old = None
        last = int(old.t[-1]) if old is not None and len(old) else None
        new = [r for r in rows if last is None or r["time"] > last]
        if not new:
            return {"saved": False, "reason": "no bars newer than the stored ones"}
        point = _symbol_value(store, tid, symbol, "point")
        t = np.array([r["time"] for r in new], dtype=np.int64)
        cols = {
            k: np.array([r[k] for r in new], dtype=float) for k in ("open", "high", "low", "close")
        }
        vol = np.array([r["tick_volume"] if r["tick_volume"] is not None else np.nan for r in new])
        if point is not None:
            spread = np.array(
                [
                    r["spread_points"] * point if r["spread_points"] is not None else np.nan
                    for r in new
                ]
            )
        else:
            spread = None  # spread in points cannot be converted without the point size
        if old is not None:
            t = np.concatenate([old.t, t])
            cols = {k: np.concatenate([getattr(old, k), v]) for k, v in cols.items()}
            vol = np.concatenate([old.volume, vol])
            if old.spread is not None and spread is not None:
                spread = np.concatenate([old.spread, spread])
            elif old.spread is not None or spread is not None:
                spread = None  # mixed: drop rather than invent the missing part
        bars = Bars(
            instrument=symbol,
            timeframe=tf,
            t=t,
            volume=vol,
            spread=spread,
            source="mt5_bridge",
            series="historical",
            meta={
                "terminal_id": tid,
                "volume_kind": "tick_volume",
                "time_basis": meta.get("time_basis"),
                "server_utc_offset_s": meta.get("server_utc_offset_s"),
                "data_types": ["ohlcv_candles"]
                + (["spread_observations"] if spread is not None else []),
            },
            **cols,
        )
        saved = datasets.save(
            did,
            bars,
            parent=prev["version"] if prev else None,
            transform="mt5_append",
            notes="closed bars from the MT5 bridge; tick volume is not traded volume",
        )
        return {
            "saved": True,
            "dataset_id": did,
            "version": saved.version,
            "rows": len(bars),
            "accepted": bool(saved.manifest["accepted"]),
        }

    bridge.on_bars = on_bars
    return bridge


def _symbol_value(store: TradingStore, tid: str, symbol: str, key: str) -> float | None:
    term = store.terminal(tid)
    rec = ((term or {}).get("state") or {}).get("symbols", {}).get(symbol)
    if not rec:
        return None
    v = rec.get(key, {}).get("value")
    return float(v) if isinstance(v, (int, float)) else None


def spec_from_terminals(bridge: Bridge, store: TradingStore, symbol: str) -> SymbolSpec | None:
    """A symbol specification from a paired terminal's fresh data, or None.
    Stale or partial data is not used (the operator-declared spec is next)."""
    now = time.time()
    for term in store.terminals():
        if not term["paired"]:
            continue
        rec = (term["state"] or {}).get("symbols", {}).get(symbol)
        if not rec:
            continue
        src = min((v.get("source_time") or 0) for v in rec.values())
        if now - src > max(bridge.stale_s, 300.0):
            continue

        def v(k: str) -> Any:
            return rec.get(k, {}).get("value")

        try:
            spec = SymbolSpec.from_dict(
                {
                    "symbol": symbol,
                    "source": "mt5",
                    "as_of": src,
                    "digits": int(v("digits")) if v("digits") is not None else None,
                    "point": v("point"),
                    "tick_size": v("tick_size"),
                    "tick_value": v("tick_value"),
                    "contract_size": v("contract_size"),
                    "volume_min": v("volume_min"),
                    "volume_max": v("volume_max"),
                    "volume_step": v("volume_step"),
                    "stops_level": int(v("stops_level")) if v("stops_level") is not None else None,
                    "freeze_level": int(v("freeze_level"))
                    if v("freeze_level") is not None
                    else None,
                    "margin_per_lot": v("margin_initial"),
                    "currency_base": v("currency_base"),
                    "currency_profit": v("currency_profit"),
                    "currency_margin": v("currency_margin"),
                }
            )
        except ValueError:
            continue
        if not spec.missing():
            return spec
    return None
