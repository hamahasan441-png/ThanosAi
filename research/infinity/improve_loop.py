"""Improve loop for the THANOS Command test bench (WP7/WP8).

Writes one append-only ``test_report`` knowledge record per finished report,
mirrors a rejected report into the Phase 08 negative-knowledge table, and
builds a read-only summary for the Improve tab. It never applies a patch, never
relaxes a gate and never promotes a strategy: mutation is the M15 Strategy DNA
path and its ``robust_under_stress`` gate, and code changes stay M16 proposals.
"""

from __future__ import annotations

from typing import Any

from research.amqi_x.knowledge import KnowledgeError, KnowledgeStore
from research.infinity import strategy_dna as sd

TEST_REPORT_KIND = "test_report"


def _parent_record(report: dict[str, Any], strategy: dict[str, Any] | None) -> str | None:
    ref = (strategy or {}).get("ref") or {}
    if ref.get("dna_id"):
        return str(ref["dna_id"])
    if ref.get("hypothesis_record"):
        return str(ref["hypothesis_record"])
    return None


def record_test_report(
    store: KnowledgeStore, test: dict[str, Any], report: dict[str, Any]
) -> dict[str, Any] | None:
    """Append one knowledge record for a finished report (idempotent by hash)."""
    try:
        strategy = test.get("strategy")
        parent = _parent_record(report, strategy)
        perf = (report.get("performance") or {}).get("metrics") or {}
        payload: dict[str, Any] = {
            "epistemic": "observation" if report.get("kind") == "strategy" else "observation",
            "test_id": test.get("test_id"),
            "report_id": test.get("report_id"),
            "report_hash": report.get("report_hash"),
            "deterministic_hash": report.get("deterministic_hash"),
            "instrument": report.get("instrument"),
            "timeframe": report.get("timeframe"),
            "kind": report.get("kind"),
            "origin": report.get("origin"),
            "outcome": report.get("outcome"),
            "outcome_reasons": report.get("outcome_reasons") or [],
            "verdict": ((report.get("verdict") or {}).get("label")),
            "not_live": True,
            "metrics": {
                k: perf.get(k)
                for k in ("trades", "net_pnl", "max_drawdown", "win_rate", "sharpe")
                if k in perf
            },
            "single_source": (report.get("data") or {}).get("single_source"),
            "spread_source": (report.get("costs") or {}).get("spread_source"),
        }
        grade = "rejected" if report.get("outcome") == "rejected" else "not_graded"
        parents = [(parent, "tests")] if parent else None
        rec = store.add(
            kind=TEST_REPORT_KIND,
            source="test_bench",
            dataset=str(
                (report.get("data") or {}).get("datasets", [{}])[0].get("dataset", "")
                if (report.get("data") or {}).get("datasets")
                else ""
            ),
            instrument=str(report.get("instrument") or "")[:64],
            timeframe=str(report.get("timeframe") or "")[:8],
            series="historical",
            data_end=int((report.get("data") or {}).get("end") or 0),
            code_version="testbench-1",
            config={"deterministic_hash": report.get("deterministic_hash")},
            evidence_grade=grade,
            confidence={"outcome": report.get("outcome")},
            limitations=list(report.get("limitations") or []),
            title=f"Test report {report.get('instrument')} {report.get('timeframe')}: "
            f"{report.get('outcome')}"[:300],
            payload=payload,
            parents=parents,
        )
        if report.get("outcome") == "rejected":
            _record_negative(store, test, report)
        return rec
    except (KnowledgeError, ValueError, TypeError):
        return None


def _record_negative(
    store: KnowledgeStore, test: dict[str, Any], report: dict[str, Any]
) -> str | None:
    if store.negative is None:
        return None
    strategy = test.get("strategy") or {}
    reasons = list(report.get("outcome_reasons") or []) or ["rejected by the test bench"]
    perf = (report.get("performance") or {}).get("metrics") or {}
    fp = str(strategy.get("fingerprint") or report.get("deterministic_hash") or "")[:64]
    try:
        return store.record_negative(
            fingerprint=fp,
            kind="test_bench",
            hypothesis=str(strategy.get("name") or "unnamed rule"),
            method="test_bench",
            instrument=str(report.get("instrument") or ""),
            timeframe=str(report.get("timeframe") or ""),
            dataset=str(((report.get("data") or {}).get("datasets") or [{}])[-1].get("dataset", ""))
            if (report.get("data") or {}).get("datasets")
            else "",
            data_end=int((report.get("data") or {}).get("end") or 0),
            reason="; ".join(reasons)[:1000],
            failed_tests=reasons,
            metrics={
                k: perf.get(k) for k in ("trades", "net_pnl", "max_drawdown", "sharpe") if k in perf
            },
            conditions=dict((report.get("request") or {}).get("assumptions") or {}),
        )
    except (KnowledgeError, ValueError, TypeError):
        return None


def improve_summary(store: KnowledgeStore, *, limit: int = 100) -> dict[str, Any]:
    """Read-only Improve tab summary built from stored records only."""
    reports = store.records(kind=TEST_REPORT_KIND, limit=limit)
    failures = []
    for r in reports:
        p = r.get("payload") or {}
        if p.get("outcome") == "rejected":
            failures.append(
                {
                    "record_id": r["record_id"],
                    "test_id": p.get("test_id"),
                    "instrument": p.get("instrument"),
                    "timeframe": p.get("timeframe"),
                    "origin": p.get("origin"),
                    "reasons": list(p.get("outcome_reasons") or []),
                    "verdict": p.get("verdict"),
                    "created_at": r.get("created_at"),
                }
            )
    for r in store.records(kind="rejected_finding", limit=limit):
        p = r.get("payload") or {}
        failures.append(
            {
                "record_id": r["record_id"],
                "test_id": None,
                "instrument": r.get("instrument"),
                "timeframe": r.get("timeframe"),
                "origin": "system",
                "reasons": list(r.get("limitations") or [])[:5],
                "verdict": r.get("evidence_grade"),
                "created_at": r.get("created_at"),
            }
        )
    failures.sort(key=lambda f: f.get("created_at") or 0, reverse=True)
    negatives: list[dict[str, Any]] = []
    if store.negative is not None:
        try:
            negatives = store.negative.search_negative(limit=min(limit, 100))
        except Exception:
            negatives = []
    eligible = []
    for r in store.records(kind="strategy_dna", limit=50):
        try:
            g = sd.gate(store, r["record_id"])
        except Exception:
            continue
        if g.get("eligible"):
            eligible.append(
                {
                    "record_id": r["record_id"],
                    "title": r.get("title"),
                    "verdict": g.get("verdict"),
                    "reasons": list(g.get("reasons") or [])[:5],
                }
            )
    proposals = []
    for r in store.records(kind="improvement_proposal", limit=limit):
        payload = r.get("payload") or {}
        children = store.lineage(r["record_id"]).get("children") or []
        decided = any(
            (store.get(c["id"]) or {}).get("kind") == "improvement_decision" for c in children
        )
        if payload.get("status") == "refused" or decided:
            continue
        proposals.append(
            {
                "record_id": r["record_id"],
                "title": payload.get("title"),
                "status": payload.get("status"),
                "author": payload.get("author"),
                "created_at": r.get("created_at"),
            }
        )
    allowed = bool(eligible)
    return {
        "failures": failures[:limit],
        "negative_knowledge": negatives[:limit],
        "eligible_parents": eligible,
        "open_proposals": proposals,
        "mutation": {
            "allowed": allowed,
            "reason": (
                "a robust Strategy DNA parent passed the M15 gate"
                if allowed
                else (
                    "no Strategy DNA record passes the robust_under_stress gate; "
                    "mutation is disabled"
                )
            ),
            "route": "POST /api/v1/infinity/strategies",
        },
        "applies_patches": False,
        "not_live": True,
        "note": "proposals need a human and a passed sandbox gate; the system applies nothing",
    }
