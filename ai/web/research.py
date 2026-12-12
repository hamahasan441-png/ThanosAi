"""Research records. A blocked search does not invent sources."""

from __future__ import annotations

import json
import os
import threading
import uuid
from collections.abc import Callable
from pathlib import Path

from ai.web.errors import WebError
from ai.web.search import SearchRouter, plan_queries

Fetcher = Callable[[str], dict[str, object]]
MODES = frozenset(
    {
        "quick",
        "standard",
        "deep",
        "academic",
        "technical",
        "competitive",
        "investigative",
        "monitor",
    }
)


class ResearchStore:
    def __init__(self, router: SearchRouter, fetcher: Fetcher, path: str | None = None) -> None:
        self.router = router
        self.fetcher = fetcher
        self.path = path
        self.records: dict[str, dict[str, object]] = {}
        self.monitors: dict[str, dict[str, object]] = {}
        self._lock = threading.Lock()
        if path:
            self._load()

    def start(self, owner_id: str, objective: str, mode: str = "standard") -> dict[str, object]:
        owner_id = _owner(owner_id)
        if mode not in MODES:
            raise WebError("bad_mode", "research mode is not supported", 400)
        queries = plan_queries(objective, mode=mode)
        record: dict[str, object] = {
            "id": uuid.uuid4().hex[:16],
            "owner_id": owner_id,
            "objective": " ".join(objective.split()),
            "mode": mode,
            "queries": queries,
            "status": "planned",
            "hits": [],
            "evidence": [],
            "gaps": [],
            "contradictions": [],
            "roles": ["research_director", "source_checker"],
        }
        try:
            found = self.router.search(queries[0], owner_id=owner_id)
        except WebError as exc:
            record["status"] = "blocked"
            record["gaps"] = [exc.code]
            self._save_record(record)
            return _public(record)
        hits = found["hits"]
        record["hits"] = hits
        record["search"] = {"provider": found.get("provider"), "cached": found.get("cached"),
                            "fallback": found.get("fallback")}
        record["status"] = "sources_listed" if hits else "no_hits"
        if not hits:
            record["gaps"] = ["no_search_hits"]
        self._save_record(record)
        return _public(record)

    def inspect(
        self,
        owner_id: str,
        research_id: str,
        url: str,
        *,
        from_search: bool,
        claim_key: str | None = None,
    ) -> dict[str, object]:
        record = self._owned(owner_id, research_id)
        hits = record["hits"]
        assert isinstance(hits, list)
        if from_search and url not in {hit["url"] for hit in hits if isinstance(hit, dict)}:
            raise WebError("url_not_in_results", "that URL was not in the search hits", 403)
        page = self.fetcher(url)
        evidence = {
            "id": uuid.uuid4().hex[:16],
            "url": page["url"],
            "title": page["title"],
            "text": str(page["text"])[:1000],
            "content_hash": page["content_hash"],
            "trust": "external",
            "verification": "untested",
            "claim": str(page["title"] or str(page["text"])[:120]),
            "claim_key": claim_key,
            "origin": "search" if from_search else "user_supplied",
        }
        items = record["evidence"]
        assert isinstance(items, list)
        if claim_key:
            for earlier in items:
                same_key = earlier.get("claim_key") == claim_key
                different = earlier.get("content_hash") != evidence["content_hash"]
                if same_key and different:
                    contradictions = record["contradictions"]
                    assert isinstance(contradictions, list)
                    contradictions.append([earlier["id"], evidence["id"]])
        items.append(evidence)
        record["status"] = "evidence_collected"
        self._save_record(record)
        return evidence

    def report(self, owner_id: str, research_id: str) -> dict[str, object]:
        record = self._owned(owner_id, research_id)
        evidence = record["evidence"]
        assert isinstance(evidence, list)
        gaps = record["gaps"]
        assert isinstance(gaps, list)
        lines = [
            f"# {record['objective']}",
            "",
            "Source claims stay unverified. This report does not translate them.",
            "",
        ]
        if not evidence:
            lines.append("No page was inspected. No finding is stated.")
            if gaps:
                lines.append("Gap: " + ", ".join(str(item) for item in gaps))
            return {
                "markdown": "\n".join(lines),
                "citations": [],
                "translation": "not_performed",
            }
        lines.append("## Evidence")
        citations = []
        for item in evidence:
            lines.append(f"- {item['claim']}")
            lines.append(f"  Source: {item['url']}")
            citations.append({"evidence_id": item["id"], "url": item["url"]})
        contradictions = record["contradictions"]
        if isinstance(contradictions, list) and contradictions:
            lines.append("")
            lines.append("Conflicting evidence was kept. Nothing was dropped.")
        return {
            "markdown": "\n".join(lines),
            "citations": citations,
            "translation": "not_performed",
        }

    def watch(self, owner_id: str, url: str) -> dict[str, object]:
        owner_id = _owner(owner_id)
        page = self.fetcher(url)
        monitor = {
            "id": uuid.uuid4().hex[:16],
            "owner_id": owner_id,
            "url": page["url"],
            "content_hash": page["content_hash"],
            "checks": 1,
        }
        self.monitors[str(monitor["id"])] = monitor
        self._dump()
        return {"id": monitor["id"], "content_hash": monitor["content_hash"], "changed": False}

    def check(self, owner_id: str, monitor_id: str) -> dict[str, object]:
        monitor = self.monitors.get(monitor_id)
        if monitor is None or monitor["owner_id"] != _owner(owner_id):
            raise WebError("unknown_monitor", "monitor was not found", 404)
        page = self.fetcher(str(monitor["url"]))
        changed = page["content_hash"] != monitor["content_hash"]
        previous = monitor["content_hash"]
        monitor["content_hash"] = page["content_hash"]
        monitor["checks"] = int(monitor["checks"]) + 1
        self._dump()
        return {"changed": changed, "previous_hash": previous, "content_hash": page["content_hash"]}

    def _owned(self, owner_id: str, research_id: str) -> dict[str, object]:
        record = self.records.get(research_id)
        if record is None or record["owner_id"] != _owner(owner_id):
            raise WebError("unknown_research", "research was not found", 404)
        return record

    def _save_record(self, record: dict[str, object]) -> None:
        self.records[str(record["id"])] = record
        self._dump()

    def _dump(self) -> None:
        if not self.path:
            return
        target = Path(self.path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            payload = json.dumps({"records": self.records, "monitors": self.monitors})
            # Write then rename so a crash mid-write does not leave a truncated file.
            scratch = target.with_name(f"{target.name}.{os.getpid()}.tmp")
            scratch.write_text(payload, encoding="utf-8")
            os.replace(scratch, target)

    def _load(self) -> None:
        target = Path(self.path or "")
        if not target.is_file():
            return
        payload = json.loads(target.read_text(encoding="utf-8"))
        self.records = payload.get("records", {})
        self.monitors = payload.get("monitors", {})


def _owner(owner_id: str) -> str:
    cleaned = owner_id.strip()
    if not cleaned or len(cleaned) > 80:
        raise WebError("owner_required", "owner_id is required", 400)
    return cleaned


def _public(record: dict[str, object]) -> dict[str, object]:
    return {
        "id": record["id"],
        "owner_id": record["owner_id"],
        "objective": record["objective"],
        "mode": record["mode"],
        "status": record["status"],
        "queries": record["queries"],
        "hits": record["hits"],
        "evidence_count": len(record["evidence"]) if isinstance(record["evidence"], list) else 0,
        "gaps": record["gaps"],
        "roles": record["roles"],
        "search": record.get("search"),
    }
