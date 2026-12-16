"""Resolve a test-bench strategy reference to a Phase 08 rule spec (WP5).

A strategy reference names exactly one of:

* ``spec``: a Phase 08 rule spec, validated by the existing validator;
* ``dna_id``: a Strategy DNA knowledge record with a surviving Phase 08 rule
  (loaded from the Phase 08 research store by its fingerprint);
* ``idea_candidate_id``: an Idea Lab candidate that was formalized to a
  Phase 08 rule spec. An unformalized candidate is refused with
  ``formalize_first``. The test bench never invents a strategy.
"""

from __future__ import annotations

from typing import Any

from research.discovery.strategy import StrategyError, fingerprint, validate


class StrategyRefError(ValueError):
    def __init__(self, code: str, message: str, status_code: int = 409) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


def _from_spec(spec: Any, *, origin: str = "human", name: str | None = None) -> dict[str, Any]:
    if not isinstance(spec, dict):
        raise StrategyRefError("invalid_strategy", "spec must be an object", 400)
    try:
        validate(spec)
    except StrategyError as exc:
        raise StrategyRefError("invalid_strategy", str(exc), 400) from exc
    fp = fingerprint(spec)
    return {
        "ref": {"spec": spec},
        "name": name or str(spec.get("name") or "custom rule"),
        "fingerprint": fp,
        "spec": spec,
        "ladder_version": fp,
        "origin": origin,
    }


def resolve_strategy_ref(
    ref: dict[str, Any], *, knowledge: Any = None, research: Any = None
) -> dict[str, Any]:
    if not isinstance(ref, dict):
        raise StrategyRefError("invalid_strategy", "strategy_ref must be an object", 400)
    keys = {"spec", "dna_id", "idea_candidate_id"}
    if len([k for k in keys if k in ref]) != 1 or set(ref) - keys:
        raise StrategyRefError(
            "invalid_strategy",
            "strategy_ref needs exactly one of spec, dna_id, idea_candidate_id",
            400,
        )
    if "spec" in ref:
        return _from_spec(ref["spec"])
    if "dna_id" in ref:
        dna_id = str(ref["dna_id"])
        if knowledge is None:
            raise StrategyRefError("not_configured", "the knowledge store is not configured", 503)
        rec = knowledge.get(dna_id)
        if rec is None or rec.get("kind") != "strategy_dna":
            raise StrategyRefError("strategy_not_found", f"no Strategy DNA record {dna_id}", 404)
        payload = rec.get("payload") or {}
        versions = [
            v
            for v in (payload.get("survivors") or payload.get("validated") or [])
            if isinstance(v, str)
        ]
        if not versions:
            raise StrategyRefError(
                "no_strategy",
                "this Strategy DNA record has no surviving Phase 08 rule to test",
                409,
            )
        if research is None:
            raise StrategyRefError("not_configured", "the research store is not configured", 503)
        version = versions[0]
        try:
            rule = research.strategy(version)
        except Exception as exc:
            raise StrategyRefError(
                "strategy_not_found",
                f"Phase 08 rule {version} is not stored: {type(exc).__name__}",
                404,
            ) from exc
        spec = rule.get("genome") if isinstance(rule, dict) else None
        out = _from_spec(spec, name=f"Strategy DNA {dna_id[:12]}")
        out["ref"] = {"dna_id": dna_id, "version": version}
        out["ladder_version"] = version
        out["origin"] = "system"
        out["dna_id"] = dna_id
        return out
    if "idea_candidate_id" in ref:
        cid = str(ref["idea_candidate_id"])
        if knowledge is None:
            raise StrategyRefError("not_configured", "the knowledge store is not configured", 503)
        rec = knowledge.get(cid)
        if rec is None or rec.get("kind") != "hypothesis_candidate":
            raise StrategyRefError("idea_candidate_not_found", f"no Idea Lab candidate {cid}", 404)
        children = knowledge.lineage(cid).get("children") or []
        hypotheses = [c for c in children if c.get("relation") == "derived_from"]
        formalized = None
        for h in hypotheses:
            hrec = knowledge.get(h["id"])
            if hrec is not None and hrec.get("kind") == "hypothesis":
                formalized = hrec
                break
        if formalized is None:
            raise StrategyRefError(
                "formalize_first",
                "this Idea Lab candidate is not formalized yet; formalize it to a hypothesis "
                "and a Phase 08 rule spec first",
                409,
            )
        hyp = (formalized.get("payload") or {}).get("hypothesis") or {}
        spec = None
        if isinstance(hyp, dict):
            spec = hyp.get("phase08_spec") or hyp.get("strategy_spec")
            if spec is None and isinstance(hyp.get("specification"), dict):
                spec = hyp["specification"].get("phase08_spec")
        if spec is None:
            raise StrategyRefError(
                "formalize_first",
                "this candidate is formalized to a hypothesis but has no Phase 08 rule spec "
                "to test yet; invent a Strategy DNA from it first",
                409,
            )
        out = _from_spec(spec, name=f"Idea candidate {cid[:12]}")
        out["ref"] = {"idea_candidate_id": cid, "hypothesis_record": formalized["record_id"]}
        out["origin"] = "human"
        return out
    raise StrategyRefError(
        "invalid_strategy",
        "strategy_ref needs exactly one of spec, dna_id, idea_candidate_id",
        400,
    )
