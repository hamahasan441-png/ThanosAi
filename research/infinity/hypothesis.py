"""Hypotheses, evidence levels, discovery classifications and prioritization.

A hypothesis is not stored until every one of the eighteen required fields
is present (``REQUIRED``). Questions are generated from the data the platform
actually holds (``generate_questions``); they are prioritised with explicit,
recorded factors and selected under a hard budget, so generation cannot run
away.

Evidence levels: the directive defines LEVEL 0 (untested idea), LEVEL 1
(formalized hypothesis) and LEVEL 2 (initial experiment); its text was cut
off after level 2. Higher levels are not invented here. What a candidate
achieved beyond an initial experiment is expressed with the discovery
classifications of section 2, which are recorded together with the level.

Bayesian updating uses the Sellke-Bayarri-Berger bound: a p-value p < 1/e
can raise the odds of the alternative by at most 1 / (-e p ln p). The
posterior reported is therefore an *upper bound* on belief, never an
estimate inflated by a small p-value.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from typing import Any

EVIDENCE_LEVELS = {
    0: "untested_idea",
    1: "formalized_hypothesis",
    2: "initial_experiment",
}
LEVELS_DEFINED_UP_TO = 2  # the source directive was truncated after LEVEL 2

CLASSIFICATIONS = (
    "newly_generated",
    "syntactically_novel",
    "structurally_novel",
    "statistically_interesting",
    "reproduced",
    "independently_validated",
    "robust_under_stress",
    "economically_relevant",
    "rejected",
    "inconclusive",
)

REQUIRED = (
    "id",
    "question",
    "null_hypothesis",
    "alternative_hypothesis",
    "specification",
    "assumptions",
    "data_requirements",
    "features",
    "targets",
    "expected_effect",
    "timeframe",
    "experiment_design",
    "statistical_methods",
    "multiple_testing",
    "rejection_conditions",
    "reproducibility",
    "validation",
    "novelty",
)


class HypothesisError(ValueError):
    pass


def hypothesis_id(spec: dict[str, Any]) -> str:
    body = json.dumps(spec, sort_keys=True, default=str)
    return "hy_" + hashlib.sha256(body.encode()).hexdigest()[:20]


@dataclass
class Hypothesis:
    question: str
    null_hypothesis: str
    alternative_hypothesis: str
    specification: dict[str, Any]
    assumptions: list[str]
    data_requirements: dict[str, Any]
    features: dict[str, str]
    targets: dict[str, str]
    expected_effect: str
    timeframe: str
    experiment_design: dict[str, Any]
    statistical_methods: list[str]
    multiple_testing: dict[str, Any]
    rejection_conditions: list[str]
    reproducibility: dict[str, Any]
    validation: dict[str, Any] = field(default_factory=dict)
    novelty: dict[str, Any] = field(default_factory=dict)
    level: int = 1
    classifications: list[str] = field(default_factory=lambda: ["newly_generated"])
    id: str = ""

    def __post_init__(self) -> None:
        if not self.id:
            self.id = hypothesis_id(
                {"q": self.question, "s": self.specification, "t": self.timeframe}
            )

    def as_dict(self) -> dict[str, Any]:
        d = dict(self.__dict__)
        d["evidence_level"] = {"level": self.level, "name": EVIDENCE_LEVELS[self.level]}
        return d

    def check(self) -> None:
        d = self.__dict__
        missing = [k for k in REQUIRED if k not in d or d[k] in (None, "", [], {})]
        # validation and novelty are filled by the experiment; a level-1
        # hypothesis may leave them empty, a level-2 one may not.
        if self.level < 2:
            missing = [k for k in missing if k not in ("validation", "novelty")]
        if missing:
            raise HypothesisError(f"hypothesis is missing required fields: {missing}")
        if self.level not in EVIDENCE_LEVELS:
            raise HypothesisError(f"evidence level {self.level} is not defined")
        bad = [c for c in self.classifications if c not in CLASSIFICATIONS]
        if bad:
            raise HypothesisError(f"unknown classifications: {bad}")
        if "rejected" in self.classifications and len(self.classifications) > 2:
            # newly_generated + rejected is allowed; rejected with positive tags is not
            positive = set(self.classifications) - {"rejected", "newly_generated"}
            if positive & set(CLASSIFICATIONS[3:8]):
                raise HypothesisError("a rejected hypothesis cannot carry positive classifications")

    def record_experiment(self, validation: dict[str, Any], novelty: dict[str, Any]) -> None:
        self.validation = validation
        self.novelty = novelty
        self.level = 2
        self.check()


# ------------------------------------------------------------ Bayes bound
def bayes_factor_bound(p: float) -> float:
    """Maximum Bayes factor in favour of H1 given p (Sellke et al. 2001)."""
    if not (0 < p < 1 / math.e):
        return 1.0
    return 1.0 / (-math.e * p * math.log(p))


def posterior_upper_bound(prior: float, p_values: list[float]) -> float:
    """Upper bound on P(H1 | evidence) after independent tests."""
    prior = min(max(prior, 1e-6), 1 - 1e-6)
    odds = prior / (1 - prior)
    for p in p_values:
        if p is None or not math.isfinite(p):
            continue
        odds *= bayes_factor_bound(p)
    return odds / (1 + odds)


# ------------------------------------------------------- prioritization
FACTORS = (
    "scientific_value",
    "novelty",
    "information_gain",
    "data_availability",
    "testability",
    "uncertainty",
    "computational_cost",
    "similarity_to_past",
)
WEIGHTS = {
    "scientific_value": 1.0,
    "novelty": 1.0,
    "information_gain": 1.0,
    "data_availability": 1.0,
    "testability": 1.0,
    "uncertainty": 0.5,
    "computational_cost": -1.0,
    "similarity_to_past": -1.5,
}


def priority(factors: dict[str, float]) -> dict[str, Any]:
    """Weighted score of factors in [0, 1]; missing factors count as 0."""
    vals = {k: min(1.0, max(0.0, float(factors.get(k, 0.0)))) for k in FACTORS}
    score = sum(WEIGHTS[k] * vals[k] for k in FACTORS)
    return {"score": round(score, 6), "factors": vals, "weights": dict(WEIGHTS)}


def select(
    candidates: list[dict[str, Any]], *, budget_cost: float, max_items: int
) -> dict[str, Any]:
    """Greedy by score per unit cost under a hard cost and count budget.
    Each candidate carries ``priority`` (from ``priority``) and ``cost``."""
    ranked = sorted(
        candidates,
        key=lambda c: (-c["priority"]["score"] / max(c.get("cost", 1.0), 1e-9), c["id"]),
    )
    chosen, spent, skipped = [], 0.0, []
    for c in ranked:
        cost = float(c.get("cost", 1.0))
        if len(chosen) >= max_items or spent + cost > budget_cost:
            skipped.append({"id": c["id"], "reason": "budget"})
            continue
        if c["priority"]["factors"]["similarity_to_past"] >= 0.999:
            skipped.append({"id": c["id"], "reason": "already tested"})
            continue
        chosen.append(c)
        spent += cost
    return {"chosen": chosen, "skipped": skipped, "spent": spent, "budget": budget_cost}


# --------------------------------------------------- question generation
TEMPLATES = {
    "information": (
        "Does {feature} carry information about {target} beyond what {target}'s own "
        "recent past carries, on {instrument} {timeframe}?"
    ),
    "equation": (
        "Is there a compact, dimensionally consistent equation for {target} in terms of "
        "{variables} on {instrument} {timeframe} that beats a shifted-target null?"
    ),
    "dynamics": (
        "Can the one-step change of {target} on {instrument} {timeframe} be described "
        "by a sparse function of the current state ({variables})?"
    ),
    "cross_asset": (
        "Does the state of {source_instrument} at the close of bar t carry information about "
        "{target} on {instrument} {timeframe} beyond what {instrument}'s own state carries?"
    ),
    "regime": (
        "Does the market regime, or a relation that holds only inside one regime, carry "
        "information about {target} on {instrument} {timeframe}?"
    ),
    "anomaly": (
        "Do anomalous bars carry information about {target} on {instrument} {timeframe}?"
    ),
    "template": (
        "Does the {model} model from {discipline} ({reference}) describe {instrument} "
        "{timeframe}? Prediction: {prediction}."
    ),
    "structural_break": (
        "Does {instrument} {timeframe} show {model} ({reference})? Prediction: {prediction}."
    ),
    "transfer": (
        "Does a relation found on {source_instrument} reappear, with the same sign, "
        "on {instrument} {timeframe} without refitting its structure?"
    ),
}


def generate_questions(
    catalogue: dict[str, Any], explored: set[str], *, max_questions: int = 50
) -> list[dict[str, Any]]:
    """Open questions from what the data catalogue offers and what has not
    been explored yet. ``catalogue`` maps dataset keys to their instrument,
    timeframe, rows and variable names; ``explored`` holds the keys of
    questions already asked. Deterministic order; bounded."""
    out: list[dict[str, Any]] = []
    for key, ds in sorted(catalogue.items()):
        inst, tf = ds["instrument"], ds["timeframe"]
        variables = ", ".join(ds["variables"])
        fmt = {"variables": variables, "instrument": inst, "timeframe": tf}
        for target in ds["targets"]:
            out.append(
                {
                    "key": f"equation|{key}|{target}",
                    "kind": "equation",
                    "dataset": key,
                    "target": target,
                    "question": TEMPLATES["equation"].format(target=target, **fmt),
                }
            )
            out.append(
                {
                    "key": f"information|{key}|{target}",
                    "kind": "information",
                    "dataset": key,
                    "target": target,
                    "question": TEMPLATES["information"].format(
                        feature="each state variable", target=target, **fmt
                    ),
                }
            )
        for target in ds.get("info_targets", []):
            out.append(
                {
                    "key": f"information|{key}|{target}",
                    "kind": "information",
                    "dataset": key,
                    "target": target,
                    "question": TEMPLATES["information"].format(
                        feature="each state variable", target=target, **fmt
                    ),
                }
            )
        for target in ds.get("state_targets", []):
            out.append(
                {
                    "key": f"dynamics|{key}|{target}",
                    "kind": "dynamics",
                    "dataset": key,
                    "target": target,
                    "question": TEMPLATES["dynamics"].format(target=target, **fmt),
                }
            )
        # M10 kinds: only when the catalogue offers them.
        derived_targets = [*ds["targets"], *ds.get("info_targets", [])]
        for src in ds.get("cross_sources", []):
            for target in derived_targets:
                out.append(
                    {
                        "key": f"cross_asset|{key}|{target}|{src['label']}",
                        "kind": "cross_asset",
                        "dataset": key,
                        "target": target,
                        "cross_source": src["label"],
                        "question": TEMPLATES["cross_asset"].format(
                            target=target, source_instrument=src["instrument"], **fmt
                        ),
                    }
                )
        for kind in ("regime", "anomaly"):
            if not ds.get(kind):
                continue
            for target in derived_targets:
                out.append(
                    {
                        "key": f"{kind}|{key}|{target}",
                        "kind": kind,
                        "dataset": key,
                        "target": target,
                        "question": TEMPLATES[kind].format(target=target, **fmt),
                    }
                )
        # M14: one confirmatory question per runnable model template; M23:
        # break templates are asked under the structural_break kind.
        for tpl in ds.get("templates", []):
            kind = tpl.get("kind", "template")
            out.append(
                {
                    "key": f"{kind}|{key}|{tpl['id']}",
                    "kind": kind,
                    "dataset": key,
                    "target": tpl.get("target"),
                    "template": tpl["id"],
                    "question": TEMPLATES[kind].format(
                        model=tpl["model"], discipline=tpl["discipline"].replace("_", " "),
                        reference=tpl["reference"], prediction=tpl["prediction"], **fmt
                    ),
                }
            )
    for q in out:
        q["already_explored"] = q["key"] in explored
    return out[:max_questions]
