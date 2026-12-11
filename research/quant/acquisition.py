"""Historical acquisition: bounded chunks, checkpoints, resume and lineage.

An acquisition is a ledger of chunks. Each worker call (``step``) fetches
pending chunks until its time budget, a cancellation, or a rate limit, and
checkpoints every chunk. Raw responses are stored once, content-addressed,
and never overwritten. When no chunk is pending the acquisition is
finalized:

- every chunk fetched or confirmed empty, rows present: ``completed``; the
  raw bytes are re-parsed, normalized and registered as a dataset version
  with provenance and a quality assessment;
- some chunks failed, were rate limited or were invalid: ``partial``. No
  dataset is registered; the chunk ledger and raw files remain, and
  ``resume`` retries the failed and rate-limited chunks;
- nothing usable: ``failed`` or ``no_data``.

A live feed (``research.quant.feeds``) steps its segment acquisitions with
``register=False``: a complete segment ends ``completed`` without a dataset
version of its own, and the feed registers its snapshots instead.

Long runs are driven by the Phase 10 workflow task ``market_data.acquire``;
this module has no queue, thread or scheduler of its own.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
from sqlalchemy.exc import IntegrityError

from research.discovery.bars import Bars, timeframe_seconds
from research.discovery.datasets import DatasetStore
from research.discovery.store import code_version
from research.quant import instruments, quality
from research.quant.providers import (
    PARSER_VERSION,
    Chunk,
    ClientFactory,
    Parsed,
    Provider,
    ProviderError,
    RequestOptions,
    default_client,
)
from research.quant.store import QuantStore, digest

NORMALIZATION_VERSION = "11.1"
ACTIVE = ("queued", "running")
TERMINAL = ("completed", "partial", "failed", "cancelled", "no_data")
RESUMABLE = ("partial", "failed", "cancelled")


class AcquisitionError(ValueError):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


@dataclass(frozen=True)
class AcquisitionLimits:
    max_concurrent: int = 2
    max_bars: int = 2_000_000
    max_raw_bytes: int = 512 * 1024 * 1024
    batch_seconds: float = 40.0
    max_wait_s: float = 120.0
    max_consecutive_failures: int = 3


def _epoch(value: Any) -> int:
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, str):
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        return int(stamp.timestamp())
    if hasattr(value, "year"):
        return int(datetime(value.year, value.month, value.day, tzinfo=timezone.utc).timestamp())
    raise AcquisitionError("invalid_range", f"cannot read time {value!r}")


class AcquisitionService:
    def __init__(
        self,
        store: QuantStore,
        datasets: DatasetStore,
        data_root: Path,
        providers: dict[str, Provider],
        limits: AcquisitionLimits | None = None,
        *,
        client_factory: ClientFactory | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.store = store
        self.datasets = datasets
        self.root = Path(data_root)
        self.providers = providers
        self.limits = limits or AcquisitionLimits()
        # An injected client is a test or replay transport: its successes do
        # not mark a provider as live-tested.
        self.live = client_factory is None
        self.client_factory = client_factory or default_client
        self.sleep = sleep
        self.clock = clock

    # ------------------------------------------------------------------ create
    def provider(self, provider_id: str) -> Provider:
        p = self.providers.get(provider_id)
        if p is None:
            raise AcquisitionError("unknown_provider", f"no provider {provider_id}", 404)
        return p

    def create(
        self,
        *,
        provider_id: str,
        instrument: str,
        timeframe: str,
        start: Any,
        end: Any,
        options: dict[str, Any] | None = None,
        requested_by: str = "api",
    ) -> tuple[dict[str, Any], bool]:
        p = self.provider(provider_id)
        ok, why = p.configured()
        if not ok:
            raise AcquisitionError("provider_not_configured", why, 409)
        try:
            inst = instruments.get(instrument)
            mapping = instruments.provider_symbol(inst.symbol, provider_id)
        except instruments.InstrumentError as exc:
            raise AcquisitionError("unsupported_instrument", str(exc)) from exc
        tf = timeframe.upper()
        if tf not in mapping.timeframes or tf not in p.timeframes:
            raise AcquisitionError(
                "unsupported_timeframe",
                f"{provider_id} serves {inst.symbol} at {list(mapping.timeframes)}, not {tf}",
            )
        a, b = _epoch(start), _epoch(end)
        now = int(self.clock())
        if b <= a:
            raise AcquisitionError("invalid_range", "end must be after start")
        if b > now:
            raise AcquisitionError(
                "invalid_range", "end is in the future; only history is acquired"
            )
        days = (b - a) / 86400
        if days > p.max_days:
            raise AcquisitionError(
                "range_too_large", f"{days:.0f} days requested; {provider_id} allows {p.max_days}"
            )
        bars = (b - a) // timeframe_seconds(tf)
        if bars > self.limits.max_bars:
            raise AcquisitionError(
                "range_too_large", f"{bars} bars requested; the limit is {self.limits.max_bars}"
            )
        opts_raw = {k: v for k, v in (options or {}).items() if v is not None}
        opts = RequestOptions(**opts_raw)
        try:
            chunks = p.chunks(mapping, tf, a, b, opts)
        except ProviderError as exc:
            raise AcquisitionError("invalid_request", str(exc)) from exc
        key = digest({"p": provider_id, "i": inst.symbol, "tf": tf, "a": a, "b": b, "o": opts_raw})
        existing = self.store.acquisition_by_key(key)
        if existing is not None:
            return existing, False
        if self.store.count_acquisitions(ACTIVE) >= self.limits.max_concurrent:
            raise AcquisitionError(
                "too_many_acquisitions",
                f"{self.limits.max_concurrent} acquisitions are already queued or running",
                429,
            )
        self.store.record_instruments([inst.to_dict()], instruments.metadata_version())
        row = {
            "id": "qa_" + key[:29],
            "idempotency_key": key,
            "provider_id": provider_id,
            "instrument": inst.symbol,
            "provider_symbol": mapping.symbol,
            "timeframe": tf,
            "start": a,
            "end": b,
            "options": opts_raw,
            "status": "queued",
            "chunks_total": len(chunks),
            "requested_by": requested_by[:80],
            "live": self.live,
        }
        try:
            acq = self.store.create_acquisition(
                row, [(c.seq, c.start, c.end, c.key) for c in chunks]
            )
        except IntegrityError:
            existing = self.store.acquisition_by_key(key)
            if existing is None:
                raise
            return existing, False
        return acq, True

    def get(self, acquisition_id: str) -> dict[str, Any]:
        acq = self.store.acquisition(acquisition_id)
        if acq is None:
            raise AcquisitionError("unknown_acquisition", f"no acquisition {acquisition_id}", 404)
        return acq

    def detail(self, acquisition_id: str) -> dict[str, Any]:
        acq = self.get(acquisition_id)
        chunks = self.store.chunks(acquisition_id)
        counts: dict[str, int] = {}
        for c in chunks:
            counts[c["status"]] = counts.get(c["status"], 0) + 1
        problems = [c for c in chunks if c["status"] in ("failed", "rate_limited", "invalid")]
        return {
            **acq,
            "chunk_status": counts,
            "problem_chunks": problems[:50],
            "progress": round(acq["chunks_done"] / max(1, acq["chunks_total"]), 4),
        }

    def cancel(self, acquisition_id: str) -> dict[str, Any]:
        acq = self.get(acquisition_id)
        if acq["status"] in TERMINAL:
            raise AcquisitionError("not_cancellable", f"acquisition is {acq['status']}", 409)
        self.store.update_acquisition(acquisition_id, cancel_requested=True)
        if acq["status"] == "queued":
            # Nothing is fetching it yet: finish it here instead of waiting for a worker.
            return self._finish_cancelled(acquisition_id)
        return self.get(acquisition_id)

    def resume(self, acquisition_id: str) -> dict[str, Any]:
        acq = self.get(acquisition_id)
        if acq["status"] not in RESUMABLE:
            raise AcquisitionError("not_resumable", f"acquisition is {acq['status']}", 409)
        if self.store.count_acquisitions(ACTIVE) >= self.limits.max_concurrent:
            raise AcquisitionError("too_many_acquisitions", "too many active acquisitions", 429)
        for c in self.store.chunks(acquisition_id):
            if c["status"] in ("failed", "rate_limited"):
                self.store.update_chunk(acquisition_id, c["seq"], status="pending")
        return self.store.update_acquisition(
            acquisition_id, status="queued", cancel_requested=False, error=None, finished_at=None
        )

    def attach_workflow(self, acquisition_id: str, run_id: str) -> None:
        self.store.update_acquisition(acquisition_id, workflow_run_id=run_id)

    # -------------------------------------------------------------------- step
    def _raw_path(self, provider_id: str, sha: str) -> Path:
        return self.root / "raw" / provider_id / sha[:2] / f"{sha}.bin"

    def _keep_raw(self, provider_id: str, payload: bytes) -> str:
        sha = hashlib.sha256(payload).hexdigest()
        path = self._raw_path(provider_id, sha)
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(payload)
            tmp.replace(path)
        self.store.raw_object(sha, provider_id, str(path.relative_to(self.root)), len(payload))
        return sha

    def _read_raw(self, provider_id: str, sha: str) -> bytes:
        data = self._raw_path(provider_id, sha).read_bytes()
        if hashlib.sha256(data).hexdigest() != sha:
            raise AcquisitionError("raw_corrupt", f"raw object {sha} failed its hash check", 500)
        return data

    def raw(self, provider_id: str, sha: str) -> bytes:
        """A stored raw object after its SHA-256 check (M24 tick replay)."""
        if not (len(sha) == 64 and all(c in "0123456789abcdef" for c in sha)):
            raise AcquisitionError("raw_missing", "not a raw object hash", 404)
        if not self._raw_path(provider_id, sha).exists():
            raise AcquisitionError("raw_missing", f"raw object {sha[:12]}… is not stored", 404)
        return self._read_raw(provider_id, sha)

    def step(
        self, acquisition_id: str, budget_s: float | None = None, *, register: bool = True
    ) -> dict[str, Any]:
        """Advance one bounded batch. Returns the acquisition and ``done``.

        ``register=False`` (feed segments) finalizes a complete acquisition
        without registering a dataset version.
        """
        budget = self.limits.batch_seconds if budget_s is None else budget_s
        deadline = self.clock() + budget
        acq = self.get(acquisition_id)
        if acq["status"] in TERMINAL:
            return {"done": True, **acq}
        p = self.provider(acq["provider_id"])
        mapping = instruments.provider_symbol(acq["instrument"], acq["provider_id"])
        opts = RequestOptions(**acq["options"])
        if acq["status"] == "queued":
            acq = self.store.update_acquisition(
                acquisition_id, status="running", started_at=acq["started_at"] or self.clock()
            )
        failures = 0
        fetched = 0
        stop_reason = ""
        client = self.client_factory()
        try:
            for c in self.store.chunks(acquisition_id):
                if c["status"] != "pending":
                    continue
                if self.get(acquisition_id)["cancel_requested"]:
                    return {"done": True, **self._finish_cancelled(acquisition_id)}
                # At least one chunk per call, so a tiny budget still progresses.
                if fetched and self.clock() >= deadline:
                    return {"done": False, **self.get(acquisition_id)}
                chunk = Chunk(c["seq"], c["start"], c["end"], c["key"])
                outcome = self._chunk(p, client, mapping, acq, chunk, opts, c["attempts"])
                fetched += 1
                if outcome == "rate_limited":
                    stop_reason = "rate_limited"
                    break
                if outcome == "failed":
                    failures += 1
                    if failures >= self.limits.max_consecutive_failures:
                        stop_reason = f"{failures} consecutive chunk failures"
                        break
                else:
                    failures = 0
                if outcome == "raw_limit":
                    stop_reason = "raw byte limit reached"
                    break
        finally:
            client.close()
        if stop_reason:
            # Leave the remaining chunks pending: finalize marks them unfetched.
            return {"done": True, **self.finalize(acquisition_id, stop_reason, register=register)}
        return {"done": True, **self.finalize(acquisition_id, register=register)}

    def _chunk(
        self,
        p: Provider,
        client: Any,
        mapping: instruments.ProviderSymbol,
        acq: dict[str, Any],
        chunk: Chunk,
        opts: RequestOptions,
        attempts: int,
    ) -> str:
        aid = acq["acquisition_id"]
        result = None
        for k in range(p.retries + 1):
            attempts += 1
            result = p.fetch(client, mapping, acq["timeframe"], chunk, opts)
            if result.status in ("ok", "no_data", "invalid"):
                break
            if k < p.retries:
                wait = result.retry_after_s or p.backoff_s * (2**k)
                self.sleep(min(wait, self.limits.max_wait_s))
        assert result is not None
        meta = {"http": result.http_status, **result.meta}
        if result.status == "rate_limited":
            self.store.update_chunk(
                aid,
                chunk.seq,
                status="rate_limited",
                attempts=attempts,
                http_status=result.http_status,
                reason=result.reason,
                meta=meta,
            )
            self.store.provider_event(
                p.id,
                "rate_limited",
                acquisition_id=aid,
                http_status=result.http_status,
                detail=result.reason,
                live=self.live,
            )
            return "rate_limited"
        if result.status == "failed":
            self.store.update_chunk(
                aid,
                chunk.seq,
                status="failed",
                attempts=attempts,
                http_status=result.http_status,
                reason=result.reason,
                meta=meta,
            )
            self.store.provider_event(
                p.id,
                "failure",
                acquisition_id=aid,
                http_status=result.http_status,
                detail=result.reason,
                live=self.live,
            )
            self.sleep(p.pace_s)
            return "failed"
        if result.status in ("no_data", "invalid"):
            self.store.update_chunk(
                aid,
                chunk.seq,
                status=result.status,
                attempts=attempts,
                http_status=result.http_status,
                reason=result.reason,
                meta=meta,
            )
            self._progress(aid)
            self.sleep(p.pace_s)
            return result.status
        sha = self._keep_raw(p.id, result.payload)
        try:
            parsed = p.parse(result.payload, mapping, acq["timeframe"], chunk, opts)
        except ProviderError as exc:
            self.store.update_chunk(
                aid,
                chunk.seq,
                status="invalid",
                attempts=attempts,
                raw_sha256=sha,
                http_status=result.http_status,
                reason=str(exc)[:500],
                meta=meta,
            )
            self._progress(aid)
            return "invalid"
        meta["invalid_samples"] = parsed.invalid_samples
        meta["notes"] = parsed.notes
        self.store.update_chunk(
            aid,
            chunk.seq,
            status="done",
            attempts=attempts,
            raw_sha256=sha,
            http_status=result.http_status,
            reason="",
            rows=len(parsed.t),
            invalid=parsed.invalid,
            out_of_range=parsed.out_of_range,
            meta=meta,
        )
        cur = self._progress(aid, raw=len(result.payload), rows=len(parsed.t))
        self.sleep(p.pace_s)
        if cur["raw_bytes"] > self.limits.max_raw_bytes:
            return "raw_limit"
        return "done"

    def _progress(self, aid: str, raw: int = 0, rows: int = 0) -> dict[str, Any]:
        cur = self.get(aid)
        return self.store.update_acquisition(
            aid,
            chunks_done=cur["chunks_done"] + 1,
            raw_bytes=cur["raw_bytes"] + raw,
            rows=cur["rows"] + rows,
        )

    def _finish_cancelled(self, aid: str) -> dict[str, Any]:
        report = self._report(self.get(aid), self.store.chunks(aid), None, None, "cancelled")
        return self.store.update_acquisition(
            aid, status="cancelled", finished_at=self.clock(), report=report
        )

    # ---------------------------------------------------------------- finalize
    def segment(self, acquisition_id: str) -> tuple[Parsed, dict[str, int]]:
        """The rows of every fetched chunk, re-parsed from the verified raw store."""
        acq = self.get(acquisition_id)
        return self._merge(acq, self.store.chunks(acquisition_id))

    def _merge(
        self, acq: dict[str, Any], chunks: list[dict[str, Any]]
    ) -> tuple[Parsed, dict[str, int]]:
        p = self.provider(acq["provider_id"])
        mapping = instruments.provider_symbol(acq["instrument"], acq["provider_id"])
        opts = RequestOptions(**acq["options"])
        merged = Parsed()
        spreads: list[float] = []
        buys: list[float] = []
        has_spread = has_buy = False
        for c in chunks:
            if c["status"] != "done" or not c["raw_sha256"]:
                continue
            part = p.parse(
                self._read_raw(p.id, c["raw_sha256"]),
                mapping,
                acq["timeframe"],
                Chunk(c["seq"], c["start"], c["end"], c["key"]),
                opts,
            )
            for name in ("t", "open", "high", "low", "close", "volume"):
                getattr(merged, name).extend(getattr(part, name))
            if part.spread is not None:
                has_spread = True
                spreads.extend(part.spread)
            else:
                spreads.extend([float("nan")] * len(part.t))
            if part.buy_volume is not None:
                has_buy = True
                buys.extend(part.buy_volume)
            else:
                buys.extend([float("nan")] * len(part.t))
            merged.invalid += part.invalid
            merged.out_of_range += part.out_of_range
        merged.spread = spreads if has_spread else None
        merged.buy_volume = buys if has_buy else None
        t = np.asarray(merged.t, dtype=np.int64)
        stats = {
            "out_of_order": int((np.diff(t) < 0).sum()) if len(t) > 1 else 0,
            "duplicate_identical_removed": 0,
            "duplicate_conflicting": 0,
        }
        if len(t):
            rows = list(
                zip(
                    merged.t,
                    merged.open,
                    merged.high,
                    merged.low,
                    merged.close,
                    merged.volume,
                    strict=True,
                )
            )
            seen: dict[int, tuple[float, ...]] = {}
            keep = []
            for i, row in enumerate(rows):
                prev = seen.get(row[0])
                if prev is None:
                    seen[row[0]] = row[1:]
                    keep.append(i)
                elif prev == row[1:]:
                    stats["duplicate_identical_removed"] += 1
                else:
                    stats["duplicate_conflicting"] += 1
                    keep.append(i)  # kept: the quality gate rejects conflicting duplicates
            if len(keep) != len(rows):
                for name in ("t", "open", "high", "low", "close", "volume"):
                    vals = getattr(merged, name)
                    setattr(merged, name, [vals[i] for i in keep])
                if merged.spread is not None:
                    merged.spread = [merged.spread[i] for i in keep]
                if merged.buy_volume is not None:
                    merged.buy_volume = [merged.buy_volume[i] for i in keep]
        return merged, stats

    def _raw_manifest(self, acq: dict[str, Any], chunks: list[dict[str, Any]]) -> tuple[str, str]:
        manifest = {
            "acquisition_id": acq["acquisition_id"],
            "provider_id": acq["provider_id"],
            "provider_symbol": acq["provider_symbol"],
            "timeframe": acq["timeframe"],
            "range": [acq["start"], acq["end"]],
            "parser_version": PARSER_VERSION,
            "chunks": [[c["seq"], c["key"], c["status"], c["raw_sha256"]] for c in chunks],
        }
        h = digest(manifest)
        path = self.root / "raw" / acq["provider_id"] / "manifests" / f"{h[:24]}.json"
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(manifest, indent=1))
        return h, str(path.relative_to(self.root))

    def _report(
        self,
        acq: dict[str, Any],
        chunks: list[dict[str, Any]],
        stats: dict[str, int] | None,
        assessment: dict[str, Any] | None,
        state: str,
        raw_hash: str | None = None,
        normalized_hash: str | None = None,
        stop_reason: str = "",
    ) -> dict[str, Any]:
        counts: dict[str, int] = {}
        for c in chunks:
            counts[c["status"]] = counts.get(c["status"], 0) + 1
        https: dict[str, int] = {}
        for c in chunks:
            if c["http_status"] is not None:
                https[str(c["http_status"])] = https.get(str(c["http_status"]), 0) + 1
        cov = (assessment or {}).get("coverage") or {}
        return {
            "acquisition_id": acq["acquisition_id"],
            "provider_id": acq["provider_id"],
            "instrument": acq["instrument"],
            "provider_symbol": acq["provider_symbol"],
            "timeframe": acq["timeframe"],
            "requested_range": [acq["start"], acq["end"]],
            "actual_range": [cov.get("actual_start"), cov.get("actual_end")],
            "record_count": sum(c["rows"] for c in chunks),
            "missing_intervals": cov.get("gaps", [])[:50],
            "missing_bars": cov.get("missing_bars"),
            "duplicates": stats or {},
            "invalid_records": sum(c["invalid"] for c in chunks),
            "out_of_range_records": sum(c["out_of_range"] for c in chunks),
            "chunk_status": counts,
            "http_status_counts": https,
            "raw_data_hash": raw_hash,
            "normalized_data_hash": normalized_hash,
            "acquired_at": self.clock(),
            "provider_response_metadata": [c["meta"] for c in chunks if c["meta"]][-3:],
            "completion_state": state,
            "stop_reason": stop_reason,
            "live_network": acq["live"],
            "parser_version": PARSER_VERSION,
            "normalization_version": NORMALIZATION_VERSION,
        }

    def finalize(self, aid: str, stop_reason: str = "", *, register: bool = True) -> dict[str, Any]:
        acq = self.get(aid)
        chunks = self.store.chunks(aid)
        status_count = {
            s: sum(c["status"] == s for c in chunks)
            for s in ("pending", "done", "no_data", "failed", "rate_limited", "invalid")
        }
        incomplete = (
            status_count["failed"]
            + status_count["rate_limited"]
            + status_count["invalid"]
            + status_count["pending"]
        )
        raw_hash, raw_path = self._raw_manifest(acq, chunks)
        p_id = acq["provider_id"]
        if status_count["done"] == 0:
            state = "no_data" if incomplete == 0 else "failed"
            report = self._report(acq, chunks, None, None, state, raw_hash, None, stop_reason)
            report["raw_manifest"] = raw_path
            if stop_reason != "rate_limited":  # a rate limit was already recorded per chunk
                self.store.provider_event(
                    p_id,
                    "failure" if state == "failed" else "no_data",
                    acquisition_id=aid,
                    http_status=None,
                    detail=stop_reason or state,
                    live=self.live,
                )
            return self.store.update_acquisition(
                aid,
                status=state,
                finished_at=self.clock(),
                report=report,
                error=stop_reason or None,
            )
        merged, stats = self._merge(acq, chunks)
        inst = instruments.get(acq["instrument"])
        mapping = instruments.provider_symbol(acq["instrument"], p_id)
        bars = Bars(
            instrument=inst.symbol,
            timeframe=acq["timeframe"],
            t=merged.t,
            open=merged.open,
            high=merged.high,
            low=merged.low,
            close=merged.close,
            volume=merged.volume,
            spread=merged.spread,
            buy_volume=merged.buy_volume,
            source=p_id,
            series="historical",
            meta={
                "acquisition_id": aid,
                "provider_symbol": acq["provider_symbol"],
                "price_side": mapping.price_side,
                "raw_manifest_hash": raw_hash,
                "normalization_version": NORMALIZATION_VERSION,
            },
        )
        summary = self.store.provider_summary(p_id)
        assessment = quality.assess(
            bars,
            instrument=inst,
            mapping=mapping,
            requested=(acq["start"], acq["end"]),
            acquisition={
                "failed_chunks": status_count["failed"] + status_count["invalid"],
                "rate_limited_chunks": status_count["rate_limited"],
                "pending_chunks": status_count["pending"],
                "invalid_records": merged.invalid,
            },
            provider_live_tested=summary["live_tested"] or self.live,
        ).to_dict()
        if incomplete:
            # Partial data is never registered as a dataset version.
            report = self._report(
                acq,
                chunks,
                stats,
                assessment,
                "partial",
                raw_hash,
                bars.content_hash(),
                stop_reason,
            )
            report["raw_manifest"] = raw_path
            report["quality_state_if_registered"] = assessment["state"]
            self.store.provider_event(
                p_id,
                "partial",
                acquisition_id=aid,
                http_status=None,
                detail=stop_reason or f"{incomplete} chunks not fetched",
                live=self.live,
            )
            return self.store.update_acquisition(
                aid,
                status="partial",
                finished_at=self.clock(),
                report=report,
                error=stop_reason or None,
            )
        if not register:
            report = self._report(
                acq, chunks, stats, assessment, "completed", raw_hash, bars.content_hash(),
                stop_reason,
            )
            report.update(
                raw_manifest=raw_path,
                registered=False,
                quality_state_if_registered=assessment["state"],
            )
            self.store.provider_event(
                p_id,
                "success",
                acquisition_id=aid,
                http_status=200,
                detail=f"{len(bars)} rows (feed segment, not registered)",
                live=self.live,
            )
            return self.store.update_acquisition(
                aid, status="completed", finished_at=self.clock(), report=report
            )
        dataset_id = f"{p_id}_{inst.symbol.lower()}_{acq['timeframe'].lower()}"
        new_version = bars.content_hash()[:20]
        previous = [
            d
            for d in self.datasets.list()
            if d["dataset_id"] == dataset_id and d["version"] != new_version
        ]
        parent = f"{dataset_id}@{previous[-1]['version']}" if previous else None
        info = self.datasets.save(
            dataset_id,
            bars,
            parent=parent,
            transform=(
                f"quant acquisition {aid} "
                f"(parser {PARSER_VERSION}, normalization {NORMALIZATION_VERSION})"
            ),
            notes=f"raw manifest {raw_hash}",
        )
        self.store.add_provenance(
            {
                "dataset_id": dataset_id,
                "version": info.version,
                "instrument": inst.symbol,
                "timeframe": acq["timeframe"],
                "provider_id": p_id,
                "source_id": f"{p_id}:{acq['provider_symbol']}",
                "acquisition_id": aid,
                "parameters": {
                    "start": acq["start"],
                    "end": acq["end"],
                    "options": acq["options"],
                    "provider_symbol": acq["provider_symbol"],
                },
                "normalization_version": NORMALIZATION_VERSION,
                "validation_version": quality.VALIDATION_VERSION,
                "raw_hash": raw_hash,
                "normalized_hash": bars.content_hash(),
                "code_version": code_version(),
                "instrument_metadata_version": instruments.metadata_version(),
                "parent": parent,
                "relation": "supersedes" if parent else None,
            }
        )
        assessment_id = self.store.add_assessment(dataset_id, info.version, assessment)
        report = self._report(
            acq, chunks, stats, assessment, "completed", raw_hash, bars.content_hash(), stop_reason
        )
        report.update(
            raw_manifest=raw_path,
            quality_state=assessment["state"],
            assessment_id=assessment_id,
            phase08_gate_accepted=info.manifest["accepted"],
        )
        self.store.provider_event(
            p_id,
            "success",
            acquisition_id=aid,
            http_status=200,
            detail=f"{len(bars)} rows {dataset_id}@{info.version}",
            live=self.live,
        )
        return self.store.update_acquisition(
            aid,
            status="completed",
            finished_at=self.clock(),
            report=report,
            dataset_id=dataset_id,
            dataset_version=info.version,
        )


def provider_state(provider: Provider, summary: dict[str, Any], now: float) -> str:
    """One of the explicit capability states."""
    ok, _ = provider.configured()
    if not ok:
        return "not_configured"
    fail_at = summary.get("last_failure_at") or 0
    ok_at = summary.get("last_success_at") or 0
    partial_at = summary.get("last_partial_at") or 0
    if (
        summary.get("last_failure_kind") == "rate_limited"
        and fail_at > ok_at
        and now - fail_at < 3600
    ):
        return "rate_limited"
    if fail_at > max(ok_at, partial_at) and now - fail_at < 86400:
        return "unavailable"
    if partial_at > ok_at:
        return "partially_available"
    if summary.get("live_tested"):
        return "available"
    return "unverified"
