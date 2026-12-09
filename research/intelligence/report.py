"""Research reports built only from stored records.

A report reads one stored job (its configuration, stage outputs and
checkpoints) plus the rows that job wrote: profile, pattern evaluations,
hypothesis tests, relationships, negative knowledge. Nothing is recomputed
or invented here; a stage that did not run is reported as ``not_run`` with
its reason. The JSON body is hashed, and Markdown and HTML are rendered
from that same body.
"""

from __future__ import annotations

import hashlib
import html
import json
import time
from typing import Any

SECTIONS = (
    ("executive_summary", "Executive summary"),
    ("scope", "Scope and configuration"),
    ("provenance", "Data provenance"),
    ("data_quality", "Data quality"),
    ("profile", "Market behaviour profile"),
    ("sessions", "Sessions"),
    ("structure", "Price structure"),
    ("liquidity", "Liquidity behaviour"),
    ("zones", "Order blocks, FVGs and imbalances"),
    ("support_resistance", "Support and resistance"),
    ("regimes", "Regimes and transitions"),
    ("multi_timeframe", "Multi-timeframe context"),
    ("patterns", "Pattern discovery"),
    ("hypotheses", "Hypotheses"),
    ("cross_market", "Cross-market relationships"),
    ("causal", "Observations and causal screening"),
    ("adversarial", "Adversarial testing"),
    ("negative_knowledge", "Negative knowledge"),
    ("limitations", "Limitations and reproducibility"),
)
NOTICE = (
    "Research findings are not trading signals. Statistical validity is reported separately "
    "from tradability; nothing here claims profitability."
)


def _stage(result: dict[str, Any], name: str) -> dict[str, Any]:
    st = result.get("stages", {}).get(name)
    if st is None:
        return {"status": "not_run", "reason": "stage was not part of this job"}
    return st


def build(store: Any, job: dict[str, Any]) -> dict[str, Any]:
    res = job.get("result") or {}
    cfg = job.get("config") or {}
    ds = res.get("dataset", {})
    label = ds.get("label")
    series = ds.get("series", "unknown")
    inst = ds.get("instrument") or cfg.get("instrument")
    tf = ds.get("timeframe") or cfg.get("timeframe")
    evals = [
        e for e in store.pattern_evaluations(instrument=inst, limit=500) if e["dataset"] == label
    ]
    hyps = []
    for h in store.hypotheses(instrument=inst):
        tests = [t for t in h["tests"] if t["dataset"] == label]
        if tests:
            hyps.append(
                {
                    "hypothesis_id": h["hypothesis_id"],
                    "statement": h["statement"],
                    "outcome": tests[0]["outcome"],
                    "reasons": tests[0]["reasons"],
                    "retest_reason": tests[0]["retest_reason"],
                    "train": tests[0]["measurement"]["train"],
                }
            )
    profiles = [p for p in store.profiles(instrument=inst) if p["dataset"] == label]
    rels = [
        r
        for r in store.relationships(instrument=inst, latest=True)
        if label in r.get("datasets", [])
    ]
    negs = [n for n in store.search_negative(instrument=inst, limit=200) if n["dataset"] == label]
    levels: dict[str, int] = {}
    for e in evals:
        levels[e["evidence_level"]] = levels.get(e["evidence_level"], 0) + 1
    outcomes: dict[str, int] = {}
    for h in hyps:
        outcomes[h["outcome"]] = outcomes.get(h["outcome"], 0) + 1
    sec: dict[str, Any] = {}
    sec["executive_summary"] = {
        "instrument": inst,
        "timeframe": tf,
        "series": series,
        "job_status": job.get("status"),
        "pattern_levels": levels,
        "hypothesis_outcomes": outcomes,
        "relationships": [r["relationship"] for r in rels],
        "synthetic_warning": "synthetic test data: not market research"
        if series == "synthetic"
        else None,
        "notice": NOTICE,
    }
    sec["scope"] = {
        "mode": job.get("kind"),
        "config": cfg,
        "config_hash": job.get("config_hash"),
        "requested_by": job.get("requested_by"),
    }
    sec["provenance"] = ds or {"status": "not_run", "reason": "no dataset recorded"}
    sec["data_quality"] = _stage(res, "data_quality")
    sec["profile"] = profiles[0] if profiles else _stage(res, "profile")
    sec["sessions"] = (profiles[0].get("sessions") if profiles else None) or {
        "status": "not_run",
        "reason": "no profile stored for this dataset",
    }
    for key in (
        "structure",
        "liquidity",
        "zones",
        "support_resistance",
        "regimes",
        "multi_timeframe",
        "causal",
        "adversarial",
    ):
        sec[key] = _stage(res, key)
    sec["patterns"] = {
        "stage": _stage(res, "patterns"),
        "stored_evaluations": [
            {
                "pattern_key": e["dna"]["pattern_key"],
                "name": e["dna"]["name"],
                "definition": e["dna"]["definition"],
                "evidence_level": e["evidence_level"],
                "reasons": e["reasons"],
                "sample_size": e["sample_size"],
                "expected_behavior": e["expected_behavior"],
                "failure_conditions": e["failure_conditions"],
            }
            for e in evals
        ],
    }
    sec["hypotheses"] = {"stage": _stage(res, "hypotheses"), "tests": hyps}
    sec["cross_market"] = {
        "stage": _stage(res, "cross_market"),
        "stored": [
            {
                "pair": f"{r['a']}/{r['b']}",
                "relationship": r["relationship"],
                "correlation": r["correlation"],
                "causality": r["causality"],
            }
            for r in rels
        ],
    }
    sec["negative_knowledge"] = [
        {
            "hypothesis": n["hypothesis"],
            "reason": n["failure_reason"],
            "fingerprint": n["fingerprint"],
        }
        for n in negs
    ]
    sec["limitations"] = {
        "code_version": res.get("code_version"),
        "algorithm_versions": res.get("algorithm_versions"),
        "events_hash": res.get("events_hash"),
        "seed": cfg.get("seed", 0),
        "known_limits": [
            "detectors are rule-based and parameterised; the defaults are recorded per event",
            "liquidity terms describe price behaviour near levels; order flow is not observed",
            "regime labels and HMM states are estimates with recorded uncertainty",
            "lead-lag and correlation are associations, not causes",
        ],
        "failed_stages": [
            k
            for k, v in res.get("stages", {}).items()
            if isinstance(v, dict) and v.get("status") == "failed"
        ],
    }
    body = {
        "kind": "manual_research" if job.get("kind") == "manual" else job.get("kind", "research"),
        "subject": f"{inst}:{tf}:{label}",
        "job_id": job.get("job_id"),
        "built_at": time.time(),
        "sections": [{"key": k, "title": t, "content": sec[k]} for k, t in SECTIONS],
    }
    stable = {k: v for k, v in body.items() if k != "built_at"}
    body["report_hash"] = hashlib.sha256(
        json.dumps(stable, sort_keys=True, default=str).encode()
    ).hexdigest()
    return body


def to_markdown(report: dict[str, Any]) -> str:
    lines = [
        f"# Research report: {report['subject']}",
        "",
        f"> {NOTICE}",
        "",
        f"report_hash `{report['report_hash']}`",
        "",
    ]
    for i, s in enumerate(report["sections"], 1):
        lines += [
            f"## {i}. {s['title']}",
            "",
            "```json",
            json.dumps(s["content"], indent=2, default=str)[:20000],
            "```",
            "",
        ]
    return "\n".join(lines)


def to_html(report: dict[str, Any]) -> str:
    parts = [
        f"<h1>Research report: {html.escape(report['subject'])}</h1>",
        f"<p><strong>{html.escape(NOTICE)}</strong></p>",
        f"<p>report_hash <code>{report['report_hash']}</code></p>",
    ]
    for i, s in enumerate(report["sections"], 1):
        body = html.escape(json.dumps(s["content"], indent=2, default=str)[:20000])
        parts.append(f'<h2 id="{s["key"]}">{i}. {html.escape(s["title"])}</h2><pre>{body}</pre>')
    return (
        "<!DOCTYPE html><html><head><meta charset='utf-8'><title>Research report</title>"
        "</head><body>" + "".join(parts) + "</body></html>"
    )
