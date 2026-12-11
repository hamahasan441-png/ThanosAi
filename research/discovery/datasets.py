"""Offline, versioned dataset store.

A version is the SHA-256 of the canonical bar arrays, so identical content
always gets the same version and a version never changes once written. Each
version keeps a manifest with source, lineage (parent version and the
transform that produced it) and its quality report. Rejected versions are
stored for audit but ``load`` refuses them unless ``allow_rejected`` is set.
"""

from __future__ import annotations

import csv
import io
import json
import lzma
import re
import struct
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from research.discovery import data_quality
from research.discovery.bars import Bars, BarsError, resample, timeframe_seconds

_ID = re.compile(r"^[A-Za-z0-9_.-]{1,80}$")


class DatasetError(ValueError):
    pass


@dataclass
class DatasetVersion:
    dataset_id: str
    version: str
    manifest: dict[str, object]


def _check_id(value: str) -> str:
    if not _ID.match(value) or value in {".", ".."}:
        raise DatasetError(f"invalid identifier {value!r}")
    return value


class DatasetStore:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _dir(self, dataset_id: str, version: str) -> Path:
        return self.root / _check_id(dataset_id) / _check_id(version)

    def save(
        self,
        dataset_id: str,
        bars: Bars,
        *,
        parent: str | None = None,
        transform: str | None = None,
        notes: str = "",
    ) -> DatasetVersion:
        report = data_quality.assess(bars)
        version = bars.content_hash()[:20]
        target = self._dir(dataset_id, version)
        if (target / "manifest.json").exists():
            return self.get(dataset_id, version)
        target.mkdir(parents=True, exist_ok=False)
        arrays = {
            "t": bars.t,
            "open": bars.open,
            "high": bars.high,
            "low": bars.low,
            "close": bars.close,
            "volume": bars.volume,
        }
        if bars.spread is not None:
            arrays["spread"] = bars.spread
        if bars.buy_volume is not None:
            arrays["buy_volume"] = bars.buy_volume
        np.savez(target / "bars.npz", **arrays)
        manifest = {
            "dataset_id": dataset_id,
            "version": version,
            "content_hash": bars.content_hash(),
            "instrument": bars.instrument,
            "timeframe": bars.timeframe,
            "rows": len(bars),
            "start": int(bars.t[0]) if len(bars) else None,
            "end": int(bars.t[-1]) if len(bars) else None,
            "source": bars.source,
            "series": bars.series,
            "meta": bars.meta,
            "parent": parent,
            "transform": transform,
            "notes": notes,
            "created_at": time.time(),
            "quality": report.to_dict(),
            "accepted": report.accepted,
        }
        (target / "manifest.json").write_text(json.dumps(manifest, indent=2, default=str))
        return DatasetVersion(dataset_id, version, manifest)

    def get(self, dataset_id: str, version: str) -> DatasetVersion:
        path = self._dir(dataset_id, version) / "manifest.json"
        if not path.exists():
            raise DatasetError(f"dataset {dataset_id}@{version} not found")
        return DatasetVersion(dataset_id, version, json.loads(path.read_text()))

    def load(self, dataset_id: str, version: str, *, allow_rejected: bool = False) -> Bars:
        info = self.get(dataset_id, version)
        if not info.manifest["accepted"] and not allow_rejected:
            raise data_quality.DataRejected(_report_from(info.manifest["quality"]))
        with np.load(self._dir(dataset_id, version) / "bars.npz") as data:
            bars = Bars(
                instrument=str(info.manifest["instrument"]),
                timeframe=str(info.manifest["timeframe"]),
                t=data["t"],
                open=data["open"],
                high=data["high"],
                low=data["low"],
                close=data["close"],
                volume=data["volume"],
                spread=data["spread"] if "spread" in data.files else None,
                buy_volume=data["buy_volume"] if "buy_volume" in data.files else None,
                source=str(info.manifest["source"]),
                series=str(info.manifest["series"]),
                meta=dict(info.manifest.get("meta") or {}),
            )
        if bars.content_hash() != info.manifest["content_hash"]:
            raise DatasetError(f"dataset {dataset_id}@{version} failed its integrity check")
        bars.meta["dataset_id"] = dataset_id
        bars.meta["dataset_version"] = version
        return bars

    def derive_timeframe(self, dataset_id: str, version: str, timeframe: str) -> DatasetVersion:
        bars = self.load(dataset_id, version)
        try:
            higher = resample(bars, timeframe)
        except BarsError as exc:
            raise DatasetError(str(exc)) from exc
        return self.save(
            f"{dataset_id}.{timeframe.upper()}",
            higher,
            parent=f"{dataset_id}@{version}",
            transform=f"resample:{bars.timeframe}->{timeframe.upper()}",
        )

    def list(self) -> list[dict[str, object]]:
        out = []
        for manifest in sorted(self.root.glob("*/*/manifest.json")):
            m = json.loads(manifest.read_text())
            out.append(
                {
                    k: m[k]
                    for k in (
                        "dataset_id",
                        "version",
                        "instrument",
                        "timeframe",
                        "rows",
                        "start",
                        "end",
                        "source",
                        "series",
                        "parent",
                        "transform",
                        "accepted",
                        "created_at",
                    )
                }
                | {"score": m["quality"]["score"]}
            )
        return sorted(out, key=lambda r: r["created_at"])

    def lineage(self, dataset_id: str, version: str) -> list[dict[str, object]]:
        chain = []
        current: str | None = f"{dataset_id}@{version}"
        seen = set()
        while current and current not in seen:
            seen.add(current)
            did, ver = current.split("@", 1)
            m = self.get(did, ver).manifest
            chain.append({"dataset": current, "transform": m["transform"], "source": m["source"]})
            current = m["parent"]  # type: ignore[assignment]
        return chain


def _report_from(raw: dict) -> data_quality.QualityReport:
    issues = [data_quality.Issue(**i) for i in raw["issues"]]
    return data_quality.QualityReport(**{**raw, "issues": issues})


def parse_csv(
    text: str,
    *,
    instrument: str,
    timeframe: str,
    source: str,
    time_unit: str = "s",
) -> Bars:
    """Parse ``time,open,high,low,close[,volume][,spread]`` with a header row.

    ``time`` is UTC epoch seconds (``time_unit="ms"`` for milliseconds) or an
    ISO-8601 timestamp with an explicit UTC offset. A naive local time is
    rejected rather than guessed. Rows are kept as given so the quality gate
    can see duplicates and ordering problems.
    """
    from datetime import datetime

    timeframe_seconds(timeframe)
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames is None:
        raise DatasetError("CSV has no header")
    fields = [f.strip().lower() for f in reader.fieldnames]
    reader.fieldnames = fields
    required = {"time", "open", "high", "low", "close"}
    if not required.issubset(fields):
        raise DatasetError(f"CSV needs columns {sorted(required)}")
    cols: dict[str, list[float]] = {
        k: [] for k in ("open", "high", "low", "close", "volume", "spread")
    }
    times: list[int] = []
    for lineno, row in enumerate(reader, start=2):
        raw_t = (row.get("time") or "").strip()
        try:
            if re.fullmatch(r"-?\d+(\.\d+)?", raw_t):
                value = float(raw_t)
                times.append(int(value // 1000) if time_unit == "ms" else int(value))
            else:
                stamp = datetime.fromisoformat(raw_t.replace("Z", "+00:00"))
                if stamp.tzinfo is None:
                    raise DatasetError(f"line {lineno}: timestamp has no timezone")
                times.append(int(stamp.timestamp()))
            for k in ("open", "high", "low", "close"):
                cols[k].append(float(row[k]))
            cols["volume"].append(float(row.get("volume") or 0.0))
            if "spread" in fields:
                cols["spread"].append(float(row.get("spread") or "nan"))
        except (TypeError, ValueError) as exc:
            if isinstance(exc, DatasetError):
                raise
            raise DatasetError(f"line {lineno}: {exc}") from exc
    if len(times) > 2_000_000:
        raise DatasetError("CSV is larger than the 2,000,000-row limit")
    return Bars(
        instrument=instrument.upper(),
        timeframe=timeframe.upper(),
        t=np.array(times, dtype=np.int64),
        open=cols["open"],
        high=cols["high"],
        low=cols["low"],
        close=cols["close"],
        volume=cols["volume"],
        spread=cols["spread"] if "spread" in fields else None,
        source=source,
        series="historical",
    )


def decode_bi5_bars(
    payload: bytes,
    *,
    instrument: str,
    day_start: int,
    point: int,
) -> Bars:
    """Decode a Dukascopy minute ``.bi5`` file keeping every record.

    Unlike ``research.market_data.dukascopy.decode_bi5_candles`` (which skips
    bad records for display), this keeps them, so the quality gate reports
    and rejects them instead of hiding them. Volume is the float32 field.
    """
    raw = lzma.decompress(payload, format=lzma.FORMAT_ALONE)
    rows = len(raw) // 24
    t, o, h, lo, c, v = ([] for _ in range(6))
    for i in range(rows):
        shift, op, cl, low, high, vol = struct.unpack_from(">5if", raw, i * 24)
        t.append(day_start + shift)
        o.append(op / point)
        c.append(cl / point)
        lo.append(low / point)
        h.append(high / point)
        v.append(vol)
    return Bars(
        instrument=instrument.upper(),
        timeframe="M1",
        t=t,
        open=o,
        high=h,
        low=lo,
        close=c,
        volume=v,
        source="dukascopy",
        series="historical",
    )
