"""Idea & Hypothesis Lab service (Infinity M12).

Joins the research-side lifecycle (``research.infinity.ideas``), the
hypothesis studio, the governed council (``research.infinity.agents``) and
provider intelligence to the existing Infinity runtime (its store, dataset
metadata and holdout registry). The council runs in the Phase 10 worker as
the resumable workflow ``infinity.idea_review``; an approved proposal starts
the existing ``infinity.cycle`` workflow, whose findings still need M9.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from app.config.settings import Settings
from app.services.provider_intelligence import ProviderIntelligence
from research.infinity import ideabuilder as ib
from research.infinity.agents import Council, idea_text, prohibited_intents, safe_context
from research.infinity.graph import KnowledgeGraph
from research.infinity.holdout import HoldoutRegistry
from research.infinity.ideas import SOURCE, IdeaError, IdeaLab

LAB_KINDS = frozenset({"idea", "idea_version", "idea_decision", "idea_interpretation",
                       "hypothesis_candidate", "research_proposal", "agent_session",
                       "agent_contribution", "debate_round", "provider_execution",
                       "provider_evaluation"})


def _related(g: KnowledgeGraph, text: str, limit: int) -> list[dict[str, Any]]:
    """Research records near the idea's words; the lab's own records are not findings."""
    return [r for r in g.search(text, limit=limit * 3) if r["kind"] not in LAB_KINDS][:limit]


class IdeaService:
    def __init__(self, rt: Any, settings: Settings, governor: Any = None) -> None:
        self.rt = rt
        self.settings = settings
        self.governor = governor
        self.lab = IdeaLab(rt.store)
        self.studio = ib.HypothesisStudio(rt.store)
        self.providers = ProviderIntelligence(settings, rt.store)

    # ------------------------------------------------------------- data
    def datasets(self) -> list[dict[str, Any]]:
        return [d for d in self.rt.datasets.list() if d.get("accepted", True)]

    def dataset_index(self) -> dict[str, dict[str, Any]]:
        return {f"{d['dataset_id']}@{d['version']}": d for d in self.datasets()}

    def holdouts(self) -> list[dict[str, Any]]:
        out = []
        for h in HoldoutRegistry(self.rt.store).list():
            out.append({"record_id": h["record_id"], "instrument": h["instrument"],
                        "timeframe": h["timeframe"], "status": h["status"],
                        "budget_left": h["budget_left"]})
        return out

    def _others(self) -> list[str]:
        return sorted({str(d["instrument"]) for d in self.datasets() if d.get("instrument")})

    # ------------------------------------------------------------ detail
    def detail(self, idea_id: str) -> dict[str, Any]:
        idea = self.lab.get(idea_id)
        recs = self.lab.records(idea_id)

        def of(kind: str) -> list[dict[str, Any]]:
            return [r for r in recs if r["kind"] == kind]

        g = KnowledgeGraph(self.rt.store)
        text = f"{idea['title']} {idea['fields'].get('description', '')}"
        near = _related(g, text, 12)
        similar = []
        for other in self.lab.list(limit=200):
            if other["idea_id"] == idea_id:
                continue
            a, b = set(ib._words(idea["title"])), set(ib._words(other["title"]))
            j = len(a & b) / max(1, len(a | b))
            if j >= 0.5:
                similar.append({**other, "similarity": round(j, 3),
                                "duplicate_suspected": j >= 0.85})
        sessions = []
        for s in of("agent_session"):
            full = self.council().session(s["payload"]["session_id"], idea_id)
            if full:
                sessions.append({k: full[k] for k in ("session_id", "idea_version", "progress",
                                                     "use_providers", "synthesis")})
        return {
            "idea": idea,
            "interpretations": [{"record_id": r["record_id"], **r["payload"]}
                                for r in of("idea_interpretation")],
            "candidates": [{"record_id": r["record_id"], "version": r["payload"]["version"],
                            **r["payload"]["candidate"]} for r in of("hypothesis_candidate")],
            "hypotheses": [{"record_id": r["record_id"], **r["payload"]["hypothesis"]}
                           for r in of("hypothesis")],
            "proposals": [self._proposal_view(r, idea) for r in of("research_proposal")],
            "sessions": sessions,
            "related_findings": [{k: r.get(k) for k in ("record_id", "kind", "title",
                                                       "evidence_grade")} for r in near],
            "similar_ideas": similar,
            "contradictions": [{"record_id": r["record_id"], "title": r["title"]}
                               for r in g.contradictions(limit=50)
                               if set(ib._words(r["title"])) & set(ib._words(idea["title"]))],
            "history": self.lab.history(idea_id),
        }

    def _proposal_view(self, r: dict[str, Any], idea: dict[str, Any]) -> dict[str, Any]:
        decisions = [d for d in idea["decisions"] if d.get("proposal_id") == r["record_id"]]
        status = r["payload"]["proposal"]["status"]
        run = None
        for d in decisions:
            if d["action"] == "approve_proposal":
                status, run = "approved", d.get("workflow_run_id")
            elif d["action"] == "reject_proposal":
                status = "rejected"
        return {**r["payload"]["proposal"], "record_id": r["record_id"],
                "created_at": r["created_at"], "status": status, "workflow_run_id": run,
                "decisions": decisions, "proposed_status": r["payload"]["proposal"]["status"]}

    # ---------------------------------------------------------- analysis
    def interpret(self, idea_id: str, actor: str) -> dict[str, Any]:
        idea = self.lab.get(idea_id)
        it = ib.interpret(idea["fields"], datasets=self.datasets(),
                          other_instruments=self._others())
        rec = self.studio.add_interpretation(idea, it, by="agent:infinity.idea_analyst")
        return {"record_id": rec["record_id"], "interpretation": it, "requested_by": actor}

    def propose_hypotheses(self, idea_id: str, actor: str) -> dict[str, Any]:
        idea = self.lab.get(idea_id)
        if idea["status"] in ("rejected", "archived"):
            raise IdeaError(f"the idea is {idea['status']}", "idea_state")
        it = ib.interpret(idea["fields"], datasets=self.datasets(),
                          other_instruments=self._others())
        irec = self.studio.add_interpretation(idea, it, by="agent:infinity.idea_analyst")
        cands = self.studio.add_candidates(idea, ib.candidates(idea["fields"], it),
                                           irec["record_id"])
        return {"interpretation": it, "candidates": cands, "requested_by": actor}

    def formalize(self, idea_id: str, candidate_record: str, answers: dict[str, str],
                  datasets: list[str], actor: str) -> dict[str, Any]:
        idea = self.lab.get(idea_id)
        rec = self.rt.store.get(candidate_record)
        if rec is None or rec["kind"] != "hypothesis_candidate" or \
                rec["payload"]["idea_id"] != idea_id:
            raise IdeaError("unknown candidate for this idea", "candidate_not_found")
        if rec["payload"]["version"] != idea["version"]:
            raise IdeaError("the candidate was made for an older idea version; propose "
                            "hypotheses again", "version_conflict")
        index = self.dataset_index()
        unknown = [d for d in datasets if d not in index]
        if unknown:
            raise IdeaError(f"datasets not stored or not accepted: {unknown}", "invalid_idea")
        h = ib.formalize(idea, rec["payload"]["candidate"], answers, datasets=datasets,
                         actor=actor)
        hrec = self.studio.store_hypothesis(idea, candidate_record, h)
        return {"record_id": hrec["record_id"], "hypothesis": hrec["payload"]["hypothesis"]}

    def make_proposal(self, idea_id: str, hypothesis_record: str, *, cross_sources: list[str],
                      max_questions: int, actor: str) -> dict[str, Any]:
        idea = self.lab.get(idea_id)
        hits = prohibited_intents(idea_text(idea))
        if hits:
            raise IdeaError(f"the idea asks for prohibited operations {hits}; revise it",
                            "governance_block")
        h = self.rt.store.get(hypothesis_record)
        if h is None or h["kind"] != "hypothesis" or h["payload"].get("idea_id") != idea_id:
            raise IdeaError("unknown hypothesis for this idea", "hypothesis_not_found")
        index = self.dataset_index()
        missing = [c for c in cross_sources if c not in index]
        if missing:
            raise IdeaError(f"cross sources not stored: {missing}", "invalid_idea")
        if h["payload"]["hypothesis"]["specification"]["engine_kind"] == "cross_asset" and \
                not cross_sources:
            raise IdeaError("a cross-asset hypothesis needs a cross source dataset",
                            "clarification_required")
        body = ib.proposal(idea, h, dataset_rows=index, holdouts=self.holdouts(),
                           cycle_seconds=self.rt.cycle_seconds, max_questions=max_questions,
                           cross_sources=cross_sources, provider_cost_usd=None)
        rec = self.studio.store_proposal(idea, hypothesis_record, body)
        return {"record_id": rec["record_id"], **body, "created_by": actor}

    def proposal(self, proposal_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
        r = self.rt.store.get(proposal_id)
        if r is None or r["kind"] != "research_proposal":
            raise IdeaError(f"no proposal {proposal_id}", "proposal_not_found")
        idea = self.lab.get(r["payload"]["idea_id"])
        return r, idea

    def proposals(self, limit: int = 100) -> list[dict[str, Any]]:
        out = []
        for r in self.rt.store.records(kind="research_proposal", limit=500):
            if r["source"] != SOURCE:
                continue
            idea = self.lab.get(r["payload"]["idea_id"])
            v = self._proposal_view(r, idea)
            out.append({"record_id": v["record_id"], "idea_id": idea["idea_id"],
                        "idea_title": idea["title"], "status": v["status"],
                        "research_question": v["research_question"],
                        "workflow_run_id": v["workflow_run_id"], "created_at": v["created_at"]})
            if len(out) >= limit:
                break
        return out

    def proposal_hash(self, r: dict[str, Any]) -> str:
        return hashlib.sha256(json.dumps(r["payload"]["proposal"], sort_keys=True)
                              .encode()).hexdigest()[:16]

    # ------------------------------------------------------------ council
    def council(self) -> Council:
        return Council(self.rt.store, self.governor)

    def participants(self, wanted: list[dict[str, str]]) -> list[dict[str, Any]]:
        return [{"provider": p.provider, "model": p.model, "configured": p.configured}
                for p in self.providers.participants(wanted)]

    def open_review(self, idea_id: str, *, actor: str, participants: list[dict[str, str]],
                    use_providers: bool) -> dict[str, Any]:
        idea = self.lab.get(idea_id)
        if idea["status"] in ("archived",):
            raise IdeaError("an archived idea is not reviewed", "idea_state")
        parts = self.participants(participants) if use_providers else []
        sid = "cs_" + hashlib.sha256(json.dumps(
            [idea_id, idea["version"], parts, use_providers], sort_keys=True).encode()
        ).hexdigest()[:20]
        self.council().open(idea, actor=actor, session_id=sid, participants=parts,
                            use_providers=use_providers,
                            max_provider_calls=self.settings.idea_review_max_provider_calls)
        return {"session_id": sid, "idea_version": idea["version"], "participants": parts}

    def context(self, idea: dict[str, Any], participants: list[dict[str, Any]]) -> dict[str, Any]:
        g = KnowledgeGraph(self.rt.store)
        text = f"{idea['title']} {idea['fields'].get('description', '')}"
        related = _related(g, text, 10)
        return safe_context(idea, datasets=self.datasets(), holdouts=self.holdouts(),
                            related=related, contradictions=g.contradictions(limit=20),
                            participants=participants)

    def review_step(self, session_id: str, idea_id: str,
                    budget_seconds: float) -> dict[str, Any]:
        council = self.council()
        sess = council.session(session_id, idea_id)
        if sess is None:
            raise IdeaError(f"no council session {session_id}", "session_not_found")
        idea = self.lab.get(idea_id)
        # The session reviews the version it was opened on.
        v = next(x for x in idea["versions"] if x["version"] == sess["idea_version"])
        pinned = {**idea, "version": v["version"], "fields": v["fields"]}
        ctx = self.context(pinned, sess["participants"])
        runner = self.providers.council_runner if sess["use_providers"] else None
        out = council.step(session_id, pinned, ctx, model_runner=runner,
                           budget_seconds=budget_seconds)
        return {**out, "session_id": session_id}

    # -------------------------------------------------------- suggestions
    def suggest(self, actor: str, limit: int) -> list[dict[str, Any]]:
        made = []
        existing = {i["title"] for i in self.lab.list(origin="ai_suggested", limit=500)}
        for s in ib.suggest_from_graph(self.rt.store, limit=limit):
            if s["fields"]["title"] in existing:
                continue
            made.append(self.lab.create(s["fields"], actor=actor, origin="ai_suggested",
                                        origin_detail=s["origin_detail"]))
        return made


IDEA_REVIEW_WORKFLOW: dict[str, Any] = {
    "id": "infinity.idea_review",
    "name": "THANOS Infinity idea review (governed council)",
    "description": "Built in (Infinity M12). Twenty-two governed roles review one idea "
    "version; every contribution is an immutable record, so a retried, paused or recovered "
    "execution continues with the next role. Agent opinions are not evidence.",
    "input_schema": {"session_id": {"type": "string"}, "idea_id": {"type": "string"}},
    "steps": [{
        "id": "run", "type": "task", "task": "infinity.idea_review.run",
        "inputs": {"session_id": "$input.session_id", "idea_id": "$input.idea_id"},
        "timeout_s": 120.0,
        "retry": {"max_attempts": 3, "retry_on": ["timeout", "database", "worker_lost"]},
    }],
    "outputs": {"result": "$steps.run.output"},
    "timeout_s": 120.0,
}
BENCHMARK_WORKFLOW: dict[str, Any] = {
    "id": "infinity.provider_benchmark",
    "name": "THANOS provider benchmark",
    "description": "Built in (Infinity M12). Runs the versioned benchmark items against the "
    "selected configured models; every answered item is a record, so the run resumes. "
    "Provider behaviour only; never scientific validation.",
    "input_schema": {"run_id": {"type": "string"}, "models": {"type": "array"},
                     "version": {"type": "string"}},
    "steps": [{
        "id": "run", "type": "task", "task": "infinity.provider_benchmark.run",
        "inputs": {"run_id": "$input.run_id", "models": "$input.models",
                   "version": "$input.version"},
        "timeout_s": 120.0,
        "retry": {"max_attempts": 3, "retry_on": ["timeout", "database", "worker_lost"]},
    }],
    "outputs": {"result": "$steps.run.output"},
    "timeout_s": 120.0,
}
