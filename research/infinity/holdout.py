"""Immutable holdout protocol for Infinity findings.

A holdout is the tail of one dataset version, from ``holdout_start`` (a bar
open time) to its end, that no Infinity search has read. The protocol keeps
it that way and makes every use of it visible:

* **registration** binds dataset id, version and content hash, the start
  time and a configuration budget. It is refused when any Infinity record on
  that instrument and timeframe already has ``data_end`` at or after the
  start: those rows were read, so they are not untouched;
* **evaluation** happens only through :meth:`HoldoutRegistry.evaluate`. Each
  call is recorded (``holdout_access``) with the query hash, result and
  result hash. The bars passed in must match the registered content hash;
* **repeated queries** with the same configuration return the stored
  result and are recorded as repeats; they never re-read the holdout;
* **budget**: at most ``budget`` distinct configurations, also counted in
  the AMQI X holdout register (``touch_holdout``). Over budget is refused;
* **contamination**: a later Infinity record that reads into the holdout,
  or a configuration *derived from* a finding that already saw the holdout
  with a different configuration (tuning after looking), invalidates it.
  An ``holdout_invalidation`` record is written and every later use is
  refused. The holdout is never silently reused.
* **retirement** (M20): a person may retire an active holdout, with a
  reason, once a newer holdout has taken its place (for example a forward
  holdout on bars that did not exist when it was registered). It is written
  as a ``holdout_invalidation`` with ``retired: true``; the holdout is then
  ``retired``, is never evaluated again, and its rows may be read as research
  data. Earlier accesses and their results stay as recorded. Nothing retires
  a holdout automatically.

Records are append-only and hash-verified; nothing is updated in place.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

import numpy as np

from research.amqi_x.knowledge import KnowledgeStore, digest
from research.discovery.bars import Bars

CODE_VERSION = "infinity-holdout-1"
SOURCE = "infinity.holdout"
DEFAULT_BUDGET = 5
MIN_HOLDOUT_ROWS = 200
MIN_RESEARCH_ROWS = 500


class HoldoutError(ValueError):
    def __init__(self, message: str, code: str = "holdout_refused") -> None:
        super().__init__(message)
        self.code = code


def _records(store: KnowledgeStore, **filters: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    offset = 0
    while True:
        page = store.records(limit=500, offset=offset, **filters)
        out.extend(page)
        if len(page) < 500:
            return out
        offset += 500


class HoldoutRegistry:
    def __init__(self, store: KnowledgeStore) -> None:
        self.store = store

    # ------------------------------------------------------------ helpers
    def _readers(
        self, instrument: str, timeframe: str, start: int, since: float = 0.0
    ) -> list[dict[str, Any]]:
        """Infinity records that read bars at or after ``start``."""
        found = []
        for r in _records(self.store, instrument=instrument):
            if not r["source"].startswith("infinity.") or r["source"] == SOURCE:
                continue
            if r["timeframe"] != timeframe.upper() or r["created_at"] < since:
                continue
            if r["kind"] in ("holdout_registration", "holdout_access", "holdout_invalidation"):
                continue
            if r["data_end"] >= start:
                found.append(r)
        return found

    def _base(self, reg: dict[str, Any]) -> dict[str, Any]:
        return {
            "source": SOURCE,
            "dataset": reg["dataset"],
            "instrument": reg["instrument"],
            "timeframe": reg["timeframe"],
            "series": reg["series"],
            "data_end": reg["data_end"],
            "code_version": CODE_VERSION,
        }

    # ------------------------------------------------------- registration
    def register(
        self,
        *,
        dataset_id: str,
        version: str,
        bars: Bars,
        holdout_start: int,
        budget: int = DEFAULT_BUDGET,
        purpose: str = "",
        actor: str = "system",
    ) -> dict[str, Any]:
        if not 1 <= int(budget) <= 25:
            raise HoldoutError("budget must be between 1 and 25 configurations")
        t = bars.t
        n_hold = int((t >= holdout_start).sum())
        n_res = int((t < holdout_start).sum())
        if n_hold < MIN_HOLDOUT_ROWS:
            raise HoldoutError(f"holdout has {n_hold} bars; at least {MIN_HOLDOUT_ROWS} needed")
        if n_res < MIN_RESEARCH_ROWS:
            raise HoldoutError(f"only {n_res} bars before the holdout; {MIN_RESEARCH_ROWS} needed")
        readers = self._readers(bars.instrument, bars.timeframe, int(holdout_start))
        if readers:
            raise HoldoutError(
                f"contaminated: {len(readers)} Infinity record(s) on {bars.instrument} "
                f"{bars.timeframe} already read bars at or after the start "
                f"(e.g. {readers[0]['record_id']})",
                code="holdout_contaminated",
            )
        label = f"{dataset_id}@{version}"
        payload = {
            "epistemic": "observation",
            "dataset_id": dataset_id,
            "version": version,
            "content_hash": bars.content_hash(),
            "holdout_start": int(holdout_start),
            "holdout_rows": n_hold,
            "research_rows": n_res,
            "budget": int(budget),
            "purpose": purpose[:300],
            "registered_by": actor[:120],
            "registered_at": time.time(),
        }
        rec = self.store.add(
            kind="holdout_registration",
            source=SOURCE,
            dataset=label,
            instrument=bars.instrument,
            timeframe=bars.timeframe,
            series=bars.series,
            # The registration itself reads nothing beyond the research region.
            data_end=int(t[t < holdout_start][-1]),
            code_version=CODE_VERSION,
            config={"dataset": label, "start": int(holdout_start)},
            evidence_grade="not_graded",
            confidence={"basis": "registration"},
            limitations=["a holdout stays untouched only if every reader uses this registry"],
            title=f"holdout on {label} from {int(holdout_start)}",
            payload=payload,
        )
        if not rec["created"]:
            raise HoldoutError("this holdout is already registered", code="holdout_exists")
        return self.get(rec["record_id"])

    # ------------------------------------------------------------ reading
    def get(self, holdout_id: str) -> dict[str, Any]:
        reg = self.store.get(holdout_id)
        if reg is None or reg["kind"] != "holdout_registration":
            raise HoldoutError("unknown holdout", code="holdout_not_found")
        children = self.store.lineage(holdout_id)["children"]
        recs = [self.store.get(c["id"]) for c in children]
        accesses = sorted(
            [r for r in recs if r and r["kind"] == "holdout_access"],
            key=lambda r: r["created_at"],
        )
        inval = [r for r in recs if r and r["kind"] == "holdout_invalidation"]
        distinct = sorted(
            {a["payload"]["query_hash"] for a in accesses if a["payload"]["evaluated"]}
        )
        retired = [r for r in inval if r["payload"].get("retired")]
        status = "active"
        if inval:
            # The first end wins: a holdout retired after it was invalidated stays invalidated.
            first = min(inval, key=lambda r: r["created_at"])
            status = "retired" if first["payload"].get("retired") else "invalidated"
        return {
            **reg,
            "status": status,
            "retired_at": retired[0]["created_at"] if retired else None,
            "invalidations": [
                {"record_id": r["record_id"], "reason": r["payload"]["reason"],
                 "retired": bool(r["payload"].get("retired")), "actor": r["payload"]["actor"],
                 "at": r["created_at"]}
                for r in sorted(inval, key=lambda r: r["created_at"])
            ],
            "accesses": [
                {
                    "record_id": a["record_id"],
                    "query_hash": a["payload"]["query_hash"],
                    "outcome": a["payload"]["outcome"],
                    "repeat": a["payload"]["repeat"],
                    "actor": a["payload"]["actor"],
                    "at": a["created_at"],
                }
                for a in accesses
            ],
            "distinct_configurations": len(distinct),
            "budget_left": max(0, reg["payload"]["budget"] - len(distinct)),
        }

    def list(self, *, instrument: str | None = None) -> list[dict[str, Any]]:
        regs = _records(self.store, kind="holdout_registration", instrument=instrument)
        return [self.get(r["record_id"]) for r in regs]

    def active_cut(self, instrument: str, timeframe: str) -> int | None:
        """Earliest start of an active holdout: research must stop before it."""
        starts = [
            h["payload"]["holdout_start"]
            for h in self.list(instrument=instrument)
            if h["timeframe"] == timeframe.upper() and h["status"] == "active"
        ]
        return min(starts) if starts else None

    # ------------------------------------------------------- protection
    def invalidate(self, holdout_id: str, reason: str, actor: str = "system") -> dict[str, Any]:
        reg = self.store.get(holdout_id)
        if reg is None:
            raise HoldoutError("unknown holdout", code="holdout_not_found")
        n = len(self.get(holdout_id)["invalidations"])
        return self.store.add(
            kind="holdout_invalidation",
            config={"holdout": holdout_id, "n": n},
            evidence_grade="not_graded",
            confidence={"basis": "protocol"},
            limitations=["an invalidated holdout cannot be restored; register a new one"],
            title=f"holdout {holdout_id} invalidated",
            payload={"epistemic": "observation", "holdout": holdout_id, "reason": reason[:500],
                     "actor": actor[:120]},
            parents=[(holdout_id, "challenges")],
            **self._base(reg),
        )

    def retire(self, holdout_id: str, reason: str, actor: str) -> dict[str, Any]:
        """End an active holdout on purpose; its rows become research data."""
        reason = reason.strip()
        if len(reason) < 10:
            raise HoldoutError("a retirement needs a reason of at least 10 characters",
                               code="holdout_reason_required")
        h = self.get(holdout_id)
        if h["status"] != "active":
            raise HoldoutError(f"the holdout is {h['status']}, not active",
                               code="holdout_not_active")
        reg = self.store.get(holdout_id)
        assert reg is not None
        self.store.add(
            kind="holdout_invalidation",
            config={"holdout": holdout_id, "n": len(h["invalidations"]), "retired": True},
            evidence_grade="not_graded",
            confidence={"basis": "protocol"},
            limitations=[
                "a retired holdout is never evaluated again; its rows may be read as research "
                "data, so a finding tuned on them needs a newer holdout"
            ],
            title=f"holdout {holdout_id} retired",
            payload={"epistemic": "observation", "holdout": holdout_id, "reason": reason[:500],
                     "actor": actor[:120], "retired": True,
                     "distinct_configurations_used": h["distinct_configurations"],
                     "budget": reg["payload"]["budget"]},
            parents=[(holdout_id, "supersedes")],
            **self._base(reg),
        )
        return self.get(holdout_id)

    def scan(self, holdout_id: str) -> dict[str, Any]:
        """Invalidate the holdout if any reader reached into it after it was
        registered."""
        h = self.get(holdout_id)
        if h["status"] != "active":
            return h
        readers = self._readers(
            h["instrument"], h["timeframe"], h["payload"]["holdout_start"], since=h["created_at"]
        )
        if readers:
            self.invalidate(
                holdout_id,
                f"{len(readers)} record(s) read bars inside the holdout outside the protocol "
                f"(e.g. {readers[0]['record_id']} by {readers[0]['source']})",
            )
        return self.get(holdout_id)

    def _access(
        self,
        reg: dict[str, Any],
        *,
        query_hash: str,
        outcome: str,
        evaluated: bool,
        repeat: bool,
        actor: str,
        parent: str | None,
        config: dict[str, Any],
        result: dict[str, Any] | None,
        seq: int,
    ) -> dict[str, Any]:
        parents = [(reg["record_id"], "tests")]
        if parent and self.store.get(parent) is not None:
            parents.append((parent, "tests"))
        return self.store.add(
            kind="holdout_access",
            config={"holdout": reg["record_id"], "seq": seq},
            evidence_grade="not_graded",
            confidence={"basis": "access log"},
            limitations=["an access record logs a use; it is not evidence by itself"],
            title=f"holdout access {seq} on {reg['record_id']} ({outcome})",
            payload={
                "epistemic": "observation",
                "holdout": reg["record_id"],
                "query_hash": query_hash,
                "configuration": config,
                "outcome": outcome,
                "evaluated": evaluated,
                "repeat": repeat,
                "actor": actor[:120],
                "derived_from": parent,
                "result": result,
                "result_hash": digest(result) if result is not None else None,
            },
            parents=parents,
            **self._base(reg),
        )

    # ------------------------------------------------------- evaluation
    def evaluate(
        self,
        holdout_id: str,
        *,
        config: dict[str, Any],
        bars: Bars,
        fn: Callable[[Bars, int], dict[str, Any]],
        parent: str | None = None,
        actor: str = "system",
    ) -> dict[str, Any]:
        """Run ``fn(bars, start_index)`` once per distinct configuration."""
        h = self.scan(holdout_id)
        reg = self.store.get(holdout_id)
        assert reg is not None
        seq = len(h["accesses"])
        qhash = digest(config)
        common = {"query_hash": qhash, "actor": actor, "parent": parent, "config": config}
        if h["status"] != "active":
            self._access(reg, outcome=f"refused_{h['status']}", evaluated=False, repeat=False,
                         result=None, seq=seq, **common)
            raise HoldoutError(f"the holdout is {h['status']}", code=f"holdout_{h['status']}")
        if bars.content_hash() != reg["payload"]["content_hash"]:
            self._access(reg, outcome="refused_version_mismatch", evaluated=False, repeat=False,
                         result=None, seq=seq, **common)
            raise HoldoutError(
                "bars do not match the registered dataset version", code="holdout_version_mismatch"
            )
        prior = [
            self.store.get(a["record_id"]) for a in h["accesses"] if a["outcome"] == "evaluated"
        ]
        same = [a for a in prior if a and a["payload"]["query_hash"] == qhash]
        if same:
            stored = same[0]["payload"]["result"]
            self._access(reg, outcome="repeat_served_from_record", evaluated=False, repeat=True,
                         result=stored, seq=seq, **common)
            return {"repeated": True, "result": stored, "holdout": holdout_id}
        if parent and any(a and a["payload"].get("derived_from") == parent for a in prior):
            self.invalidate(
                holdout_id,
                f"configuration for {parent} changed after it had already been evaluated on "
                "this holdout (adaptive reuse)",
                actor,
            )
            self._access(reg, outcome="refused_adaptive_reuse", evaluated=False, repeat=False,
                         result=None, seq=seq, **common)
            raise HoldoutError(
                "a finding that already saw this holdout cannot be re-evaluated with a changed "
                "configuration; the holdout is now invalidated",
                code="holdout_invalidated",
            )
        if h["distinct_configurations"] >= reg["payload"]["budget"]:
            self._access(reg, outcome="refused_budget", evaluated=False, repeat=False,
                         result=None, seq=seq, **common)
            raise HoldoutError("holdout configuration budget exhausted", code="holdout_budget")
        start_idx = int(np.searchsorted(bars.t, reg["payload"]["holdout_start"]))
        result = fn(bars, start_idx)
        self.store.touch_holdout(
            f"infinity_holdout:{holdout_id}", reg["payload"]["holdout_start"], qhash,
            f"infinity verification ({actor})",
        )
        self._access(reg, outcome="evaluated", evaluated=True, repeat=False, result=result,
                     seq=seq, **common)
        return {"repeated": False, "result": result, "holdout": holdout_id}

    def evaluate_joint(
        self,
        holdout_id: str,
        partner_id: str,
        *,
        config: dict[str, Any],
        bars: Bars,
        partner_bars: Bars,
        fn: Callable[[Bars, int], dict[str, Any]],
        parent: str | None = None,
        actor: str = "system",
    ) -> dict[str, Any]:
        """A finding that reads two instruments inside their holdouts (a
        cross-asset relation) uses both registrations: each must be active,
        match its bars and have budget left, and each logs the access. The
        query runs once, through ``evaluate`` on the first registration."""
        p = self.scan(partner_id)
        preg = self.store.get(partner_id)
        if preg is None:
            raise HoldoutError("unknown holdout", code="holdout_not_found")
        seq = len(p["accesses"])
        qhash = digest(config)
        common = {"query_hash": qhash, "actor": actor, "parent": parent, "config": config}
        if p["status"] != "active":
            self._access(preg, outcome=f"refused_{p['status']}", evaluated=False, repeat=False,
                         result=None, seq=seq, **common)
            raise HoldoutError(f"the partner holdout is {p['status']}",
                               code=f"holdout_{p['status']}")
        if partner_bars.content_hash() != preg["payload"]["content_hash"]:
            self._access(preg, outcome="refused_version_mismatch", evaluated=False,
                         repeat=False, result=None, seq=seq, **common)
            raise HoldoutError("partner bars do not match the registered dataset version",
                               code="holdout_version_mismatch")
        prior = [self.store.get(a["record_id"]) for a in p["accesses"]
                 if a["outcome"] == "evaluated"]
        seen = any(a and a["payload"]["query_hash"] == qhash for a in prior)
        if not seen and p["distinct_configurations"] >= preg["payload"]["budget"]:
            self._access(preg, outcome="refused_budget", evaluated=False, repeat=False,
                         result=None, seq=seq, **common)
            raise HoldoutError("partner holdout configuration budget exhausted",
                               code="holdout_budget")
        if (not seen and parent
                and any(a and a["payload"].get("derived_from") == parent for a in prior)):
            self.invalidate(partner_id, f"configuration for {parent} changed after it had "
                            "already been evaluated on this holdout (adaptive reuse)", actor)
            self._access(preg, outcome="refused_adaptive_reuse", evaluated=False, repeat=False,
                         result=None, seq=seq, **common)
            raise HoldoutError("adaptive reuse of the partner holdout; it is now invalidated",
                               code="holdout_invalidated")
        out = self.evaluate(holdout_id, config=config, bars=bars, fn=fn, parent=parent,
                            actor=actor)
        if seen or out["repeated"]:
            self._access(preg, outcome="repeat_served_from_record", evaluated=False, repeat=True,
                         result=out["result"], seq=seq, **common)
        else:
            self.store.touch_holdout(
                f"infinity_holdout:{partner_id}", preg["payload"]["holdout_start"], qhash,
                f"infinity verification, partner of {holdout_id} ({actor})",
            )
            self._access(preg, outcome="evaluated", evaluated=True, repeat=False,
                         result=out["result"], seq=seq, **common)
        return {**out, "partner": partner_id}
