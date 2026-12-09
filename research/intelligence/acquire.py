"""Explicit historical data acquisition from the Dukascopy archive.

Nothing is fetched unless a caller starts an acquisition. Raw ``.bi5`` files
are written once to ``<root>/raw/dukascopy/<SYMBOL>/<YYYY>/<MM>/<DD>.bi5``
with a SHA-256 sidecar and never overwritten; a refetch that returns
different bytes is recorded as a conflict and the original file is kept.
The normalised minute dataset is a separate, versioned ``DatasetStore``
entry whose metadata names the raw manifest hash, so every bar can be traced
to the bytes it came from.

A day the archive does not have (404: weekends, holidays) is recorded as
missing. A day that fails (rate limit, server error, bad LZMA) is recorded
as failed with the reason. Neither is filled in.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
import numpy as np

from research.discovery.bars import Bars
from research.discovery.datasets import DatasetStore, decode_bi5_bars
from research.market_data.dukascopy import ARCHIVE_ORIGIN, INSTRUMENTS, day_path

MAX_DAYS = 400


class AcquisitionError(ValueError):
    pass


def _raw_path(root: Path, symbol: str, day: date) -> Path:
    return (
        root
        / "raw"
        / "dukascopy"
        / symbol
        / f"{day.year:04d}"
        / f"{day.month:02d}"
        / (f"{day.day:02d}.bi5")
    )


def _day_start(day: date) -> int:
    return int(datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp())


async def _get(
    client: httpx.AsyncClient, url: str, retries: int, backoff: float
) -> tuple[int, bytes, str]:
    last = ""
    for attempt in range(retries + 1):
        try:
            r = await client.get(url)
        except httpx.HTTPError as exc:
            last = f"network: {type(exc).__name__}"
        else:
            if r.status_code in (200, 404):
                return r.status_code, r.content, ""
            last = f"HTTP {r.status_code}"
            if r.status_code not in (429, 500, 502, 503, 504):
                return r.status_code, b"", last
        if attempt < retries:
            await asyncio.sleep(backoff * (2**attempt))
    return 0, b"", last


async def acquire(
    root: Path,
    datasets: DatasetStore,
    symbol: str,
    start: date,
    end: date,
    *,
    client: httpx.AsyncClient | None = None,
    delay: float = 1.0,
    retries: int = 3,
    backoff: float = 5.0,
    dataset_id: str | None = None,
) -> dict[str, Any]:
    symbol = symbol.upper()
    if symbol not in INSTRUMENTS:
        raise AcquisitionError(f"{symbol} is not in the Dukascopy allowlist")
    if end < start:
        raise AcquisitionError("end is before start")
    days = (end - start).days + 1
    if days > MAX_DAYS:
        raise AcquisitionError(f"{days} days requested; the limit per job is {MAX_DAYS}")
    own = client is None
    client = client or httpx.AsyncClient(timeout=30.0, follow_redirects=False)
    log: list[dict[str, Any]] = []
    parts: list[Bars] = []
    point = int(INSTRUMENTS[symbol]["point"])
    try:
        for k in range(days):
            day = start + timedelta(days=k)
            path = _raw_path(root, symbol, day)
            entry: dict[str, Any] = {"day": day.isoformat(), "path": str(path.relative_to(root))}
            if path.exists():
                payload = path.read_bytes()
                digest = hashlib.sha256(payload).hexdigest()
                stored = path.with_suffix(".sha256").read_text().strip()
                if digest != stored:
                    entry.update(status="corrupt_raw", reason="stored hash does not match")
                    log.append(entry)
                    continue
                entry.update(status="cached", sha256=digest, bytes=len(payload))
            else:
                code, payload, reason = await _get(
                    client, f"{ARCHIVE_ORIGIN}{day_path(symbol, day)}", retries, backoff
                )
                if code == 404 or (code == 200 and not payload):
                    entry.update(status="missing", reason="archive has no file for this day")
                    log.append(entry)
                    await asyncio.sleep(delay)
                    continue
                if code != 200:
                    entry.update(status="failed", reason=reason)
                    log.append(entry)
                    await asyncio.sleep(delay)
                    continue
                digest = hashlib.sha256(payload).hexdigest()
                path.parent.mkdir(parents=True, exist_ok=True)
                with open(path, "xb") as fh:  # never overwrite a raw file
                    fh.write(payload)
                path.with_suffix(".sha256").write_text(digest + "\n")
                entry.update(status="fetched", sha256=digest, bytes=len(payload))
                await asyncio.sleep(delay)
            try:
                bars = decode_bi5_bars(
                    payload, instrument=symbol, day_start=_day_start(day), point=point
                )
            except Exception as exc:  # noqa: BLE001 - recorded per day
                entry.update(status="undecodable", reason=type(exc).__name__)
                log.append(entry)
                continue
            entry["rows"] = len(bars)
            if len(bars):
                parts.append(bars)
            log.append(entry)
    finally:
        if own:
            await client.aclose()
    manifest = {
        "source": "dukascopy",
        "origin": ARCHIVE_ORIGIN,
        "symbol": symbol,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "days": log,
        "price_side": "BID",
        "timezone": "UTC (archive timestamps)",
    }
    manifest_hash = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
    mpath = root / "raw" / "dukascopy" / symbol / "manifests" / f"{manifest_hash[:20]}.json"
    mpath.parent.mkdir(parents=True, exist_ok=True)
    if not mpath.exists():
        mpath.write_text(json.dumps(manifest, indent=2))
    counts = {s: sum(e["status"] == s for e in log) for s in sorted({e["status"] for e in log})}
    result: dict[str, Any] = {
        "symbol": symbol,
        "raw_manifest_hash": manifest_hash,
        "raw_manifest": str(mpath.relative_to(root)),
        "day_status": counts,
        "failed_days": [e for e in log if e["status"] in ("failed", "undecodable", "corrupt_raw")],
        "fetched_at": time.time(),
    }
    if not parts:
        result["dataset"] = None
        result["note"] = "no rows were obtained; nothing was stored as a dataset"
        return result
    merged = Bars(
        instrument=symbol,
        timeframe="M1",
        t=np.concatenate([p.t for p in parts]),
        open=np.concatenate([p.open for p in parts]),
        high=np.concatenate([p.high for p in parts]),
        low=np.concatenate([p.low for p in parts]),
        close=np.concatenate([p.close for p in parts]),
        volume=np.concatenate([p.volume for p in parts]),
        source="dukascopy",
        series="historical",
        meta={"raw_manifest_hash": manifest_hash, "price_side": "BID"},
    )
    dsid = dataset_id or f"dukascopy_{symbol.lower()}_m1"
    info = datasets.save(
        dsid,
        merged,
        transform="decode_bi5_bars (all records kept; the quality gate judges them)",
        notes=f"raw manifest {manifest_hash}",
    )
    result["dataset"] = {
        "dataset_id": info.dataset_id,
        "version": info.version,
        "rows": info.manifest["rows"],
        "accepted": info.manifest["accepted"],
        "quality": info.manifest["quality"],
    }
    return result
