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


GRAPH_FILTERS = ("robust", "rejected", "user", "system")
ROBUST_GRADES = (
    "statistically_supported",
    "out_of_sample_validated",
    "walk_forward_validated",
    "robust_under_adversarial_testing",
)


def _node_origin(r: dict[str, Any]) -> str:
    p = r.get("payload") or {}
    origin = p.get("origin")
    if origin in ("human", "system"):
        return str(origin)
    if p.get("idea") and isinstance(p["idea"], dict):
        o = p["idea"].get("origin")
        if o in ("human", "system"):
            return str(o)
    src = str(r.get("source") or "")
    if src.startswith(("agent:", "system", "worker", "test_bench", "infinity")):
        return "system"
    return "human"


def _node_verdict(r: dict[str, Any]) -> str:
    p = r.get("payload") or {}
    if p.get("verdict"):
        return str(p["verdict"])
    outcome = p.get("outcome")
    if outcome:
        return str(outcome)
    return str(r.get("evidence_grade") or "not_graded")


def _matches(r: dict[str, Any], wanted: str) -> bool:
    p = r.get("payload") or {}
    grade = str(r.get("evidence_grade") or "")
    outcome = str(p.get("outcome") or "")
    if wanted == "robust":
        return outcome == "completed" or grade in ROBUST_GRADES
    if wanted == "rejected":
        return outcome == "rejected" or grade == "rejected"
    if wanted == "user":
        return _node_origin(r) == "human"
    if wanted == "system":
        return _node_origin(r) == "system"
    return True


def export_graph(store: KnowledgeStore, *, filter: str | None = None,
                 limit: int = 200) -> dict[str, Any]:
    """Filtered knowledge-graph view for the Android Graph tab (WP7).

    Nodes are records, edges are typed lineage rows between selected nodes,
    contradictions are included with their record ids. Deterministic order:
    nodes by (created_at, record_id), edges by (source, target, relation)."""
    if filter is not None and filter not in GRAPH_FILTERS:
        raise GraphError(f"filter must be one of {list(GRAPH_FILTERS)}")
    cap = max(1, min(int(limit), 300))
    all_records = store.records(limit=500)
    selected = [r for r in all_records if filter is None or _matches(r, filter)]
    # Contradiction records are always included so a rejection never hides one.
    contradictions = [r for r in store.records(kind="contradiction", limit=100)]
    ids = {r["record_id"] for r in selected}
    extra_edges: list[dict[str, str]] = []
    for c in contradictions:
        p = c.get("payload") or {}
        earlier = ((p.get("earlier") or {}).get("record_id"))
        later = ((p.get("later") or {}).get("record_id"))
        if earlier in ids or later in ids or filter is None:
            if c["record_id"] not in ids:
                selected.append(c)
                ids.add(c["record_id"])
            if earlier:
                extra_edges.append({"source": earlier, "target": c["record_id"],
                                    "relation": "contradicts"})
            if later:
                extra_edges.append({"source": later, "target": c["record_id"],
                                    "relation": "contradicts"})
    selected.sort(key=lambda r: (r.get("created_at") or 0, r["record_id"]))
    if len(selected) > cap:
        selected = selected[-cap:]
        ids = {r["record_id"] for r in selected}
    nodes = [
        {
            "id": r["record_id"],
            "kind": r["kind"],
            "label": str(r.get("title") or r["kind"])[:160],
            "verdict": _node_verdict(r),
            "origin": _node_origin(r),
            "evidence_grade": r.get("evidence_grade"),
            "created_at": r.get("created_at"),
        }
        for r in selected
    ]
    seen: set[tuple[str, str, str]] = set()
    edges: list[dict[str, str]] = []
    for r in selected:
        for parent in store.lineage(r["record_id"]).get("parents") or []:
            if parent["id"] in ids:
                key = (parent["id"], r["record_id"], parent["relation"])
                if key not in seen:
                    seen.add(key)
                    edges.append({"source": key[0], "target": key[1], "relation": key[2]})
    for e in extra_edges:
        if e["source"] in ids and e["target"] in ids:
            key = (e["source"], e["target"], e["relation"])
            if key not in seen:
                seen.add(key)
                edges.append(e)
    edges.sort(key=lambda e: (e["source"], e["target"], e["relation"]))
    return {
        "filter": filter,
        "limit": cap,
        "nodes": nodes,
        "edges": edges,
        "contradictions": [c["record_id"] for c in contradictions
                           if c["record_id"] in ids],
        "counts": {"nodes": len(nodes), "edges": len(edges),
                   "contradictions": sum(1 for n in nodes if n["kind"] == "contradiction")},
    }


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
