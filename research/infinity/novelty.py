"""Novelty and similarity of discovered relations and equations.

Three separate questions, answered separately:

* **Syntactic novelty**: has this exact canonical form been seen? Canonical
  forms sort the arguments of commutative operators and drop fitted
  constants, so ``b*a`` and ``a*b`` are the same expression.
* **Structural novelty**: has this operator skeleton been seen with any
  variables? ``a*b`` and ``c*d`` share the skeleton ``mul(v,v)``.
* **Behavioural duplication**: does the candidate's output on a reference
  sample correlate with an archived candidate's output above a threshold?
  A syntactically new expression that behaves like an old one is a
  duplicate, not a discovery.

Novelty is recorded, never treated as evidence. A novel candidate that fails
validation is still rejected.
"""

from __future__ import annotations

import hashlib
from typing import Any

import numpy as np

from research.infinity.mathlab import Tree, evaluate

COMMUTATIVE = {"add", "mul"}


def canonical(t: Tree) -> str:
    kind = t[0]
    if kind == "var":
        return f"v:{t[1]}"
    if kind == "const":
        return "c"
    args = [canonical(c) for c in t[1:]]
    if kind in COMMUTATIVE:
        args = sorted(args)
    return f"{kind}(" + ",".join(args) + ")"


def skeleton(t: Tree) -> str:
    kind = t[0]
    if kind == "var":
        return "v"
    if kind == "const":
        return "c"
    args = [skeleton(c) for c in t[1:]]
    if kind in COMMUTATIVE:
        args = sorted(args)
    return f"{kind}(" + ",".join(args) + ")"


def parse_sparse(structure: str) -> Tree:
    """A sparse-model structure ``"a*b + c/d + e"`` as a tree, for the same
    canonical comparison as GP trees."""
    terms: list[Tree] = []
    for raw in structure.split(" + "):
        raw = raw.strip()
        if "*" in raw:
            a, b = raw.split("*", 1)
            terms.append(("mul", ("var", a), ("var", b)))
        elif "/" in raw:
            a, b = raw.split("/", 1)
            terms.append(("div", ("var", a), ("var", b)))
        else:
            terms.append(("var", raw))
    tree = terms[0]
    for t in terms[1:]:
        tree = ("add", tree, t)
    return tree


def digest(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()[:24]


class NoveltyArchive:
    """In-memory archive seeded from stored records (canonical forms,
    skeletons and reference outputs)."""

    def __init__(self, threshold: float = 0.98) -> None:
        self.canonical: dict[str, str] = {}
        self.skeletons: dict[str, str] = {}
        self.outputs: dict[str, np.ndarray] = {}
        self.threshold = threshold

    def assess(
        self, candidate_id: str, tree: Tree, env: dict[str, np.ndarray] | None = None
    ) -> dict[str, Any]:
        c, s = canonical(tree), skeleton(tree)
        out: dict[str, Any] = {
            "canonical": c,
            "skeleton": s,
            "syntactically_novel": c not in self.canonical,
            "structurally_novel": s not in self.skeletons,
            "duplicate_of": self.canonical.get(c),
            "behavioural_duplicate_of": None,
            "max_behavioural_similarity": None,
        }
        if env is not None and self.outputs:
            y = evaluate(tree, env)
            best, best_id = 0.0, None
            for other_id, o in self.outputs.items():
                m = np.isfinite(y) & np.isfinite(o)
                if m.sum() < 30 or np.std(y[m]) == 0 or np.std(o[m]) == 0:
                    continue
                r = abs(float(np.corrcoef(y[m], o[m])[0, 1]))
                if r > best:
                    best, best_id = r, other_id
            out["max_behavioural_similarity"] = round(best, 6)
            if best >= self.threshold:
                out["behavioural_duplicate_of"] = best_id
        out["classifications"] = (["syntactically_novel"] if out["syntactically_novel"] else []) + (
            ["structurally_novel"] if out["structurally_novel"] else []
        )
        if out["behavioural_duplicate_of"]:
            out["classifications"] = []
        return out

    def add(self, candidate_id: str, tree: Tree, env: dict[str, np.ndarray] | None = None) -> None:
        self.canonical.setdefault(canonical(tree), candidate_id)
        self.skeletons.setdefault(skeleton(tree), candidate_id)
        if env is not None:
            try:
                self.outputs[candidate_id] = evaluate(tree, env)
            except KeyError:
                # An archived expression over variables this dataset lacks
                # still counts for syntax and structure, not for behaviour.
                pass
