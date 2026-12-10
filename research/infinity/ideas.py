"""Idea & Hypothesis Lab: the human idea lifecycle (Infinity M12).

Everything is an append-only record in the knowledge store, so nothing is
ever overwritten:

- ``idea``: the original input, exactly as submitted (version 1), with its
  origin (``human``, ``ai_suggested`` or ``imported``);
- ``idea_version``: every later revision (2, 3, ...), linked ``revises``;
- ``idea_decision``: submit, accept, reject, archive, restore, and proposal
  approvals or rejections, each with its actor and reason;
- ``idea_interpretation``: deterministic or provider interpretations, kept
  apart from the user's text;
- ``hypothesis_candidate`` and ``research_proposal``: see ``ideabuilder``.

All records of one idea share the dataset key ``idea:<idea_id>``, which is
how they are found again. An idea is an untested idea (evidence level 0);
nothing here can raise an evidence level.
"""

from __future__ import annotations

import time
import uuid
from typing import Any

from research.amqi_x.knowledge import KnowledgeStore

CODE = "infinity-m12-ideas-1"
SOURCE = "infinity.idealab"
FIELDS = (
    "title",
    "description",
    "market",
    "timeframe",
    "domain",
    "expected_relationship",
    "expression",
    "feature",
    "observations",
    "assumptions",
    "alternatives",
    "data_preference",
    "instructions",
)
LIST_FIELDS = ("observations", "assumptions", "alternatives")
REQUIRED = ("title", "description")
ORIGINS = ("human", "ai_suggested", "imported")
STATUSES = ("draft", "awaiting_review", "accepted", "rejected", "archived")
# action -> (allowed from, resulting status)
TRANSITIONS = {
    "submit": ({"draft"}, "awaiting_review"),
    "accept": ({"awaiting_review", "draft"}, "accepted"),
    "reject": ({"awaiting_review", "draft", "accepted"}, "rejected"),
    "archive": ({"draft", "awaiting_review", "accepted", "rejected"}, "archived"),
    "restore": ({"archived"}, "draft"),
}
MAX_TEXT = 4000
MAX_ITEMS = 20


class IdeaError(ValueError):
    def __init__(self, message: str, code: str = "idea_rejected") -> None:
        super().__init__(message)
        self.code = code


def clean_fields(raw: dict[str, Any], *, partial: bool = False) -> dict[str, Any]:
    """Validate shape and size only. The user's wording is never rewritten."""
    unknown = sorted(set(raw) - set(FIELDS))
    if unknown:
        raise IdeaError(f"unknown idea fields {unknown}", "invalid_idea")
    out: dict[str, Any] = {}
    for k in FIELDS:
        if k not in raw or raw[k] is None:
            continue
        v = raw[k]
        if k in LIST_FIELDS:
            if not isinstance(v, list) or len(v) > MAX_ITEMS:
                raise IdeaError(f"{k} must be a list of at most {MAX_ITEMS} items", "invalid_idea")
            items = [str(x) for x in v]
            if any(len(x) > MAX_TEXT for x in items):
                raise IdeaError(f"an item of {k} is too long", "invalid_idea")
            out[k] = items
        else:
            if not isinstance(v, str) or len(v) > MAX_TEXT:
                raise IdeaError(f"{k} must be text of at most {MAX_TEXT} characters",
                                "invalid_idea")
            out[k] = v
    if not partial:
        missing = [k for k in REQUIRED if not str(out.get(k, "")).strip()]
        if missing:
            raise IdeaError(f"an idea needs {missing}", "invalid_idea")
    return out


def _key(idea_id: str) -> str:
    return f"idea:{idea_id}"


class IdeaLab:
    def __init__(self, store: KnowledgeStore, clock: Any = time.time) -> None:
        self.store = store
        self.clock = clock

    # ------------------------------------------------------------ writes
    def _add(self, kind: str, idea_id: str, config: dict[str, Any], title: str,
             payload: dict[str, Any], instrument: str = "",
             parents: list[tuple[str, str]] | None = None,
             limitations: list[str] | None = None) -> dict[str, Any]:
        return self.store.add(
            kind=kind, source=SOURCE, dataset=_key(idea_id), instrument=instrument[:64],
            timeframe="", series="idea", data_end=0, code_version=CODE,
            config={"idea_id": idea_id, **config}, evidence_grade="not_graded",
            confidence={}, limitations=limitations or [
                "an idea is an untested statement (evidence level 0), not a finding"],
            title=title[:300], payload={"epistemic": "hypothesis", "idea_id": idea_id, **payload},
            parents=parents,
        )

    def create(self, fields: dict[str, Any], *, actor: str, origin: str = "human",
               submit: bool = False, origin_detail: dict[str, Any] | None = None,
               idea_id: str | None = None) -> dict[str, Any]:
        if origin not in ORIGINS:
            raise IdeaError(f"origin must be one of {list(ORIGINS)}", "invalid_idea")
        f = clean_fields(fields)
        if origin == "ai_suggested":
            detail = origin_detail or {}
            need = ("source_records", "reason", "confidence_label", "unknowns", "test")
            if any(k not in detail for k in need):
                raise IdeaError(f"an AI-suggested idea must state {list(need)}", "invalid_idea")
        iid = idea_id or "id_" + uuid.uuid4().hex[:20]
        status = "awaiting_review" if (submit or origin != "human") else "draft"
        rec = self._add(
            "idea", iid, {"v": 1}, f["title"],
            {"version": 1, "origin": origin, "origin_detail": origin_detail or {},
             "original": f, "created_by": actor, "initial_status": status},
            instrument=f.get("market", ""),
        )
        return self.get(rec["payload"]["idea_id"])

    def revise(self, idea_id: str, fields: dict[str, Any], *, actor: str, base_version: int,
               note: str = "") -> dict[str, Any]:
        cur = self.get(idea_id)
        if cur["status"] in ("archived",):
            raise IdeaError("an archived idea cannot be revised; restore it first", "idea_state")
        if base_version != cur["version"]:
            raise IdeaError(f"the idea is at version {cur['version']}, not {base_version}",
                            "version_conflict")
        changes = clean_fields(fields, partial=True)
        merged = {**cur["fields"], **changes}
        for k in REQUIRED:
            if not str(merged.get(k, "")).strip():
                raise IdeaError(f"{k} cannot be emptied", "invalid_idea")
        changed = sorted(k for k in changes if cur["fields"].get(k) != changes[k])
        if not changed:
            raise IdeaError("the revision changes nothing", "invalid_idea")
        v = cur["version"] + 1
        self._add(
            "idea_version", idea_id, {"v": v}, merged["title"],
            {"version": v, "fields": merged, "changed": changed, "note": note[:1000],
             "by": actor},
            instrument=merged.get("market", ""),
            parents=[(cur["latest_record_id"], "revises")],
        )
        return self.get(idea_id)

    def decide(self, idea_id: str, action: str, *, actor: str, reason: str = "") -> dict[str, Any]:
        cur = self.get(idea_id)
        if action not in TRANSITIONS:
            raise IdeaError(f"action must be one of {list(TRANSITIONS)}", "invalid_idea")
        allowed, to = TRANSITIONS[action]
        if cur["status"] not in allowed:
            raise IdeaError(f"cannot {action} an idea that is {cur['status']}", "idea_state")
        n = len(cur["decisions"]) + 1
        self._add(
            "idea_decision", idea_id, {"n": n, "action": action}, f"{action}: {cur['title']}",
            {"action": action, "from": cur["status"], "to": to, "by": actor,
             "reason": reason[:1000], "at": self.clock(), "target": "idea",
             "version": cur["version"]},
            parents=[(cur["record_id"], "derived_from")],
        )
        return self.get(idea_id)

    def record_proposal_decision(self, idea_id: str, proposal_id: str, action: str, *,
                                 actor: str, reason: str, extra: dict[str, Any]) -> dict[str, Any]:
        cur = self.get(idea_id)
        n = len(cur["decisions"]) + 1
        return self._add(
            "idea_decision", idea_id, {"n": n, "action": action, "proposal": proposal_id},
            f"{action}: proposal {proposal_id}",
            {"action": action, "from": None, "to": None, "by": actor, "reason": reason[:1000],
             "at": self.clock(), "target": "proposal", "proposal_id": proposal_id, **extra},
            parents=[(proposal_id, "derived_from")],
        )

    # ------------------------------------------------------------- reads
    def records(self, idea_id: str, kind: str | None = None) -> list[dict[str, Any]]:
        rows = self.store.records(dataset=_key(idea_id), kind=kind, limit=500)
        rows = [r for r in rows if r["dataset"] == _key(idea_id)]
        return sorted(rows, key=lambda r: (r["created_at"], r["record_id"]))

    def get(self, idea_id: str) -> dict[str, Any]:
        rows = self.records(idea_id)
        base = next((r for r in rows if r["kind"] == "idea"), None)
        if base is None:
            raise IdeaError(f"no idea {idea_id}", "idea_not_found")
        versions = [{"version": 1, "fields": base["payload"]["original"], "changed": [],
                     "note": "original input", "by": base["payload"]["created_by"],
                     "record_id": base["record_id"], "at": base["created_at"]}]
        for r in rows:
            if r["kind"] == "idea_version":
                p = r["payload"]
                versions.append({"version": p["version"], "fields": p["fields"],
                                 "changed": p["changed"], "note": p["note"], "by": p["by"],
                                 "record_id": r["record_id"], "at": r["created_at"]})
        versions.sort(key=lambda v: v["version"])
        status = base["payload"]["initial_status"]
        decisions = []
        for r in rows:
            if r["kind"] != "idea_decision":
                continue
            p = r["payload"]
            decisions.append({"record_id": r["record_id"], **{k: v for k, v in p.items()
                                                                 if k not in ("epistemic",)}})
            if p.get("target") == "idea" and p.get("to"):
                status = p["to"]
        latest = versions[-1]
        return {
            "idea_id": idea_id,
            "record_id": base["record_id"],
            "latest_record_id": latest["record_id"],
            "title": latest["fields"]["title"],
            "origin": base["payload"]["origin"],
            "origin_detail": base["payload"]["origin_detail"],
            "original": base["payload"]["original"],
            "fields": latest["fields"],
            "version": latest["version"],
            "versions": versions,
            "status": status,
            "decisions": decisions,
            "created_by": base["payload"]["created_by"],
            "created_at": base["created_at"],
            "evidence_level": {"level": 0, "name": "untested_idea"},
            "verified": all(self.store.verify(r["record_id"]) for r in rows),
        }

    def list(self, *, status: str | None = None, origin: str | None = None,
             limit: int = 100) -> list[dict[str, Any]]:
        if status and status not in STATUSES:
            raise IdeaError(f"status must be one of {list(STATUSES)}", "invalid_idea")
        out = []
        for r in self.store.records(kind="idea", limit=500):
            if r["source"] != SOURCE:
                continue
            i = self.get(r["payload"]["idea_id"])
            if (status and i["status"] != status) or (origin and i["origin"] != origin):
                continue
            out.append({k: i[k] for k in ("idea_id", "title", "origin", "status", "version",
                                          "created_at", "created_by")}
                       | {"market": i["fields"].get("market"),
                          "timeframe": i["fields"].get("timeframe")})
            if len(out) >= limit:
                break
        return out

    def history(self, idea_id: str) -> list[dict[str, Any]]:
        """Every record of the idea in order: the audit trail."""
        return [
            {"record_id": r["record_id"], "kind": r["kind"], "title": r["title"],
             "at": r["created_at"], "record_hash": r["record_hash"],
             "verified": self.store.verify(r["record_id"])}
            for r in self.records(idea_id)
        ]
