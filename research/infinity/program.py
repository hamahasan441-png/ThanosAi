"""THANOS Infinity M25: autonomous research programmes over a live feed.

A programme follows one market-data feed (M19) and runs a fixed protocol in
rounds, one step at a time. A step acts on the feed's newest snapshot.

1. **research.** One discovery cycle (charged to the owner's M13 quota) on
   the snapshot. The statistically interesting results, at most
   ``candidates`` of them in the cycle's own order, are **pre-registered**
   with the round's research end (the snapshot's last bar), before any later
   bar exists. A round with no candidate closes at once.
2. **waiting.** Later snapshots only count the bars after the research end.
   The programme runs no cycle while a round waits, so those bars stay
   unread.
3. **forward holdout.** Once a snapshot holds ``holdout_rows`` bars after the
   research end, the programme registers a holdout on that snapshot from
   the next bar, with a budget of one configuration per candidate. The
   registry refuses it if any Infinity record already read those bars; the
   round then closes as ``holdout_refused`` and says why.
4. **verification.** Every pre-registered candidate goes through its verifier
   (M9, or M22 for a template ``model_test``) against that holdout, on that
   snapshot. The verifier checks row for row that the candidate's own
   version is a prefix of it. The round closes with each verdict as the
   verifier wrote it.
5. **awaiting retirement.** Only a person retires a holdout (M20). The next
   round starts once the round's holdout is no longer active.

A programme never promotes a finding, invents a strategy, registers or
evaluates a Phase 13 package, places an order, retires a holdout, or reads
a holdout outside the registry. It starts no round while another active
holdout exists on its instrument and timeframe.

Records are append-only (``research_program`` and ``program_event``); the
state is folded from them. Each round event is idempotent on (programme,
round, event), so a repeated or concurrent step cannot pre-register a round
twice: the first record wins and later steps read it.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any

from research.amqi_x.knowledge import KnowledgeStore
from research.discovery.bars import Bars, timeframe_seconds
from research.infinity.holdout import MIN_HOLDOUT_ROWS, HoldoutError, HoldoutRegistry

CODE_VERSION = "infinity-program-1"
SOURCE = "infinity.program"
STATES = ("active", "paused", "stopped")
PHASES = ("research", "waiting", "verifying", "awaiting_retirement", "finished")
MAX_CANDIDATES = 5
MAX_HOLDOUT_ROWS = 20_000
MAX_ROUNDS = 50
# Kinds a programme may ask for: cross_asset needs other datasets, which a
# programme bound to one feed does not have.
EXCLUDED_KINDS = ("cross_asset",)
_LIMITATIONS = [
    "a programme verifies only what its own cycles found; a verdict describes those "
    "candidates on this feed's bars, not a law",
    "the next round starts only after a person retires the round's holdout",
]

_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def _lock(program_id: str) -> threading.Lock:
    """One step at a time per programme in this process. Records stay
    consistent across processes because round events are idempotent."""
    with _locks_guard:
        return _locks.setdefault(program_id, threading.Lock())


class ProgramError(ValueError):
    def __init__(self, code: str, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


@dataclass
class ProgramConfig:
    feed_id: str
    kinds: list[str] = field(default_factory=list)
    templates: list[str] = field(default_factory=list)
    max_questions: int = 4
    seed: int = 0
    candidates: int = 3
    holdout_rows: int = 500
    max_rounds: int = 10

    def check(self) -> ProgramConfig:
        if not self.feed_id or len(self.feed_id) > 40:
            raise ProgramError("invalid_program", "feed_id is required (at most 40 characters)")
        bad = [k for k in self.kinds if k in EXCLUDED_KINDS]
        if bad:
            raise ProgramError("invalid_program",
                               f"{bad} need other datasets; a programme follows one feed")
        if len(set(self.kinds)) != len(self.kinds) or len(self.kinds) > 16:
            raise ProgramError("invalid_program", "each kind at most once")
        if not 1 <= self.max_questions <= 12:
            raise ProgramError("invalid_program", "max_questions must be 1..12")
        if not 1 <= self.candidates <= MAX_CANDIDATES:
            raise ProgramError("invalid_program", f"candidates must be 1..{MAX_CANDIDATES}")
        if not MIN_HOLDOUT_ROWS <= self.holdout_rows <= MAX_HOLDOUT_ROWS:
            raise ProgramError("invalid_program",
                               f"holdout_rows must be {MIN_HOLDOUT_ROWS}..{MAX_HOLDOUT_ROWS}")
        if not 1 <= self.max_rounds <= MAX_ROUNDS:
            raise ProgramError("invalid_program", f"max_rounds must be 1..{MAX_ROUNDS}")
        if not 0 <= self.seed <= 2**31 - 1:
            raise ProgramError("invalid_program", "seed must be 0..2^31-1")
        return self

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Hooks:
    """What a programme needs from the runtime, injected so the protocol can
    be tested without a worker.

    - ``feed(feed_id)``: the feed dict (instrument, timeframe, status);
    - ``snapshots(feed_id)``: its snapshots, newest first (``dataset_id``,
      ``version``);
    - ``load(dataset_id, version)``: the stored bars;
    - ``cycle(label, max_questions, seed, kinds, templates)``: one discovery
      cycle; returns the cycle summary (``cycle_id``, ``results``);
    - ``verifier_for(record_id)``: the M9 or M22 verifier of a candidate;
    - ``verify_config(raw)``: a checked ``VerifyConfig``;
    - ``admit(principal, charge_cpu_s)``: raises when the M13 quota refuses;
    - ``charge_cpu_s``: what one cycle is charged.
    """

    feed: Callable[[str], dict[str, Any]]
    snapshots: Callable[[str], list[dict[str, Any]]]
    load: Callable[[str, str], Bars]
    cycle: Callable[..., dict[str, Any]]
    verifier_for: Callable[[str], Any]
    verify_config: Callable[[dict[str, Any] | None], Any]
    admit: Callable[[str, float], None]
    charge_cpu_s: float = 60.0


def _paged(store: KnowledgeStore, **filters: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    offset = 0
    while True:
        page = store.records(limit=500, offset=offset, **filters)
        out.extend(page)
        if len(page) < 500:
            return out
        offset += 500


class Programs:
    def __init__(self, store: KnowledgeStore, clock: Callable[[], float] = time.time) -> None:
        self.store = store
        self.clock = clock

    # --------------------------------------------------------------- create
    def create(self, cfg: ProgramConfig, feed: dict[str, Any], owner: str) -> dict[str, Any]:
        cfg.check()
        now = self.clock()
        rec = self.store.add(
            kind="research_program",
            source=SOURCE,
            dataset=f"feed:{cfg.feed_id}",
            instrument=feed["instrument"],
            timeframe=feed["timeframe"],
            series="market",
            data_end=0,  # the definition reads no bars
            code_version=CODE_VERSION,
            config={"program": cfg.as_dict(), "owner": owner[:200], "at": now},
            evidence_grade="not_graded",
            confidence={"basis": "programme definition"},
            limitations=list(_LIMITATIONS),
            title=f"research programme on feed {cfg.feed_id} "
                  f"({feed['instrument']} {feed['timeframe']})",
            payload={"epistemic": "plan", "config": cfg.as_dict(), "owner": owner[:200],
                     "created_at": now, "provider_id": feed.get("provider_id")},
        )
        return self.get(rec["record_id"])

    # ---------------------------------------------------------------- read
    def definition(self, program_id: str) -> dict[str, Any]:
        rec = self.store.get(program_id)
        if rec is None or rec["kind"] != "research_program":
            raise ProgramError("program_not_found", f"no programme {program_id}", 404)
        return rec

    def events(self, program_id: str) -> list[dict[str, Any]]:
        rows = _paged(self.store, kind="program_event", dataset=f"program:{program_id}")
        rows = [r for r in rows if r["dataset"] == f"program:{program_id}"]
        return sorted(rows, key=lambda r: (r["created_at"], r["payload"].get("seq", 0)))

    def get(self, program_id: str) -> dict[str, Any]:
        d = self.definition(program_id)
        events = self.events(program_id)
        status = "active"
        rounds: dict[int, dict[str, Any]] = {}
        subscription = None
        for e in events:
            p = e["payload"]
            ev = p["event"]
            if ev in ("paused", "resumed", "stopped") and status != "stopped":
                status = {"paused": "paused", "resumed": "active", "stopped": "stopped"}[ev]
            elif ev == "linked":
                subscription = p.get("subscription_id")
            elif ev in ("preregistered", "holdout_registered", "closed"):
                r = rounds.setdefault(int(p["round"]), {"round": int(p["round"])})
                r[ev] = {**p, "record_id": e["record_id"], "at": e["created_at"]}
        cfg = d["payload"]["config"]
        ordered = [rounds[k] for k in sorted(rounds)]
        out_rounds = [self._round_view(r) for r in ordered]
        current = out_rounds[-1] if out_rounds else None
        phase = "research"
        if current is not None:
            phase = current["phase"]
            if phase == "closed":
                hid = current.get("holdout_id")
                hold = self._holdout_status(hid) if hid else None
                phase = "awaiting_retirement" if hold == "active" else "research"
                current["holdout_status"] = hold
        finished = len([r for r in out_rounds if r["phase"] == "closed"])
        if phase == "research" and finished >= cfg["max_rounds"]:
            phase = "finished"
        return {
            "program_id": program_id,
            "feed_id": cfg["feed_id"],
            "instrument": d["instrument"],
            "timeframe": d["timeframe"],
            "owner": d["payload"]["owner"],
            "created_at": d["created_at"],
            "config": cfg,
            "status": status,
            "phase": phase,
            "rounds_closed": finished,
            "rounds": out_rounds,
            "subscription_id": subscription,
            "code_version": d["code_version"],
            "limitations": d["limitations"],
        }

    @staticmethod
    def _round_view(r: dict[str, Any]) -> dict[str, Any]:
        pre, hold, closed = r.get("preregistered"), r.get("holdout_registered"), r.get("closed")
        phase = "closed" if closed else "verifying" if hold else "waiting"
        view: dict[str, Any] = {"round": r["round"], "phase": phase}
        if pre:
            view.update({
                "snapshot": pre["snapshot"],
                "cycle_id": pre["cycle_id"],
                "research_end": pre["research_end"],
                "holdout_start": pre["holdout_start"],
                "candidates": pre["candidates"],
                "charge_cpu_s": pre.get("charge_cpu_s"),
                "preregistered_at": pre["at"],
                "preregistration_id": pre["record_id"],
            })
        if hold:
            view.update({"holdout_id": hold["holdout_id"], "holdout_dataset": hold["dataset"],
                         "holdout_registered_at": hold["at"]})
        if closed:
            view.update({"outcome": closed["outcome"], "reason": closed.get("reason"),
                         "verdicts": closed.get("verdicts", []), "closed_at": closed["at"]})
        return view

    def _holdout_status(self, holdout_id: str) -> str | None:
        try:
            return HoldoutRegistry(self.store).get(holdout_id)["status"]
        except HoldoutError:
            return None

    def list(self, *, status: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.store.records(kind="research_program", limit=min(limit, 200))
        out = [self.get(r["record_id"]) for r in rows]
        return [p for p in out if status is None or p["status"] == status]

    def ledger(self) -> list[dict[str, Any]]:
        """Programme cycles as M13 quota ledger entries (terminal; charged
        when they were pre-registered)."""
        owners: dict[str, str] = {}
        out = []
        for e in _paged(self.store, kind="program_event"):
            p = e["payload"]
            if p.get("event") != "preregistered":
                continue
            pid = e["dataset"].removeprefix("program:")
            if pid not in owners:
                d = self.store.get(pid)
                owners[pid] = d["payload"]["owner"] if d else ""
            out.append({"principal": owners[pid], "status": "completed",
                        "created_at": e["created_at"], "charge_cpu_s": p.get("charge_cpu_s"),
                        "id": e["record_id"], "program_id": pid})
        return out

    # -------------------------------------------------------------- events
    def _event(self, program_id: str, event: str, data: dict[str, Any], *,
               data_end: int = 0, key: dict[str, Any] | None = None) -> dict[str, Any]:
        """Append one event. ``key`` makes it idempotent (round events);
        without it the event is unique (status changes)."""
        d = self.definition(program_id)
        seq = len(self.events(program_id))
        payload = {"epistemic": "protocol", "event": event, "seq": seq, **data}
        config = {"program": program_id, "event": event,
                  **(key if key is not None else {"seq": seq, "at": self.clock()})}
        rec = self.store.add(
            kind="program_event",
            source=SOURCE,
            dataset=f"program:{program_id}",
            instrument=d["instrument"],
            timeframe=d["timeframe"],
            series="market",
            data_end=int(data_end),
            code_version=CODE_VERSION,
            config=config,
            evidence_grade="not_graded",
            confidence={"basis": "programme protocol"},
            limitations=list(_LIMITATIONS),
            title=f"programme {program_id}: {event}"
                  + (f" (round {data['round']})" if "round" in data else ""),
            payload=payload,
            parents=[(program_id, "derived_from")],
        )
        return rec

    def link(self, program_id: str, subscription_id: str) -> dict[str, Any]:
        self._event(program_id, "linked", {"subscription_id": subscription_id},
                    key={"subscription": subscription_id})
        return self.get(program_id)

    def set_status(self, program_id: str, event: str, actor: str,
                   reason: str = "") -> dict[str, Any]:
        cur = self.get(program_id)
        if cur["status"] == "stopped":
            raise ProgramError("program_stopped", "a stopped programme cannot change", 409)
        want = {"paused": "paused", "resumed": "active", "stopped": "stopped"}[event]
        if cur["status"] == want:
            return cur
        self._event(program_id, event, {"actor": actor[:120], "reason": reason[:300]})
        return self.get(program_id)

    # ---------------------------------------------------------------- step
    def step(self, program_id: str, hooks: Hooks, *, budget_s: float = 45.0,
             actor: str = "system:infinity") -> dict[str, Any]:
        """One bounded step. ``done`` is False while a verification is in
        progress and the caller should call again soon."""
        lock = _lock(program_id)
        if not lock.acquire(blocking=False):
            return {"done": True, "action": "busy", "program": self.get(program_id)}
        try:
            return self._step(program_id, hooks, budget_s, actor)
        finally:
            lock.release()

    def _step(self, program_id: str, hooks: Hooks, budget_s: float,
              actor: str) -> dict[str, Any]:
        started = time.monotonic()
        prog = self.get(program_id)
        if prog["status"] != "active":
            return self._out(prog, True, f"program_{prog['status']}")
        phase = prog["phase"]
        if phase == "finished":
            self._event(program_id, "stopped", {"actor": actor[:120],
                                               "reason": "max_rounds reached"})
            return self._out(self.get(program_id), True, "max_rounds_reached")
        if phase == "awaiting_retirement":
            cur = prog["rounds"][-1]
            return self._out(prog, True, "awaiting_retirement",
                             holdout_id=cur.get("holdout_id"))
        if phase == "research":
            return self._research(prog, hooks, actor)
        cur = prog["rounds"][-1]
        if phase == "waiting":
            out = self._waiting(prog, cur, hooks, actor)
            if out is not None:
                return out
            prog = self.get(program_id)
            cur = prog["rounds"][-1]
        remaining = max(1.0, budget_s - (time.monotonic() - started))
        return self._verify(prog, cur, hooks, remaining, actor)

    def _out(self, prog: dict[str, Any], done: bool, action: str, **extra: Any) -> dict[str, Any]:
        return {"done": done, "action": action, "program": prog, **extra}

    def _newest(self, prog: dict[str, Any], hooks: Hooks) -> dict[str, Any] | None:
        snaps = hooks.snapshots(prog["feed_id"])
        return snaps[0] if snaps else None

    def _blocking_holdouts(self, prog: dict[str, Any]) -> list[str]:
        own = {r.get("holdout_id") for r in prog["rounds"]}
        return [
            h["record_id"]
            for h in HoldoutRegistry(self.store).list(instrument=prog["instrument"])
            if h["timeframe"] == prog["timeframe"].upper() and h["status"] == "active"
            and h["record_id"] not in own
        ]

    def _research(self, prog: dict[str, Any], hooks: Hooks, actor: str) -> dict[str, Any]:
        pid = prog["program_id"]
        snap = self._newest(prog, hooks)
        if snap is None:
            return self._out(prog, True, "no_snapshot")
        label = f"{snap['dataset_id']}@{snap['version']}"
        previous = [r for r in prog["rounds"] if r.get("snapshot")]
        if previous and previous[-1]["snapshot"] == label:
            # A new round needs bars this programme has not researched yet.
            return self._out(prog, True, "waiting_for_new_snapshot", snapshot=label)
        blocking = self._blocking_holdouts(prog)
        if blocking:
            return self._out(prog, True, "blocked_by_holdout", holdouts=blocking)
        try:
            hooks.admit(prog["owner"], hooks.charge_cpu_s)
        except Exception as exc:  # M13 AdmissionRefused, raised by the runtime
            if type(exc).__name__ != "AdmissionRefused":
                raise
            return self._out(prog, True, "quota_refused", reason=str(exc),
                             code=getattr(exc, "code", "quota"))
        bars = hooks.load(snap["dataset_id"], snap["version"])
        n = len(prog["rounds"]) + 1
        cfg = prog["config"]
        try:
            out = hooks.cycle(label, max_questions=cfg["max_questions"], seed=cfg["seed"] + n,
                              kinds=cfg["kinds"] or None, templates=cfg["templates"] or None)
        except ValueError as exc:  # e.g. a snapshot the dataset store did not accept
            return self._out(prog, True, "cycle_refused", reason=str(exc)[:300],
                             snapshot=label)
        results = list(out.get("results") or [])[: cfg["candidates"]]
        research_end = int(bars.t[-1])
        step = timeframe_seconds(bars.timeframe)
        candidates = [
            {"record_id": r["record_id"], "subject": r.get("subject"),
             "method": r.get("method"), "evidence_grade": r.get("evidence_grade")}
            for r in results
        ]
        self._event(pid, "preregistered", {
            "round": n,
            "snapshot": label,
            "cycle_id": out.get("cycle_id"),
            "research_end": research_end,
            "holdout_start": research_end + step,
            "holdout_rows": cfg["holdout_rows"],
            "candidates": candidates,
            "results_found": len(out.get("results") or []),
            "charge_cpu_s": hooks.charge_cpu_s,
            "actor": actor[:120],
        }, data_end=research_end, key={"round": n})
        if not candidates:
            self._event(pid, "closed", {"round": n, "outcome": "no_candidates",
                                        "reason": "the cycle found nothing statistically "
                                        "interesting", "verdicts": []},
                        data_end=research_end, key={"round": n})
            return self._out(self.get(pid), True, "no_candidates", snapshot=label)
        return self._out(self.get(pid), True, "preregistered", snapshot=label,
                         candidates=len(candidates))

    def _waiting(self, prog: dict[str, Any], cur: dict[str, Any], hooks: Hooks,
                 actor: str) -> dict[str, Any] | None:
        """Register the forward holdout once enough later bars exist; None
        when it was registered and verification can start."""
        pid = prog["program_id"]
        snap = self._newest(prog, hooks)
        need = int(prog["config"]["holdout_rows"])
        if snap is None:
            return self._out(prog, True, "waiting", bars_after=0, needed=need)
        bars = hooks.load(snap["dataset_id"], snap["version"])
        start = int(cur["holdout_start"])
        after = int((bars.t >= start).sum())
        if after < need:
            return self._out(prog, True, "waiting", bars_after=after, needed=need,
                             snapshot=f"{snap['dataset_id']}@{snap['version']}")
        label = f"{snap['dataset_id']}@{snap['version']}"
        try:
            h = HoldoutRegistry(self.store).register(
                dataset_id=snap["dataset_id"], version=snap["version"], bars=bars,
                holdout_start=start, budget=len(cur["candidates"]),
                purpose=f"forward holdout of programme {pid}, round {cur['round']}",
                actor=f"program:{pid}")
        except HoldoutError as exc:
            self._event(pid, "closed", {"round": cur["round"], "outcome": "holdout_refused",
                                        "reason": f"{exc.code}: {exc}", "verdicts": []},
                        data_end=cur["research_end"], key={"round": cur["round"]})
            return self._out(self.get(pid), True, "holdout_refused", reason=str(exc),
                             code=exc.code)
        self._event(pid, "holdout_registered", {"round": cur["round"],
                                                "holdout_id": h["record_id"],
                                                "dataset": label, "holdout_bars": after,
                                                "actor": actor[:120]},
                    data_end=cur["research_end"], key={"round": cur["round"]})
        return None

    @staticmethod
    def run_id(program_id: str, round_no: int, index: int) -> str:
        return f"pg-{program_id}-r{round_no}-c{index}"

    def _verify(self, prog: dict[str, Any], cur: dict[str, Any], hooks: Hooks,
                budget_s: float, actor: str) -> dict[str, Any]:
        pid = prog["program_id"]
        started = time.monotonic()
        verdicts = []
        for i, cand in enumerate(cur["candidates"]):
            rid = cand["record_id"]
            run_id = self.run_id(pid, cur["round"], i)
            left = budget_s - (time.monotonic() - started)
            try:
                cfg = hooks.verify_config({"holdout_id": cur["holdout_id"],
                                           "dataset": cur["holdout_dataset"]})
                verifier = hooks.verifier_for(rid)
                if left <= 0 and verifier.report(run_id) is None:
                    return self._out(prog, False, "verifying", next_candidate=rid)
                out = verifier.step(run_id, rid, cfg, budget_seconds=max(1.0, left),
                                    actor=f"program:{pid}")
            except ValueError as exc:  # the verifier refused this candidate
                verdicts.append({"record_id": rid, "run_id": run_id, "verdict": "refused",
                                 "reason": str(exc)[:300], "report_id": None})
                continue
            if not out["done"]:
                return self._out(prog, False, "verifying", next_candidate=rid,
                                 next_stage=out.get("next_stage"))
            rep = out["report"]
            p = rep["payload"]
            ho = (p.get("evidence") or {}).get("holdout") or {}
            verdicts.append({"record_id": rid, "run_id": run_id, "verdict": p.get("verdict"),
                             "report_id": rep["record_id"],
                             "holdout": ho.get("status"), "reasons": (p.get("reasons") or [])[:5]})
        self._event(pid, "closed", {"round": cur["round"], "outcome": "verified",
                                    "verdicts": verdicts, "actor": actor[:120]},
                    data_end=cur["research_end"], key={"round": cur["round"]})
        return self._out(self.get(pid), True, "verified", verdicts=verdicts)
