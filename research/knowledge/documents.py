"""Append-only, versioned knowledge documents (master prompt sections 3 and 10).

The knowledge base stores market-science facts, assumptions, hypotheses,
method notes, limitations, source notes and fundamental observations. Every
record carries:

* a source (name and url or citation);
* a publication timestamp and a data availability timestamp (the availability
  timestamp decides when a document may be used);
* an evidence quality and the basis for it;
* an explicit epistemic kind, so facts, assumptions and hypotheses stay apart;
* optional relations (supersedes, contradicts, supports, revises, related_to,
  derived_from) and an optional structured claim for automatic contradiction
  checks;
* an optional ``review_after`` time for outdated-information detection.

Records are append-only JSON lines with a hash chain and a per-record hash.
A new version of the same ``doc_id`` is a new line; nothing is changed or
deleted. Storage is a file so no database migration is needed and the same
code works on the server and on the phone.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from research.knowledge.catalog import DATA_SOURCES, domains

SCHEMA = "thanos.knowledge_document.v1"
KINDS = (
    "fact",
    "assumption",
    "hypothesis",
    "method",
    "limitation",
    "fundamental_observation",
    "source_note",
)
QUALITY = ("high", "moderate", "low", "unverified")
STANCES = ("supports", "refutes", "neutral")
RELATION_TYPES = ("contradicts", "supports", "revises", "related_to", "derived_from")
MAX_LIMIT = 500
DOC_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{2,79}$")
INPUT_FIELDS = (
    "doc_id",
    "title",
    "domain",
    "kind",
    "text",
    "source",
    "published_at",
    "available_at",
    "evidence_quality",
    "evidence_quality_basis",
    "market",
    "timeframe",
    "tags",
    "claim",
    "relationships",
    "supersedes",
    "review_after",
    "data_required",
)
_DOMAIN_IDS = {d["id"] for d in domains()}


class KnowledgeBaseError(ValueError):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def record_hash(record: dict[str, Any]) -> str:
    body = {k: v for k, v in record.items() if k != "record_hash"}
    return hashlib.sha256(canonical(body).encode()).hexdigest()


def _number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise KnowledgeBaseError("invalid_document", f"{name} must be a number")
    out = float(value)
    if not math.isfinite(out):
        raise KnowledgeBaseError("invalid_document", f"{name} must be finite")
    return out


def _text(value: Any, name: str, *, limit: int = 20_000) -> str:
    if not isinstance(value, str) or not value.strip():
        raise KnowledgeBaseError("invalid_document", f"{name} must be a non-empty string")
    out = value.strip()
    if len(out) > limit:
        raise KnowledgeBaseError("invalid_document", f"{name} is longer than {limit} characters")
    return out


def _source(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise KnowledgeBaseError("invalid_document", "source must be an object")
    unknown = set(raw) - {"name", "url", "citation", "primary"}
    if unknown:
        raise KnowledgeBaseError("invalid_document", f"unknown source fields: {sorted(unknown)}")
    name = _text(raw.get("name"), "source.name")
    url = raw.get("url")
    citation = raw.get("citation")
    if url is not None:
        url = _text(url, "source.url")
        if not url.startswith(("https://", "http://")):
            raise KnowledgeBaseError("invalid_document", "source.url must start with http(s)://")
    if citation is not None:
        citation = _text(citation, "source.citation")
    if not url and not citation:
        raise KnowledgeBaseError(
            "source_required", "source needs a url or a citation so the document is traceable"
        )
    primary = raw.get("primary", False)
    if not isinstance(primary, bool):
        raise KnowledgeBaseError("invalid_document", "source.primary must be a boolean")
    out: dict[str, Any] = {"name": name, "primary": primary}
    if url:
        out["url"] = url
    if citation:
        out["citation"] = citation
    return out


def _claim(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise KnowledgeBaseError("invalid_document", "claim must be an object")
    unknown = set(raw) - {"subject", "predicate", "value", "stance"}
    if unknown:
        raise KnowledgeBaseError("invalid_document", f"unknown claim fields: {sorted(unknown)}")
    stance = str(raw.get("stance") or "").strip().lower()
    if stance not in STANCES:
        raise KnowledgeBaseError("invalid_document", f"claim.stance must be one of {list(STANCES)}")
    out: dict[str, Any] = {
        "subject": _text(raw.get("subject"), "claim.subject", limit=200).lower(),
        "predicate": _text(raw.get("predicate"), "claim.predicate", limit=200).lower(),
        "stance": stance,
    }
    if raw.get("value") is not None:
        value = raw["value"]
        if isinstance(value, bool):
            raise KnowledgeBaseError("invalid_document", "claim.value cannot be a boolean")
        if isinstance(value, (int, float)):
            value = _number(value, "claim.value")
        elif isinstance(value, str):
            value = _text(value, "claim.value", limit=400)
        else:
            raise KnowledgeBaseError("invalid_document", "claim.value must be a number or string")
        out["value"] = value
    return out


def validate_document(raw: Any) -> dict[str, Any]:
    """Validate one document payload and return its normalised form.

    The version and timestamps added by the store are not accepted here.
    """
    if not isinstance(raw, dict):
        raise KnowledgeBaseError("invalid_document", "a document must be an object")
    unknown = set(raw) - set(INPUT_FIELDS)
    if unknown:
        raise KnowledgeBaseError(
            "invalid_document", f"unknown or store-owned fields: {sorted(unknown)}"
        )
    for field in ("doc_id", "title", "domain", "kind", "text", "published_at", "available_at"):
        if raw.get(field) is None:
            raise KnowledgeBaseError("invalid_document", f"{field} is required")
    doc_id = _text(raw["doc_id"], "doc_id", limit=80).lower()
    if not DOC_ID.match(doc_id):
        raise KnowledgeBaseError(
            "invalid_document",
            "doc_id must be 3-80 characters: lowercase letters, digits, dot, underscore or dash",
        )
    title = _text(raw["title"], "title", limit=300)
    domain = _text(raw["domain"], "domain", limit=64).lower()
    if domain not in _DOMAIN_IDS:
        raise KnowledgeBaseError("invalid_document", f"unknown domain {domain!r}")
    kind = _text(raw["kind"], "kind", limit=32).lower()
    if kind not in KINDS:
        raise KnowledgeBaseError("invalid_document", f"kind must be one of {list(KINDS)}")
    text = _text(raw["text"], "text")
    published = _number(raw["published_at"], "published_at")
    available = _number(raw["available_at"], "available_at")
    if available < published:
        raise KnowledgeBaseError(
            "available_before_published", "available_at cannot be earlier than published_at"
        )
    quality = _text(raw.get("evidence_quality") or "unverified", "evidence_quality").lower()
    if quality not in QUALITY:
        raise KnowledgeBaseError(
            "invalid_document", f"evidence_quality must be one of {list(QUALITY)}"
        )
    basis = raw.get("evidence_quality_basis")
    if quality != "unverified":
        basis = _text(basis, "evidence_quality_basis", limit=1000)
    elif basis is not None:
        basis = _text(basis, "evidence_quality_basis", limit=1000)
    out: dict[str, Any] = {
        "doc_id": doc_id,
        "title": title,
        "domain": domain,
        "kind": kind,
        "text": text,
        "source": _source(raw.get("source")),
        "published_at": published,
        "available_at": available,
        "evidence_quality": quality,
    }
    if basis is not None:
        out["evidence_quality_basis"] = basis
    if raw.get("market") is not None:
        out["market"] = _text(raw["market"], "market", limit=120)
    if kind == "fundamental_observation" and "market" not in out:
        raise KnowledgeBaseError(
            "invalid_document", "a fundamental_observation needs its relevant market"
        )
    if raw.get("timeframe") is not None:
        out["timeframe"] = _text(raw["timeframe"], "timeframe", limit=16).upper()
    if raw.get("tags") is not None:
        tags = raw["tags"]
        if not isinstance(tags, list) or any(not isinstance(t, str) or not t.strip() for t in tags):
            raise KnowledgeBaseError("invalid_document", "tags must be a list of non-empty strings")
        out["tags"] = list(dict.fromkeys(t.strip().lower()[:48] for t in tags))[:32]
    if raw.get("claim") is not None:
        out["claim"] = _claim(raw["claim"])
    if raw.get("relationships") is not None:
        rels = raw["relationships"]
        if not isinstance(rels, list):
            raise KnowledgeBaseError("invalid_document", "relationships must be a list")
        clean_rels: list[dict[str, str]] = []
        for rel in rels:
            if not isinstance(rel, dict) or set(rel) - {"type", "target"}:
                raise KnowledgeBaseError("invalid_document", "a relationship is {type, target}")
            rtype = str(rel.get("type") or "").strip().lower()
            if rtype not in RELATION_TYPES:
                raise KnowledgeBaseError(
                    "invalid_document", f"relationship type must be one of {list(RELATION_TYPES)}"
                )
            target = _text(rel.get("target"), "relationship.target", limit=80).lower()
            clean_rels.append({"type": rtype, "target": target})
        out["relationships"] = clean_rels
    if raw.get("supersedes") is not None:
        target = _text(raw["supersedes"], "supersedes", limit=80).lower()
        if target == doc_id:
            raise KnowledgeBaseError(
                "invalid_document",
                "a new version of the same doc_id supersedes it; use another doc_id to "
                "supersede a separate document",
            )
        out["supersedes"] = target
    if raw.get("review_after") is not None:
        review = _number(raw["review_after"], "review_after")
        if review <= available:
            raise KnowledgeBaseError(
                "invalid_document", "review_after must be later than available_at"
            )
        out["review_after"] = review
    if raw.get("data_required") is not None:
        required = raw["data_required"]
        if not isinstance(required, list) or any(r not in DATA_SOURCES for r in required):
            raise KnowledgeBaseError(
                "invalid_document", f"data_required must be a subset of {list(DATA_SOURCES)}"
            )
        out["data_required"] = list(dict.fromkeys(required))
    return out


def _tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9_]+", text.lower()) if len(t) >= 2]


class KnowledgeBase:
    """File-backed append-only knowledge base with a hash chain."""

    def __init__(self, path: str | Path, *, clock: Callable[[], float] = time.time) -> None:
        self.path = Path(path)
        self.clock = clock

    # ------------------------------------------------------------- storage
    def _read(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        records: list[dict[str, Any]] = []
        previous = ""
        with self.path.open("r", encoding="utf-8") as fh:
            for number, line in enumerate(fh, 1):
                if not line.strip():
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise KnowledgeBaseError(
                        "corrupt_log", f"line {number} is not JSON: {exc}", 500
                    ) from exc
                if not isinstance(rec, dict):
                    raise KnowledgeBaseError("corrupt_log", f"line {number} is not an object", 500)
                if rec.get("previous_hash") != previous:
                    raise KnowledgeBaseError(
                        "corrupt_log", f"hash chain is broken at line {number}", 500
                    )
                if record_hash(rec) != rec.get("record_hash"):
                    raise KnowledgeBaseError(
                        "corrupt_log", f"record hash mismatch at line {number}", 500
                    )
                previous = rec["record_hash"]
                records.append(rec)
        return records

    def verify(self) -> dict[str, Any]:
        records = self._read()
        head = records[-1]["record_hash"] if records else ""
        return {"ok": True, "records": len(records), "head_hash": head}

    def append(self, raw: dict[str, Any], *, actor: str = "api") -> dict[str, Any]:
        """Append a validated document as the next version of its doc_id."""
        actor = _text(actor, "actor", limit=80)
        clean = validate_document(raw)
        records = self._read()
        versions = [r for r in records if r["doc_id"] == clean["doc_id"]]
        version = max((int(r["version"]) for r in versions), default=0) + 1
        if "supersedes" in clean:
            target = clean["supersedes"]
            existing = [r for r in records if r["doc_id"] == target]
            if not existing:
                raise KnowledgeBaseError(
                    "unknown_superseded_document", f"supersedes target {target!r} does not exist"
                )
            latest = max(existing, key=lambda r: int(r["version"]))
            if clean["available_at"] < float(latest["available_at"]):
                raise KnowledgeBaseError(
                    "invalid_document",
                    "a superseding document cannot become available before the document "
                    "it supersedes",
                )
        for rel in clean.get("relationships", []):
            if rel["target"] == clean["doc_id"]:
                raise KnowledgeBaseError("invalid_document", "a document cannot relate to itself")
        now = float(self.clock())
        record: dict[str, Any] = {
            "schema": SCHEMA,
            "doc_id": clean["doc_id"],
            "version": version,
            **{k: v for k, v in clean.items() if k != "doc_id"},
            "appended_at": now,
            "actor": actor,
            "previous_hash": records[-1]["record_hash"] if records else "",
        }
        record["record_hash"] = record_hash(record)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(record, sort_keys=True, separators=(",", ":"), default=str)
        line = (payload + "\n").encode()
        fd = os.open(self.path, os.O_APPEND | os.O_CREAT | os.O_WRONLY, 0o644)
        try:
            os.write(fd, line)
            os.fsync(fd)
        finally:
            os.close(fd)
        return record

    # -------------------------------------------------------------- reads
    def history(self, doc_id: str) -> list[dict[str, Any]]:
        doc_id = doc_id.strip().lower()
        return sorted(
            (r for r in self._read() if r["doc_id"] == doc_id),
            key=lambda r: int(r["version"]),
        )

    @staticmethod
    def _active(records: list[dict[str, Any]], as_of: float) -> list[dict[str, Any]]:
        latest: dict[str, dict[str, Any]] = {}
        for rec in records:
            if float(rec["available_at"]) > as_of:
                continue
            current = latest.get(rec["doc_id"])
            if current is None or int(rec["version"]) > int(current["version"]):
                latest[rec["doc_id"]] = rec
        superseded_by: dict[str, str] = {}
        for rec in latest.values():
            target = rec.get("supersedes")
            if target and target in latest:
                superseded_by[target] = rec["doc_id"]
        out = []
        for rec in latest.values():
            doc = dict(rec)
            reasons: list[str] = []
            if doc["doc_id"] in superseded_by:
                reasons.append(f"superseded_by:{superseded_by[doc['doc_id']]}")
            review = doc.get("review_after")
            if review is not None and as_of > float(review):
                reasons.append("review_after_passed")
            doc["superseded_by"] = superseded_by.get(doc["doc_id"])
            doc["outdated"] = bool(reasons)
            doc["outdated_reasons"] = reasons
            out.append(doc)
        return sorted(out, key=lambda d: d["doc_id"])

    def get(self, doc_id: str, *, as_of: float | None = None) -> dict[str, Any] | None:
        doc_id = doc_id.strip().lower()
        t = float(self.clock() if as_of is None else as_of)
        for doc in self._active(self._read(), t):
            if doc["doc_id"] == doc_id:
                return doc
        return None

    def query(
        self,
        *,
        as_of: float | None = None,
        domain: str | None = None,
        kind: str | None = None,
        evidence_quality: str | None = None,
        text: str | None = None,
        include_outdated: bool = True,
        include_superseded: bool = True,
        limit: int = 200,
    ) -> dict[str, Any]:
        t = float(self.clock() if as_of is None else as_of)
        if as_of is not None:
            _number(as_of, "as_of")
        if kind is not None and kind not in KINDS:
            raise KnowledgeBaseError("invalid_request", f"kind must be one of {list(KINDS)}")
        if evidence_quality is not None and evidence_quality not in QUALITY:
            raise KnowledgeBaseError(
                "invalid_request", f"evidence_quality must be one of {list(QUALITY)}"
            )
        if domain is not None and domain not in _DOMAIN_IDS:
            raise KnowledgeBaseError("invalid_request", f"unknown domain {domain!r}")
        limit = max(1, min(int(limit), MAX_LIMIT))
        docs = self._active(self._read(), t)
        filtered = []
        for doc in docs:
            if domain is not None and doc["domain"] != domain:
                continue
            if kind is not None and doc["kind"] != kind:
                continue
            if evidence_quality is not None and doc["evidence_quality"] != evidence_quality:
                continue
            if not include_superseded and doc["superseded_by"] is not None:
                continue
            if not include_outdated and doc["outdated"]:
                continue
            filtered.append(doc)
        if text and text.strip():
            q = _tokens(text)
            scored: list[tuple[float, dict[str, Any]]] = []
            for doc in filtered:
                title = doc["title"].lower()
                body = doc["text"].lower()
                tags = " ".join(doc.get("tags") or [])
                subject = str((doc.get("claim") or {}).get("subject") or "")
                score = 0.0
                for token in q:
                    if token in _tokens(title):
                        score += 3.0
                    if token in _tokens(tags):
                        score += 2.0
                    if token in _tokens(subject):
                        score += 2.0
                    if token in _tokens(body):
                        score += 1.0
                if score > 0:
                    scored.append((score, doc))
            scored.sort(key=lambda pair: (-pair[0], pair[1]["doc_id"]))
            filtered = [doc for _, doc in scored]
        total = len(filtered)
        return {
            "as_of": t,
            "total": total,
            "limit": limit,
            "documents": filtered[:limit],
            "filters": {
                "domain": domain,
                "kind": kind,
                "evidence_quality": evidence_quality,
                "text": text,
                "include_outdated": include_outdated,
                "include_superseded": include_superseded,
            },
        }

    # ------------------------------------------------- contradictions
    def contradictions(
        self, *, as_of: float | None = None, doc_id: str | None = None
    ) -> dict[str, Any]:
        """Explicit contradictions and opposite/different claims at ``as_of``.

        Only documents active at ``as_of`` that are not superseded are
        compared. Two claims conflict when they share subject and predicate,
        have compatible market scope, and either take opposite stances
        (supports vs refutes) or give different numeric values.
        """
        t = float(self.clock() if as_of is None else as_of)
        if as_of is not None:
            _number(as_of, "as_of")
        active = [
            d
            for d in self._active(self._read(), t)
            if d["superseded_by"] is None
        ]
        by_id = {d["doc_id"]: d for d in active}
        found: dict[tuple[str, str, str, str], dict[str, str]] = {}

        def add(a: str, b: str, kind: str, reason: str) -> None:
            if a == b:
                return
            key = tuple(sorted((a, b))) + (kind, reason)
            found[key] = {"a": key[0], "b": key[1], "kind": kind, "reason": reason}

        for doc in active:
            for rel in doc.get("relationships", []):
                if rel["type"] == "contradicts" and rel["target"] in by_id:
                    add(doc["doc_id"], rel["target"], "explicit", "declared contradiction")
            target = doc.get("supersedes")
            if target and target in by_id:
                continue

        claims = [d for d in active if d.get("claim")]
        for i, a in enumerate(claims):
            ca = a["claim"]
            for b in claims[i + 1 :]:
                cb = b["claim"]
                if ca["subject"] != cb["subject"] or ca["predicate"] != cb["predicate"]:
                    continue
                ma, mb = a.get("market"), b.get("market")
                if ma and mb and ma.lower() != mb.lower():
                    continue
                ta, tb = a.get("timeframe"), b.get("timeframe")
                if ta and tb and ta != tb:
                    continue
                sa, sb = ca["stance"], cb["stance"]
                if {sa, sb} == {"supports", "refutes"}:
                    add(a["doc_id"], b["doc_id"], "claim", "opposite stance on the same claim")
                    continue
                va, vb = ca.get("value"), cb.get("value")
                if isinstance(va, (int, float)) and isinstance(vb, (int, float)):
                    if not math.isclose(float(va), float(vb), rel_tol=1e-9, abs_tol=1e-12):
                        add(
                            a["doc_id"], b["doc_id"], "claim",
                            "different values for the same claim",
                        )
        pairs = sorted(found.values(), key=lambda p: (p["a"], p["b"], p["kind"], p["reason"]))
        if doc_id is not None:
            doc_id = doc_id.strip().lower()
            pairs = [p for p in pairs if doc_id in (p["a"], p["b"])]
        return {"as_of": t, "count": len(pairs), "contradictions": pairs}

    def outdated(self, *, as_of: float | None = None) -> dict[str, Any]:
        t = float(self.clock() if as_of is None else as_of)
        rows = [
            {
                "doc_id": d["doc_id"],
                "version": d["version"],
                "reasons": d["outdated_reasons"],
                "superseded_by": d["superseded_by"],
            }
            for d in self._active(self._read(), t)
            if d["outdated"]
        ]
        return {"as_of": t, "count": len(rows), "documents": rows}
