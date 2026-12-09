"""Scientific knowledge graph over the AMQI X knowledge store.

The store already gives append-only, hash-verified records and typed lineage
edges. This module adds what section 7 asks for on top of it:

* an **epistemic status** for every claim (fact, observation, hypothesis,
  assumption, opinion, rejected_claim, unknown), kept in the payload;
* a **claim key** (``subject``, ``scope``, ``conclusion``, ``sign``) so two
  records about the same thing can be compared;
* **contradiction detection** that never overwrites: when a new claim
  disagrees with an earlier one, a ``contradiction`` record is written with
  ``contradicts`` edges to both and the reason, and both claims remain;
* **neighbourhood** and lineage walks, token **search** with Jaccard
  similarity, and an **as-of** view for temporal versioning.
"""

from __future__ import annotations

import re
import time
from collections import deque
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from research.amqi_x.knowledge import KnowledgeStore, LineageRow, RecordRow, _record

EPISTEMIC = (
    "fact",
    "observation",
    "hypothesis",
    "assumption",
    "opinion",
    "rejected_claim",
    "unknown",
)
CONCLUSIONS = ("supported", "rejected", "inconclusive")
CODE_VERSION = "infinity-graph-1"
_TOKEN = re.compile(r"[a-z0-9_]+")


class GraphError(ValueError):
    pass


def tokens(text: str) -> set[str]:
    return {t for t in _TOKEN.findall(text.lower()) if len(t) > 1}


def jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a | b else 0.0


def claim(subject: str, scope: str, conclusion: str, sign: int | None = None) -> dict[str, Any]:
    if conclusion not in CONCLUSIONS:
        raise GraphError(f"conclusion must be one of {CONCLUSIONS}")
    if sign not in (None, -1, 1):
        raise GraphError("sign must be -1, 1 or None")
    return {"subject": subject, "scope": scope, "conclusion": conclusion, "sign": sign}


class KnowledgeGraph:
    def __init__(self, store: KnowledgeStore) -> None:
        self.store = store

    # ------------------------------------------------------------ writing
    def add(
        self,
        *,
        kind: str,
        epistemic: str,
        title: str,
        payload: dict[str, Any],
        claim_key: dict[str, Any] | None = None,
        parents: list[tuple[str, str]] | None = None,
        **record: Any,
    ) -> dict[str, Any]:
        """Store a record with its epistemic status and claim, then check it
        against earlier claims on the same subject."""
        if epistemic not in EPISTEMIC:
            raise GraphError(f"epistemic status must be one of {EPISTEMIC}")
        body = {**payload, "epistemic": epistemic}
        if claim_key is not None:
            body["claim"] = claim_key
        out = self.store.add(kind=kind, title=title, payload=body, parents=parents, **record)
        out["contradictions"] = []
        if claim_key is not None and out.get("created"):
            out["contradictions"] = self._check(out, claim_key, record)
        return out

    def _check(self, new: dict[str, Any], key: dict[str, Any], record: dict[str, Any]) -> list[str]:
        found: list[str] = []
        for old in self.claims(key["subject"]):
            if old["record_id"] == new["record_id"]:
                continue
            ok = old["payload"]["claim"]
            reason = conflict(ok, key)
            if reason is None:
                continue
            c = self.store.add(
                kind="contradiction",
                source="infinity.graph",
                dataset=record.get("dataset", "n/a"),
                instrument=record.get("instrument", ""),
                timeframe=record.get("timeframe", ""),
                series=record.get("series", "historical"),
                data_end=record.get("data_end", 0),
                code_version=CODE_VERSION,
                config={"a": old["record_id"], "b": new["record_id"]},
                evidence_grade="not_graded",
                confidence={"basis": "claim comparison"},
                limitations=["both claims are kept; neither is overwritten"],
                title=f"contradiction on {key['subject']}"[:300],
                payload={
                    "epistemic": "observation",
                    "subject": key["subject"],
                    "earlier": {"record_id": old["record_id"], "claim": ok},
                    "later": {"record_id": new["record_id"], "claim": key},
                    "reason": reason,
                    "resolution": "open",
                },
                parents=[(old["record_id"], "contradicts"), (new["record_id"], "contradicts")],
            )
            found.append(c["record_id"])
        return found

    # ------------------------------------------------------------ reading
    def claims(self, subject: str, limit: int = 500) -> list[dict[str, Any]]:
        """Every record whose claim has this subject, oldest first."""
        like = f'%"subject":"{subject}"%'
        q = (
            select(RecordRow)
            .where(RecordRow.payload.like(like))
            .order_by(RecordRow.created_at, RecordRow.id)
            .limit(limit)
        )
        with Session(self.store.engine) as s:
            rows = [_record(r) for r in s.scalars(q).all()]
        return [r for r in rows if r["payload"].get("claim", {}).get("subject") == subject]

    def contradictions(self, limit: int = 100) -> list[dict[str, Any]]:
        return self.store.records(kind="contradiction", limit=limit)

    def neighbourhood(self, record_id: str, depth: int = 2, limit: int = 200) -> dict[str, Any]:
        """Breadth-first over lineage edges in both directions."""
        seen = {record_id: 0}
        edges: list[dict[str, str]] = []
        queue = deque([record_id])
        with Session(self.store.engine) as s:
            while queue and len(seen) < limit:
                node = queue.popleft()
                if seen[node] >= depth:
                    continue
                rows = s.scalars(
                    select(LineageRow).where(
                        (LineageRow.parent_id == node) | (LineageRow.child_id == node)
                    )
                ).all()
                for e in rows:
                    edges.append(
                        {"parent": e.parent_id, "child": e.child_id, "relation": e.relation}
                    )
                    other = e.child_id if e.parent_id == node else e.parent_id
                    if other not in seen:
                        seen[other] = seen[node] + 1
                        queue.append(other)
            nodes = []
            for rid, d in seen.items():
                r = s.get(RecordRow, rid)
                if r is not None:
                    rec = _record(r)
                    nodes.append(
                        {
                            "record_id": rid,
                            "distance": d,
                            "kind": rec["kind"],
                            "title": rec["title"],
                            "evidence_grade": rec["evidence_grade"],
                            "epistemic": rec["payload"].get("epistemic", "unknown"),
                        }
                    )
        unique = {(e["parent"], e["child"], e["relation"]): e for e in edges}
        return {"root": record_id, "nodes": nodes, "edges": list(unique.values())}

    def search(
        self, query: str, *, kind: str | None = None, limit: int = 20, scan: int = 2000
    ) -> list[dict[str, Any]]:
        """Token Jaccard over title and claim subject, best first."""
        q = tokens(query)
        if not q:
            return []
        stmt = select(RecordRow).order_by(RecordRow.created_at.desc()).limit(scan)
        if kind:
            stmt = stmt.where(RecordRow.kind == kind)
        with Session(self.store.engine) as s:
            rows = [_record(r) for r in s.scalars(stmt).all()]
        scored = []
        for r in rows:
            text = r["title"] + " " + str(r["payload"].get("claim", {}).get("subject", ""))
            score = jaccard(q, tokens(text))
            if score > 0:
                scored.append((score, r))
        scored.sort(key=lambda x: (-x[0], x[1]["record_id"]))
        return [
            {
                "record_id": r["record_id"],
                "kind": r["kind"],
                "title": r["title"],
                "evidence_grade": r["evidence_grade"],
                "epistemic": r["payload"].get("epistemic", "unknown"),
                "similarity": round(score, 4),
            }
            for score, r in scored[:limit]
        ]

    def similar(self, record_id: str, limit: int = 10) -> list[dict[str, Any]]:
        r = self.store.get(record_id)
        if r is None:
            raise GraphError("unknown record")
        text = r["title"] + " " + str(r["payload"].get("claim", {}).get("subject", ""))
        return [x for x in self.search(text, limit=limit + 1) if x["record_id"] != record_id][
            :limit
        ]

    def as_of(self, when: float, *, kind: str | None = None, limit: int = 200) -> dict[str, Any]:
        """What the graph held at ``when`` (records are append-only, so this
        is exact)."""
        stmt = (
            select(RecordRow)
            .where(RecordRow.created_at <= when)
            .order_by(RecordRow.created_at.desc())
            .limit(min(limit, 500))
        )
        if kind:
            stmt = stmt.where(RecordRow.kind == kind)
        with Session(self.store.engine) as s:
            rows = [_record(r) for r in s.scalars(stmt).all()]
        return {
            "as_of": when,
            "now": time.time(),
            "records": [
                {
                    "record_id": r["record_id"],
                    "kind": r["kind"],
                    "title": r["title"],
                    "evidence_grade": r["evidence_grade"],
                }
                for r in rows
            ],
        }

    def summary(self) -> dict[str, Any]:
        with Session(self.store.engine) as s:
            rows = s.execute(select(RecordRow.kind, RecordRow.payload)).all()
        epistemic: dict[str, int] = {}
        kinds: dict[str, int] = {}
        for kind, payload in rows:
            kinds[kind] = kinds.get(kind, 0) + 1
            m = re.search(r'"epistemic":"([a-z_]+)"', payload)
            e = m.group(1) if m else "unknown"
            epistemic[e] = epistemic.get(e, 0) + 1
        return {"records": len(rows), "by_kind": kinds, "by_epistemic_status": epistemic}


def conflict(a: dict[str, Any], b: dict[str, Any]) -> str | None:
    """Why two claims on one subject disagree, or None. Inconclusive results
    contradict nothing."""
    if a["subject"] != b["subject"]:
        return None
    ca, cb = a["conclusion"], b["conclusion"]
    scope = (
        "same scope"
        if a["scope"] == b["scope"]
        else (f"different scope ({a['scope']} vs {b['scope']}): may be scope-dependent")
    )
    if {ca, cb} == {"supported", "rejected"}:
        return f"one claim is supported and the other rejected; {scope}"
    if ca == cb == "supported" and a.get("sign") and b.get("sign") and a["sign"] != b["sign"]:
        return f"both supported with opposite signs; {scope}"
    return None
