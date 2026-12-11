"""Live market data feeds (M19): keep a dataset current from closed bars.

A feed follows one instrument and timeframe from one followable provider.
Each poll (the workflow task ``market_data.follow``, fired by a Phase 10
interval schedule) records the range from the feed's cursor to the newest
boundary that closed at least the provider's settle time ago. The range is
fetched as an ordinary acquisition stepped with ``register=False``: the same
chunk ledger, content-addressed raw store, retries, pacing and provider
health as any other acquisition. Nothing here fetches on its own.

- Closed bars only: a range ends on the provider's boundary (the timeframe,
  or the hour for tick files) no later than ``now - settle``.
- Checkpoints: the cursor moves only when a segment is recorded. An
  interrupted segment is an acquisition with a ledger; the next poll steps
  or resumes it, so a crash or a restart loses no fetched chunk.
- Gaps: chunks that were empty, unreadable, or still unfetched after
  ``MAX_SEGMENT_ATTEMPTS`` polls, and bar slots missing inside fetched
  chunks, go to the gap ledger. Nothing fills them.
- Snapshots: the rows up to the cursor become an immutable dataset version
  with provenance and a quality assessment. Each snapshot extends the
  previous one and names it as its parent.
- Pause, resume and stop change the feed; the API also switches its
  schedule. A stopped feed keeps its segments, gaps and snapshots.
- Extension feeds (M20): ``extends="id@version"`` continues an existing
  dataset version from the bar after its last one, from the same provider,
  instrument, timeframe and price side. Its snapshots are new versions of
  that dataset whose first rows are the base, exactly (checked on every
  snapshot). With ``until`` the feed is a bounded historical fetch: it stops
  itself once the cursor reaches the bound, after a final snapshot.

A feed has no path to a broker and places no orders.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError

from research.discovery.bars import Bars, timeframe_seconds
from research.discovery.datasets import DatasetError, DatasetStore
from research.discovery.store import code_version
from research.quant import instruments, quality
from research.quant.acquisition import (
    ACTIVE,
    NORMALIZATION_VERSION,
    AcquisitionError,
    AcquisitionService,
)
from research.quant.providers import PARSER_VERSION, Provider, ProviderError, RequestOptions
from research.quant.store import (
    FeedGapRow,
    FeedRow,
    FeedSegmentRow,
    FeedSnapshotRow,
    QuantStore,
    digest,
    new_id,
)

STATES = ("active", "paused", "stopped")
MIN_POLL_S = 60.0  # the workflow scheduler's minimum interval
MAX_POLL_S = 86_400.0
MIN_SNAPSHOT_EVERY_S = 3_600.0
MAX_SNAPSHOT_EVERY_S = 30 * 86_400.0
MAX_BACKFILL_DAYS = 366
MAX_SEGMENT_DAYS = 7
# A bounded (``until``) feed reads settled history, so its segments may be longer.
MAX_HISTORY_SEGMENT_DAYS = 31
MAX_SEGMENT_ATTEMPTS = 3
# A poll that dies keeps its lease this long; then another poll may take over.
LEASE_S = 300.0
MAX_GAPS_PER_SEGMENT = 500
GAP_KINDS = ("no_data", "invalid_file", "unfetched", "missing_bars")


class FeedError(ValueError):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


@dataclass(frozen=True)
class FeedLimits:
    max_feeds: int = 8  # active or paused


def _floor(value: int, step: int) -> int:
    return value - value % step


def _runs(missing: np.ndarray, step: int) -> list[tuple[int, int]]:
    """Contiguous slot runs as ``[start, end)``."""
    if len(missing) == 0:
        return []
    breaks = np.flatnonzero(np.diff(missing) != step)
    starts = np.r_[0, breaks + 1]
    ends = np.r_[breaks, len(missing) - 1]
    return [(int(missing[a]), int(missing[b]) + step) for a, b in zip(starts, ends, strict=True)]


def merge_gaps(gaps: list[tuple[int, int, str, str]]) -> list[tuple[int, int, str, str]]:
    """Join gaps of the same kind that touch. Input order does not matter."""
    out: list[tuple[int, int, str, str]] = []
    for a, b, kind, reason in sorted(gaps):
        if out and out[-1][2] == kind and out[-1][1] >= a:
            pa, pb, _, preason = out[-1]
            out[-1] = (pa, max(pb, b), kind, preason)
        else:
            out.append((a, b, kind, reason))
    return out


class FeedService:
    def __init__(
        self,
        store: QuantStore,
        datasets: DatasetStore,
        acquisitions: AcquisitionService,
        limits: FeedLimits | None = None,
        *,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.store = store
        self.datasets = datasets
        self.acquisitions = acquisitions
        self.limits = limits or FeedLimits()
        self.clock = clock or acquisitions.clock

    # ------------------------------------------------------------- records
    @staticmethod
    def _dict(r: FeedRow) -> dict[str, Any]:
        return {
            "feed_id": r.id,
            "provider_id": r.provider_id,
            "instrument": r.instrument,
            "provider_symbol": r.provider_symbol,
            "timeframe": r.timeframe,
            "status": r.status,
            "start": r.start,
            "cursor": r.cursor,
            "poll_s": r.poll_s,
            "snapshot_every_s": r.snapshot_every_s,
            "settle_s": r.settle_s,
            "align_s": r.align_s,
            "max_segment_s": r.max_segment_s,
            "schedule_id": r.schedule_id,
            "acquisition_id": r.acquisition_id,
            "segment_attempts": r.segment_attempts,
            "segments": r.segments,
            "rows": r.rows,
            "gaps": r.gaps,
            "snapshots": r.snapshots,
            "rows_since_snapshot": r.rows - r.rows_at_snapshot,
            "last_snapshot": r.last_snapshot,
            "last_snapshot_at": r.last_snapshot_at,
            "snapshot_requested": r.snapshot_requested,
            "last_poll_at": r.last_poll_at,
            "last_progress_at": r.last_progress_at,
            "last_note": r.last_note,
            "requested_by": r.requested_by,
            "created_at": r.created_at,
            "updated_at": r.updated_at,
            "stopped_at": r.stopped_at,
            "extends": r.extends,
            "until": r.until,
        }

    def get(self, feed_id: str) -> dict[str, Any]:
        with self.store.tx() as s:
            r = s.get(FeedRow, feed_id)
            if r is None:
                raise FeedError("unknown_feed", f"no feed {feed_id}", 404)
            return self._dict(r)

    def list(self, status: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        with self.store.tx() as s:
            q = select(FeedRow).order_by(FeedRow.created_at.desc()).limit(limit)
            if status:
                q = q.where(FeedRow.status == status)
            return [self._dict(r) for r in s.scalars(q)]

    def _update(self, feed_id: str, **fields: Any) -> dict[str, Any]:
        def op() -> dict[str, Any]:
            with self.store.tx() as s:
                r = s.get(FeedRow, feed_id)
                if r is None:
                    raise FeedError("unknown_feed", f"no feed {feed_id}", 404)
                for k, v in fields.items():
                    setattr(r, k, v)
                r.updated_at = self.clock()
                s.flush()
                return self._dict(r)

        return dict(self.store.retry(op))

    def segments(self, feed_id: str, limit: int = 1000) -> list[dict[str, Any]]:
        with self.store.tx() as s:
            rows = s.scalars(
                select(FeedSegmentRow)
                .where(FeedSegmentRow.feed_id == feed_id)
                .order_by(FeedSegmentRow.seq.desc())
                .limit(limit)
            ).all()
            return [
                {
                    "seq": r.seq,
                    "acquisition_id": r.acquisition_id,
                    "start": r.start,
                    "end": r.end,
                    "status": r.status,
                    "rows": r.rows,
                    "invalid": r.invalid,
                    "gaps": r.gaps,
                    "raw_hash": r.raw_hash,
                    "recorded_at": r.recorded_at,
                }
                for r in reversed(rows)
            ]

    def gaps(self, feed_id: str, limit: int = 200) -> list[dict[str, Any]]:
        with self.store.tx() as s:
            rows = s.scalars(
                select(FeedGapRow)
                .where(FeedGapRow.feed_id == feed_id)
                .order_by(FeedGapRow.start.desc())
                .limit(limit)
            ).all()
            return [
                {
                    "segment_seq": r.segment_seq,
                    "start": r.start,
                    "end": r.end,
                    "kind": r.kind,
                    "reason": r.reason,
                    "recorded_at": r.recorded_at,
                }
                for r in reversed(rows)
            ]

    def gap_summary(self, feed_id: str) -> dict[str, dict[str, int]]:
        with self.store.tx() as s:
            rows = s.execute(
                select(FeedGapRow.kind, func.count(), func.sum(FeedGapRow.end - FeedGapRow.start))
                .where(FeedGapRow.feed_id == feed_id)
                .group_by(FeedGapRow.kind)
            ).all()
            return {k: {"count": int(n), "seconds": int(sec or 0)} for k, n, sec in rows}

    def snapshots(self, feed_id: str, limit: int = 50) -> list[dict[str, Any]]:
        with self.store.tx() as s:
            rows = s.scalars(
                select(FeedSnapshotRow)
                .where(FeedSnapshotRow.feed_id == feed_id)
                .order_by(FeedSnapshotRow.seq.desc())
                .limit(limit)
            ).all()
            return [self._snap(r) for r in rows]

    @staticmethod
    def _snap(r: FeedSnapshotRow) -> dict[str, Any]:
        return {
            "seq": r.seq,
            "dataset_id": r.dataset_id,
            "version": r.version,
            "rows": r.rows,
            "start": r.start,
            "end": r.end,
            "segments": r.segments,
            "gaps": r.gaps,
            "quality_state": r.quality_state,
            "assessment_id": r.assessment_id,
            "raw_hash": r.raw_hash,
            "parent": r.parent,
            "requested_by": r.requested_by,
            "created_at": r.created_at,
        }

    def detail(self, feed_id: str) -> dict[str, Any]:
        feed = self.get(feed_id)
        acq = None
        if feed["acquisition_id"]:
            a = self.store.acquisition(feed["acquisition_id"])
            if a is not None:
                acq = {
                    k: a[k]
                    for k in (
                        "acquisition_id", "status", "start", "end", "chunks_done",
                        "chunks_total", "rows", "error",
                    )
                }
        base = None
        if feed["extends"]:
            did, ver = str(feed["extends"]).split("@", 1)
            try:
                m = self.datasets.get(did, ver).manifest
                base = {"dataset": feed["extends"], "rows": m["rows"], "start": m["start"],
                        "end": m["end"], "accepted": m["accepted"]}
            except DatasetError as exc:
                base = {"dataset": feed["extends"], "error": str(exc)}
        return {
            **feed,
            "base": base,
            "in_flight": acq,
            "next_range": self.next_range(feed, self.clock()),
            "segment_log": self.segments(feed_id, limit=50),
            "gap_log": self.gaps(feed_id, limit=100),
            "gap_summary": self.gap_summary(feed_id),
            "snapshot_log": self.snapshots(feed_id),
            "places_orders": False,
        }

    # -------------------------------------------------------------- create
    def _provider(self, provider_id: str, *, live: bool = True) -> Provider:
        try:
            p = self.acquisitions.provider(provider_id)
        except AcquisitionError as exc:
            raise FeedError(exc.code, str(exc), exc.status_code) from exc
        if live and not p.followable:
            raise FeedError(
                "provider_not_followable",
                f"{provider_id} cannot be followed: only providers that publish closed "
                "bars or complete files on a fixed boundary can feed live data",
            )
        return p

    def _base(
        self, extends: str, provider_id: str, symbol: str, tf: str, mapping: Any
    ) -> dict[str, Any]:
        """The dataset version an extension feed continues, checked against the feed."""
        did, sep, ver = extends.partition("@")
        if not sep or not did or not ver:
            raise FeedError("invalid_request", "extends must be dataset_id@version")
        try:
            m = self.datasets.get(did, ver).manifest
        except DatasetError as exc:
            raise FeedError("unknown_dataset", str(exc), 404) from exc
        prov = self.store.provenance(did, ver)
        meta = dict(m.get("meta") or {})
        base_provider = prov["provider_id"] if prov else m.get("source")
        problems = []
        if base_provider != provider_id:
            problems.append(f"the base came from {base_provider}, not {provider_id}")
        if m.get("instrument") != symbol:
            problems.append(f"the base is {m.get('instrument')}, not {symbol}")
        if m.get("timeframe") != tf:
            problems.append(f"the base is {m.get('timeframe')}, not {tf}")
        side = meta.get("price_side")
        if side != mapping.price_side:
            problems.append(
                f"the base price side is {side or 'not recorded'}, the feed's is "
                f"{mapping.price_side}"
            )
        psym = meta.get("provider_symbol")
        if psym is not None and psym != mapping.symbol:
            problems.append(f"the base provider symbol is {psym}, not {mapping.symbol}")
        if m.get("series") != "historical":
            problems.append("only historical market datasets can be extended")
        if not m.get("rows"):
            problems.append("the base has no rows")
        if problems:
            raise FeedError("extension_mismatch", "; ".join(problems), 409)
        if not m.get("accepted"):
            raise FeedError(
                "base_rejected", f"{extends} was rejected by its quality gate", 409
            )
        return {"dataset_id": did, "version": ver, "rows": int(m["rows"]),
                "start": int(m["start"]), "end": int(m["end"])}

    def create(
        self,
        *,
        provider_id: str,
        instrument: str,
        timeframe: str,
        backfill_days: float = 1.0,
        poll_s: float = 900.0,
        snapshot_every_s: float = 86_400.0,
        requested_by: str = "api",
        extends: str | None = None,
        until: int | None = None,
    ) -> tuple[dict[str, Any], bool]:
        p = self._provider(provider_id, live=until is None)
        ok, why = p.configured()
        if not ok:
            raise FeedError("provider_not_configured", why, 409)
        try:
            inst = instruments.get(instrument)
            mapping = instruments.provider_symbol(inst.symbol, provider_id)
        except instruments.InstrumentError as exc:
            raise FeedError("unsupported_instrument", str(exc)) from exc
        tf = timeframe.upper()
        if tf not in mapping.timeframes or tf not in p.timeframes:
            raise FeedError(
                "unsupported_timeframe",
                f"{provider_id} serves {inst.symbol} at {list(mapping.timeframes)}, not {tf}",
            )
        if not MIN_POLL_S <= poll_s <= MAX_POLL_S:
            raise FeedError("invalid_request", f"poll_s must be {MIN_POLL_S:g}-{MAX_POLL_S:g}")
        if not MIN_SNAPSHOT_EVERY_S <= snapshot_every_s <= MAX_SNAPSHOT_EVERY_S:
            raise FeedError(
                "invalid_request",
                f"snapshot_every_s must be {MIN_SNAPSHOT_EVERY_S:g}-{MAX_SNAPSHOT_EVERY_S:g}",
            )
        if not 0 <= backfill_days <= MAX_BACKFILL_DAYS:
            raise FeedError("invalid_request", f"backfill_days must be 0-{MAX_BACKFILL_DAYS}")
        tf_s = timeframe_seconds(tf)
        align = max(tf_s, p.feed_align_s or tf_s)
        if align % tf_s:
            raise FeedError("unsupported_timeframe", f"{tf} does not divide {align}s")
        segment_days = MAX_SEGMENT_DAYS if until is None else MAX_HISTORY_SEGMENT_DAYS
        max_segment = _floor(min(p.max_days, segment_days) * 86_400, align)
        now = self.clock()
        safe_end = _floor(int(now) - p.feed_settle_s, align)
        base_rows = 0
        if extends:
            base = self._base(extends, provider_id, inst.symbol, tf, mapping)
            # Exactly the bar after the base's last one; no boundary rounding.
            start = base["end"] + tf_s
            base_rows = base["rows"]
        else:
            start = _floor(safe_end - int(backfill_days * 86_400), align)
        horizon = safe_end
        if until is not None:
            until = int(until)
            if until % tf_s:
                raise FeedError("invalid_request", f"until must be a multiple of {tf_s}s ({tf})")
            if until > safe_end:
                raise FeedError(
                    "invalid_request",
                    f"until must be at or before {safe_end}: {provider_id} data is final only "
                    f"{p.feed_settle_s}s after its {align}s boundary",
                )
            if until <= start:
                raise FeedError("invalid_request", f"until must be after the feed start {start}")
            horizon = until
            try:
                p.chunks(mapping, tf, start, min(until, start + max_segment), RequestOptions())
            except ProviderError as exc:
                raise FeedError(
                    "provider_not_followable",
                    f"{provider_id} cannot fetch a range without request options: {exc}",
                ) from exc
        new_rows = max(0, (horizon - start) // tf_s)
        if base_rows + new_rows > self.acquisitions.limits.max_bars:
            raise FeedError(
                "range_too_large",
                f"{base_rows} base rows and up to {new_rows} new rows exceed the limit of "
                f"{self.acquisitions.limits.max_bars} bars",
            )
        with self.store.tx() as s:
            same = [
                r
                for r in s.scalars(
                    select(FeedRow).where(
                        FeedRow.provider_id == provider_id,
                        FeedRow.instrument == inst.symbol,
                        FeedRow.timeframe == tf,
                        FeedRow.extends.is_(None) if extends is None
                        else FeedRow.extends == extends,
                        FeedRow.until.is_(None) if until is None else FeedRow.until == until,
                    )
                )
            ]
            for r in same:
                # The same request again returns the feed doing (or that did) that work.
                if r.status != "stopped" or (r.until is not None and r.cursor >= r.until):
                    return self._dict(r), False
            open_feeds = s.scalar(
                select(func.count()).select_from(FeedRow).where(FeedRow.status != "stopped")
            )
            if int(open_feeds or 0) >= self.limits.max_feeds:
                raise FeedError(
                    "too_many_feeds",
                    f"{self.limits.max_feeds} feeds are active or paused; stop one first",
                    429,
                )
            row = FeedRow(
                id="qf_" + new_id()[:24],
                provider_id=provider_id,
                instrument=inst.symbol,
                provider_symbol=mapping.symbol,
                timeframe=tf,
                status="active",
                start=start,
                cursor=start,
                poll_s=float(poll_s),
                snapshot_every_s=float(snapshot_every_s),
                settle_s=int(p.feed_settle_s),
                align_s=align,
                max_segment_s=max_segment,
                segment_attempts=0,
                segments=0,
                rows=0,
                gaps=0,
                snapshots=0,
                rows_at_snapshot=0,
                snapshot_requested=False,
                last_note="created",
                requested_by=requested_by[:80],
                created_at=now,
                updated_at=now,
                extends=extends,
                until=until,
            )
            s.add(row)
            s.flush()
            return self._dict(row), True

    def attach_schedule(self, feed_id: str, schedule_id: str) -> dict[str, Any]:
        return self._update(feed_id, schedule_id=schedule_id)

    # ------------------------------------------------------------- control
    def pause(self, feed_id: str) -> dict[str, Any]:
        feed = self.get(feed_id)
        if feed["status"] != "active":
            raise FeedError("not_pausable", f"feed is {feed['status']}", 409)
        return self._update(feed_id, status="paused", last_note="paused")

    def resume(self, feed_id: str) -> dict[str, Any]:
        feed = self.get(feed_id)
        if feed["status"] != "paused":
            raise FeedError("not_resumable", f"feed is {feed['status']}", 409)
        return self._update(feed_id, status="active", last_note="resumed")

    def stop(self, feed_id: str) -> dict[str, Any]:
        feed = self.get(feed_id)
        if feed["status"] == "stopped":
            raise FeedError("not_stoppable", "feed is already stopped", 409)
        aid = feed["acquisition_id"]
        if aid:
            acq = self.store.acquisition(aid)
            if acq is not None and acq["status"] in ACTIVE:
                # The fetched chunks stay in the raw store and the ledger.
                self.acquisitions.cancel(aid)
        return self._update(
            feed_id,
            status="stopped",
            stopped_at=self.clock(),
            acquisition_id=None,
            last_note="stopped" + (f"; segment {aid} was cancelled" if aid else ""),
        )

    def request_snapshot(self, feed_id: str) -> dict[str, Any]:
        feed = self.get(feed_id)
        if feed["rows"] == 0:
            raise FeedError("feed_empty", "the feed has recorded no rows yet", 409)
        if feed["last_snapshot"] and feed["rows_since_snapshot"] == 0:
            raise FeedError(
                "nothing_new", f"no rows since snapshot {feed['last_snapshot']}", 409
            )
        return self._update(feed_id, snapshot_requested=True)

    # -------------------------------------------------------------- follow
    def next_range(self, feed: dict[str, Any], now: float) -> list[int] | None:
        align = int(feed["align_s"])
        safe_end = _floor(int(now) - int(feed["settle_s"]), align)
        cursor = int(feed["cursor"])
        if feed["status"] != "active":
            return None
        if feed.get("until") is not None:
            # A bounded feed: ``until`` was settled history when the feed was created.
            until = int(feed["until"])
            if cursor >= until:
                return None
            return [cursor, min(until, cursor + int(feed["max_segment_s"]))]
        if safe_end - cursor < align:
            return None
        return [cursor, min(safe_end, cursor + int(feed["max_segment_s"]))]

    def _claim(self, feed_id: str, owner: str) -> bool:
        def op() -> bool:
            with self.store.tx() as s:
                r = s.get(FeedRow, feed_id)
                if r is None:
                    raise FeedError("unknown_feed", f"no feed {feed_id}", 404)
                now = self.clock()
                if r.lease_owner not in (None, owner) and (r.lease_until or 0) > now:
                    return False
                r.lease_owner = owner[:80]
                r.lease_until = now + LEASE_S
                s.flush()
                return True

        try:
            return bool(self.store.retry(op, attempts=2))
        except StaleDataError:
            return False

    def _release(self, feed_id: str, owner: str, note: str) -> dict[str, Any]:
        def op() -> dict[str, Any]:
            with self.store.tx() as s:
                r = s.get(FeedRow, feed_id)
                assert r is not None
                if r.lease_owner == owner:
                    r.lease_owner = None
                    r.lease_until = None
                r.last_poll_at = self.clock()
                r.last_note = note[:500]
                r.updated_at = self.clock()
                s.flush()
                return self._dict(r)

        return dict(self.store.retry(op))

    def follow(self, feed_id: str, owner: str, budget_s: float = 40.0) -> dict[str, Any]:
        """One bounded poll. ``done`` is False when the caller should call again soon."""
        feed = self.get(feed_id)
        if feed["status"] != "active" and not feed["snapshot_requested"]:
            return {"done": True, "actions": [f"feed_{feed['status']}"], "feed": feed}
        if not self._claim(feed_id, owner):
            return {"done": True, "actions": ["busy"], "feed": feed}
        deadline = self.clock() + budget_s
        actions: list[str] = []
        # An exception leaves the lease in place until it expires, so a poll that
        # crashed is not retried by another at once; its acquisition ledger is intact.
        while True:
            feed = self.get(feed_id)
            if feed["status"] != "active":
                break
            if feed["acquisition_id"]:
                outcome = self._advance(feed, deadline)
                if outcome == "pending":
                    return {"done": False, "actions": actions, "feed": self.get(feed_id)}
                actions.append(outcome)
                if outcome != "recorded":
                    break
                continue
            rng = self.next_range(feed, self.clock())
            if rng is None:
                actions.append("up_to_date")
                break
            if actions and self.clock() >= deadline:
                return {"done": False, "actions": actions, "feed": self.get(feed_id)}
            if not self._start(feed, rng):
                actions.append("deferred")
                break
        feed = self.get(feed_id)
        if self._snapshot_due(feed, "up_to_date" in actions):
            snap = self.snapshot(feed_id, requested_by=f"feed:{feed_id}")
            actions.append("snapshot" if snap.get("created") else "snapshot_unchanged")
            feed = self.get(feed_id)
        if (
            feed["until"] is not None
            and feed["status"] == "active"
            and not feed["acquisition_id"]
            and int(feed["cursor"]) >= int(feed["until"])
        ):
            self._update(feed_id, status="stopped", stopped_at=self.clock())
            actions.append("reached_until" if feed["rows"] else "reached_until_without_rows")
        note = ", ".join(actions) or "nothing to do"
        return {"done": True, "actions": actions, "feed": self._release(feed_id, owner, note)}

    def _start(self, feed: dict[str, Any], rng: list[int]) -> bool:
        try:
            acq, _ = self.acquisitions.create(
                provider_id=feed["provider_id"],
                instrument=feed["instrument"],
                timeframe=feed["timeframe"],
                start=rng[0],
                end=rng[1],
                requested_by=f"feed:{feed['feed_id']}",
            )
        except AcquisitionError as exc:
            if exc.code == "too_many_acquisitions":
                self._update(feed["feed_id"], last_note=f"deferred: {exc}")
                return False
            raise FeedError(exc.code, str(exc), exc.status_code) from exc
        self._update(feed["feed_id"], acquisition_id=acq["acquisition_id"], segment_attempts=0)
        return True

    def _advance(self, feed: dict[str, Any], deadline: float) -> str:
        aid = str(feed["acquisition_id"])
        acq = self.acquisitions.get(aid)
        own = acq["requested_by"] == f"feed:{feed['feed_id']}"
        if acq["status"] in ACTIVE:
            if not own:
                # Another caller is fetching this exact range; take it when it ends.
                return "waiting"
            # A step always fetches at least one chunk, so a spent budget still progresses.
            out = self.acquisitions.step(
                aid, max(0.0, deadline - self.clock()), register=False
            )
            if not out["done"]:
                return "pending"
            acq = self.acquisitions.get(aid)
        if acq["status"] in ("completed", "no_data"):
            self._record(feed, acq, final=True)
            return "recorded"
        attempts = int(feed["segment_attempts"]) + 1
        if attempts < MAX_SEGMENT_ATTEMPTS:
            note = f"segment {aid} ended {acq['status']}; retry {attempts} on the next poll"
            try:
                self.acquisitions.resume(aid)
            except AcquisitionError as exc:
                note += f" (resume refused: {exc})"
                attempts -= 1  # not an attempt: nothing was fetched
            self._update(feed["feed_id"], segment_attempts=attempts, last_note=note[:500])
            return "retry_later"
        self._record(feed, acq, final=False)
        return "recorded"

    def _record(self, feed: dict[str, Any], acq: dict[str, Any], *, final: bool) -> None:
        aid = acq["acquisition_id"]
        chunks = self.store.chunks(aid)
        tf_s = timeframe_seconds(feed["timeframe"])
        done = [c for c in chunks if c["status"] == "done"]
        t = np.array([], dtype=np.int64)
        invalid = 0
        if done:
            parsed, _ = self.acquisitions.segment(aid)
            t = np.asarray(parsed.t, dtype=np.int64)
            invalid = parsed.invalid
        gaps: list[tuple[int, int, str, str]] = []
        for c in chunks:
            if c["status"] == "done":
                first = c["start"] + (-c["start"]) % tf_s
                slots = np.arange(first, c["end"], tf_s, dtype=np.int64)
                missing = slots[~np.isin(slots, t)]
                gaps += [(a, b, "missing_bars", "no bar from the provider") for a, b in
                         _runs(missing, tf_s)]
            else:
                kind = {"no_data": "no_data", "invalid": "invalid_file"}.get(
                    c["status"], "unfetched"
                )
                reason = (c["reason"] or c["status"])[:300]
                if kind == "unfetched":
                    reason = f"{c['status']} after {feed['segment_attempts'] + 1} polls: {reason}"
                gaps.append((c["start"], c["end"], kind, reason))
        gaps = merge_gaps(gaps)
        if len(gaps) > MAX_GAPS_PER_SEGMENT:
            rest = gaps[MAX_GAPS_PER_SEGMENT - 1 :]
            gaps = gaps[: MAX_GAPS_PER_SEGMENT - 1] + [
                (rest[0][0], rest[-1][1], "missing_bars",
                 f"{len(rest)} more gaps in this range; see the acquisition ledger {aid}")
            ]
        now = self.clock()
        status = acq["status"] if final else "incomplete"
        raw_hash = (acq.get("report") or {}).get("raw_data_hash")

        def op() -> None:
            with self.store.tx() as s:
                r = s.get(FeedRow, feed["feed_id"])
                assert r is not None
                if r.acquisition_id != aid:
                    return  # recorded by an earlier poll, or the feed was stopped
                seq = r.segments
                s.add(
                    FeedSegmentRow(
                        id=new_id(),
                        feed_id=r.id,
                        seq=seq,
                        acquisition_id=aid,
                        start=acq["start"],
                        end=acq["end"],
                        status=status,
                        rows=len(t),
                        invalid=invalid,
                        gaps=len(gaps),
                        raw_hash=raw_hash,
                        recorded_at=now,
                    )
                )
                for a, b, kind, reason in gaps:
                    s.add(
                        FeedGapRow(
                            id=new_id(),
                            feed_id=r.id,
                            segment_seq=seq,
                            start=a,
                            end=b,
                            kind=kind,
                            reason=reason,
                            recorded_at=now,
                        )
                    )
                r.cursor = acq["end"]
                r.acquisition_id = None
                r.segment_attempts = 0
                r.segments = seq + 1
                r.rows += len(t)
                r.gaps += len(gaps)
                r.last_progress_at = now
                r.updated_at = now
                s.flush()

        try:
            self.store.retry(op)
        except IntegrityError:
            pass  # the (feed, seq) segment already exists: another poll recorded it

    # ------------------------------------------------------------ snapshot
    def _snapshot_due(self, feed: dict[str, Any], caught_up: bool) -> bool:
        if feed["rows_since_snapshot"] <= 0:
            return False
        if feed["snapshot_requested"]:
            return True
        if feed["status"] != "active" or feed["acquisition_id"]:
            return False
        if feed["until"] is not None:
            # A bounded feed takes one snapshot, at its bound, unless asked earlier.
            return int(feed["cursor"]) >= int(feed["until"])
        if feed["last_snapshot_at"] is None:
            return caught_up  # the first snapshot as soon as the backfill is recorded
        return self.clock() - feed["last_snapshot_at"] >= feed["snapshot_every_s"]

    def snapshot(self, feed_id: str, requested_by: str) -> dict[str, Any]:
        """Register the rows up to the cursor as a dataset version extending the last one.

        The first snapshot of an extension feed extends its base instead. Every
        snapshot must begin with the version it extends, row for row.
        """
        feed = self.get(feed_id)
        segs = self.segments(feed_id, limit=1_000_000)
        prev = (self.snapshots(feed_id, limit=1) or [None])[0]
        first_new = prev["segments"] if prev else 0
        new = [g for g in segs if g["seq"] >= first_new]
        if feed["rows"] == 0 or (prev is not None and not any(g["rows"] for g in new)):
            self._update(feed_id, snapshot_requested=False)
            return {"created": False, "snapshot": prev}
        cols: dict[str, list[np.ndarray]] = {
            k: [] for k in ("t", "open", "high", "low", "close", "volume", "spread", "buy_volume")
        }
        has_spread = has_buy = False
        parent = None
        base: Bars | None = None
        if prev is not None:
            parent = f"{prev['dataset_id']}@{prev['version']}"
        elif feed["extends"]:
            parent = str(feed["extends"])
        if parent is not None:
            pid, _, pver = parent.partition("@")
            base = self.datasets.load(pid, pver, allow_rejected=True)
            for k in ("t", "open", "high", "low", "close", "volume"):
                cols[k].append(getattr(base, k))
            has_spread = base.spread is not None
            has_buy = base.buy_volume is not None
            cols["spread"].append(
                base.spread if base.spread is not None else np.full(len(base), np.nan)
            )
            cols["buy_volume"].append(
                base.buy_volume if base.buy_volume is not None else np.full(len(base), np.nan)
            )
        for g in new:
            if not g["rows"]:
                continue
            part, _ = self.acquisitions.segment(g["acquisition_id"])
            for k in ("t", "open", "high", "low", "close", "volume"):
                cols[k].append(np.asarray(getattr(part, k)))
            if part.spread is not None:
                has_spread = True
                cols["spread"].append(np.asarray(part.spread, dtype=np.float64))
            else:
                cols["spread"].append(np.full(len(part.t), np.nan))
            if part.buy_volume is not None:
                has_buy = True
                cols["buy_volume"].append(np.asarray(part.buy_volume, dtype=np.float64))
            else:
                cols["buy_volume"].append(np.full(len(part.t), np.nan))
        arr = {k: (np.concatenate(v) if v else np.array([])) for k, v in cols.items()}
        order = np.argsort(arr["t"], kind="stable")
        arr = {k: v[order] for k, v in arr.items()}
        if base is not None:
            n0 = len(base)
            prefix_ok = len(arr["t"]) >= n0 and all(
                np.array_equal(arr[k][:n0], getattr(base, k), equal_nan=k != "t")
                for k in ("t", "open", "high", "low", "close", "volume")
            )
            if not prefix_ok:
                raise FeedError(
                    "snapshot_prefix_broken",
                    f"the new rows would change the first {n0} rows of {parent}; "
                    "a snapshot must extend the version before it exactly",
                    409,
                )
        # Segments do not overlap; a repeated timestamp is reported, not merged.
        repeated = int((np.diff(arr["t"]) == 0).sum()) if len(arr["t"]) > 1 else 0
        inst = instruments.get(feed["instrument"])
        mapping = instruments.provider_symbol(feed["instrument"], feed["provider_id"])
        end = int(new[-1]["end"]) if new else int(feed["cursor"])
        manifest = {
            "feed_id": feed_id,
            "provider_id": feed["provider_id"],
            "provider_symbol": feed["provider_symbol"],
            "timeframe": feed["timeframe"],
            "range": [feed["start"], end],
            "parent": parent,
            "extends": feed["extends"],
            "until": feed["until"],
            "segments": [
                [g["seq"], g["acquisition_id"], g["start"], g["end"], g["status"], g["raw_hash"]]
                for g in new
            ],
            "parser_version": PARSER_VERSION,
            "normalization_version": NORMALIZATION_VERSION,
        }
        raw_hash = digest(manifest)
        folder = self.acquisitions.root / "raw" / feed["provider_id"] / "feeds"
        path = folder / f"{raw_hash[:24]}.json"
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(manifest, indent=1))
        bars = Bars(
            instrument=inst.symbol,
            timeframe=feed["timeframe"],
            t=arr["t"],
            open=arr["open"],
            high=arr["high"],
            low=arr["low"],
            close=arr["close"],
            volume=arr["volume"],
            spread=arr["spread"] if has_spread else None,
            buy_volume=arr["buy_volume"] if has_buy else None,
            source=feed["provider_id"],
            series="historical",
            meta={
                "feed_id": feed_id,
                "provider_symbol": feed["provider_symbol"],
                "price_side": mapping.price_side,
                "feed_manifest_hash": raw_hash,
                "normalization_version": NORMALIZATION_VERSION,
                "repeated_timestamps": repeated,
                **({"extends": feed["extends"]} if feed["extends"] else {}),
            },
        )
        chunk_gaps = self._chunk_gap_count(feed_id)
        summary = self.store.provider_summary(feed["provider_id"])
        assessment = quality.assess(
            bars,
            instrument=inst,
            mapping=mapping,
            requested=(min(int(feed["start"]), int(bars.t[0])), end),
            acquisition={
                "failed_chunks": chunk_gaps,
                "invalid_records": sum(g["invalid"] for g in segs),
            },
            provider_live_tested=summary["live_tested"] or self.acquisitions.live,
        ).to_dict()
        if feed["extends"]:
            # A new version in the base's own lineage.
            dataset_id = str(feed["extends"]).partition("@")[0]
        else:
            dataset_id = (
                f"feed_{feed['provider_id']}_{inst.symbol.lower()}_{feed['timeframe'].lower()}"
                f"_{feed_id[3:11]}"
            )
        seq = int(prev["seq"]) + 1 if prev else 0
        info = self.datasets.save(
            dataset_id,
            bars,
            parent=parent,
            transform=(
                f"quant feed {feed_id} snapshot {seq} "
                f"(segments {first_new}-{segs[-1]['seq']})"
            ),
            notes=f"feed manifest {raw_hash}",
        )
        if prev is not None and info.version == prev["version"]:
            self._update(feed_id, snapshot_requested=False)
            return {"created": False, "snapshot": prev}
        self.store.add_provenance(
            {
                "dataset_id": dataset_id,
                "version": info.version,
                "instrument": inst.symbol,
                "timeframe": feed["timeframe"],
                "provider_id": feed["provider_id"],
                "source_id": f"{feed['provider_id']}:{feed['provider_symbol']}",
                "acquisition_id": None,
                "parameters": {
                    "feed_id": feed_id,
                    "start": feed["start"],
                    "end": end,
                    "segments": [first_new, segs[-1]["seq"]],
                    "acquisitions": [g["acquisition_id"] for g in new],
                    "gaps": feed["gaps"],
                    "repeated_timestamps": repeated,
                    "extends": feed["extends"],
                    "until": feed["until"],
                },
                "normalization_version": NORMALIZATION_VERSION,
                "validation_version": quality.VALIDATION_VERSION,
                "raw_hash": raw_hash,
                "normalized_hash": bars.content_hash(),
                "code_version": code_version(),
                "instrument_metadata_version": instruments.metadata_version(),
                "parent": parent,
                "relation": "extends" if parent else None,
            }
        )
        assessment_id = self.store.add_assessment(dataset_id, info.version, assessment)
        now = self.clock()
        row = FeedSnapshotRow(
            id=f"{dataset_id}@{info.version}",
            feed_id=feed_id,
            seq=seq,
            dataset_id=dataset_id,
            version=info.version,
            rows=len(bars),
            start=int(bars.t[0]),
            end=end,
            segments=int(segs[-1]["seq"]) + 1,
            gaps=int(feed["gaps"]),
            quality_state=assessment["state"],
            assessment_id=assessment_id,
            raw_hash=raw_hash,
            parent=parent,
            requested_by=requested_by[:80],
            created_at=now,
        )
        snap = self._snap(row)
        try:
            with self.store.tx() as s:
                s.add(row)
        except IntegrityError:
            # Another feed registered this exact version already; point at it.
            with self.store.tx() as s:
                other = s.get(FeedSnapshotRow, row.id)
                snap = self._snap(other) if other is not None else snap
        self._update(
            feed_id,
            snapshots=feed["snapshots"] + 1,
            last_snapshot=row.id,
            last_snapshot_at=now,
            rows_at_snapshot=feed["rows"],
            snapshot_requested=False,
        )
        return {"created": True, "snapshot": snap}

    def _chunk_gap_count(self, feed_id: str) -> int:
        with self.store.tx() as s:
            return int(
                s.scalar(
                    select(func.count())
                    .select_from(FeedGapRow)
                    .where(
                        FeedGapRow.feed_id == feed_id,
                        FeedGapRow.kind.in_(("invalid_file", "unfetched")),
                    )
                )
                or 0
            )
