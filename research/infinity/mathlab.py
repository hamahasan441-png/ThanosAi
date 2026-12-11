"""Mathematical Discovery Lab: sparse model discovery and symbolic regression.

Two searches look for a compact equation ``target = f(variables)``:

* **Sparse model discovery** (STLSQ, the sequentially thresholded least
  squares of SINDy). A library of candidate terms (each variable, pairwise
  products and ratios) is regressed on the target; small coefficients are
  removed and the rest refitted. With a target that is a forward difference,
  this is discrete-time dynamical-system identification.
* **Genetic programming** (``GP_VERSION``). Expression trees over + - * /
  log sqrt tanh exp square abs, evolved with tournament selection, subtree
  crossover and mutation, and a parsimony penalty. Each tree's output is
  linearly scaled (a + b*f) by least squares. M22 adds, after PySR (Cranmer
  2023; used as an algorithm reference, not a dependency):

  - a **Pareto front** of complexity against training loss, kept across
    generations (the best tree of each size that beats every simpler one);
  - **selection by score** ``-d log(loss) / d complexity`` on the validation
    split, among front members whose validation loss is within 1.5 times the
    best one;
  - **constant refinement** of the selected tree by damped Gauss-Newton
    (Levenberg-Marquardt) on the training split, kept only when the
    validation loss does not get worse.

Every variable carries physical dimensions (exponents of price, volume and
time). A term or tree is admissible only when every sum adds like dimensions,
log/tanh/exp take dimensionless arguments, and the result has the target's
dimensions; coefficients are dimensionless. Inadmissible models are rejected
before fitting.

Validation, on chronological splits ``train | validation | test``:

* structure selection uses train and validation only; the test split is read
  once, after selection;
* a **pipeline-level null control** repeats the whole search, with the same
  budget, on targets circularly shifted against the variables. The observed
  validation R² is ranked against the null runs (p = 1/(1+runs) when it
  beats all of them, refined by the null's Gaussian tail with 30+ runs);
* **stability**: the selected structure is refitted on four contiguous
  blocks of the training split; coefficient signs must agree;
* a fitted equation is a description of these data, not a law. Known failure
  conditions are stated with every record.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from dataclasses import dataclass, field
from typing import Any

import numpy as np

BASE_DIMENSIONS = ("price", "volume", "time")
Dim = tuple[float, float, float]
DIMENSIONLESS: Dim = (0.0, 0.0, 0.0)
EPS = 1e-12


def dim(price: float = 0, volume: float = 0, time_: float = 0) -> Dim:
    return (float(price), float(volume), float(time_))


def dim_str(d: Dim) -> str:
    parts = [f"{n}^{e:g}" for n, e in zip(BASE_DIMENSIONS, d, strict=True) if e]
    return "·".join(parts) or "1"


def _add(a: Dim, b: Dim) -> Dim:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _sub(a: Dim, b: Dim) -> Dim:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


@dataclass(frozen=True)
class Variable:
    name: str
    values: np.ndarray
    dimension: Dim
    definition: str


# ---------------------------------------------------------------- splits
def splits(n: int, train: float = 0.6, validation: float = 0.2) -> tuple[slice, slice, slice]:
    a, b = int(n * train), int(n * (train + validation))
    return slice(0, a), slice(a, b), slice(b, n)


def r2(y: np.ndarray, pred: np.ndarray, baseline: float) -> float:
    """R² against a fixed baseline (the training mean), so it can be negative."""
    m = np.isfinite(y) & np.isfinite(pred)
    if m.sum() < 10:
        return float("nan")
    ss_res = float(((y[m] - pred[m]) ** 2).sum())
    ss_tot = float(((y[m] - baseline) ** 2).sum())
    return 1.0 - ss_res / ss_tot if ss_tot > 0 else float("nan")


# ------------------------------------------------------- sparse discovery
@dataclass
class Term:
    name: str
    values: np.ndarray
    dimension: Dim
    complexity: int


def library(variables: list[Variable], target_dim: Dim, *, max_terms: int = 60) -> list[Term]:
    """Candidate terms whose dimension equals the target's."""
    terms: list[Term] = []
    for v in variables:
        terms.append(Term(v.name, v.values, v.dimension, 1))
    for i, a in enumerate(variables):
        for b in variables[i:]:
            terms.append(
                Term(f"{a.name}*{b.name}", a.values * b.values, _add(a.dimension, b.dimension), 3)
            )
            if a.name != b.name:
                with np.errstate(divide="ignore", invalid="ignore"):
                    terms.append(
                        Term(
                            f"{a.name}/{b.name}",
                            np.where(np.abs(b.values) > EPS, a.values / b.values, np.nan),
                            _sub(a.dimension, b.dimension),
                            3,
                        )
                    )
    ok = [t for t in terms if t.dimension == target_dim and np.isfinite(t.values).mean() > 0.95]
    return ok[:max_terms]


def stlsq(x: np.ndarray, y: np.ndarray, threshold: float, *, iterations: int = 10) -> np.ndarray:
    """Sequentially thresholded least squares on standardized columns."""
    coef = np.linalg.lstsq(x, y, rcond=None)[0]
    for _ in range(iterations):
        small = np.abs(coef) < threshold
        if small.all():
            return np.zeros_like(coef)
        coef[small] = 0.0
        big = ~small
        coef[big] = np.linalg.lstsq(x[:, big], y, rcond=None)[0]
    return coef


def _finite_rows(*arrays: np.ndarray) -> np.ndarray:
    m = np.ones(arrays[0].shape[0], dtype=bool)
    for a in arrays:
        m &= np.isfinite(a) if a.ndim == 1 else np.isfinite(a).all(axis=1)
    return m


def sparse_search(
    terms: list[Term], y: np.ndarray, tr: slice, va: slice, *, thresholds: int = 12
) -> dict[str, Any] | None:
    """Pick the sparsest model within one standard error of the best
    validation error. Returns the chosen support and coefficients in
    original units, or None when nothing is admissible."""
    if not terms:
        return None
    raw = np.column_stack([t.values for t in terms])
    m_tr = _finite_rows(raw[tr], y[tr])
    m_va = _finite_rows(raw[va], y[va])
    if m_tr.sum() < 50 or m_va.sum() < 20:
        return None
    xt, yt = raw[tr][m_tr], y[tr][m_tr]
    mu, sd = xt.mean(axis=0), xt.std(axis=0)
    sd[sd < EPS] = 1.0
    ym = float(yt.mean())
    z = (xt - mu) / sd
    zv = (raw[va][m_va] - mu) / sd
    yv = y[va][m_va]
    full = np.abs(np.linalg.lstsq(z, yt - ym, rcond=None)[0])
    grid = np.unique(np.quantile(full, np.linspace(0.0, 0.95, thresholds)))
    cands = []
    for th in grid:
        c = stlsq(z, yt - ym, float(th))
        if not np.any(c):
            continue
        resid = yv - (ym + zv @ c)
        cands.append((float(np.mean(resid**2)), float(np.std(resid**2) / math.sqrt(len(resid))), c))
    if not cands:
        return None
    best = min(cands, key=lambda r: r[0])
    within = [r for r in cands if r[0] <= best[0] + best[1]]
    mse, _, c = min(within, key=lambda r: (int(np.count_nonzero(r[2])), r[0]))
    support = np.flatnonzero(c)
    coef = c[support] / sd[support]
    intercept = ym - float((c[support] * mu[support] / sd[support]).sum())
    return {
        "support": [int(i) for i in support],
        "coefficients": [float(v) for v in coef],
        "intercept": float(intercept),
        "validation_mse": mse,
    }


def _predict_terms(terms: list[Term], fit: dict[str, Any]) -> np.ndarray:
    out = np.full(terms[0].values.shape[0], fit["intercept"], dtype=np.float64)
    for i, c in zip(fit["support"], fit["coefficients"], strict=True):
        out = out + c * terms[i].values
    return out


def _sparse_formula(terms: list[Term], fit: dict[str, Any], target: str) -> str:
    parts = [f"{fit['intercept']:.6g}"]
    for i, c in zip(fit["support"], fit["coefficients"], strict=True):
        parts.append(f"{c:+.6g}*{terms[i].name}")
    return f"{target} = " + " ".join(parts)


# ------------------------------------------------------ genetic programming
GP_VERSION = "infinity-gp-2"
BINARY = ("add", "sub", "mul", "div")
UNARY = ("log", "sqrt", "tanh", "neg", "exp", "square", "abs")
EXP_CLIP = 50.0
Tree = tuple


def _rand_tree(rng: np.random.Generator, names: list[str], depth: int) -> Tree:
    if depth <= 0 or rng.random() < 0.3:
        if rng.random() < 0.15:
            return ("const", float(np.round(rng.uniform(-2, 2), 3)))
        return ("var", names[int(rng.integers(len(names)))])
    if rng.random() < 0.25:
        return (UNARY[int(rng.integers(len(UNARY)))], _rand_tree(rng, names, depth - 1))
    op = BINARY[int(rng.integers(len(BINARY)))]
    return (op, _rand_tree(rng, names, depth - 1), _rand_tree(rng, names, depth - 1))


def tree_dim(t: Tree, dims: dict[str, Dim]) -> Dim | None:
    """Dimension of a tree, or None when it is dimensionally inconsistent."""
    kind = t[0]
    if kind == "var":
        return dims[t[1]]
    if kind == "const":
        return DIMENSIONLESS
    if kind in UNARY:
        d = tree_dim(t[1], dims)
        if d is None:
            return None
        if kind in ("log", "tanh", "exp"):
            return DIMENSIONLESS if d == DIMENSIONLESS else None
        if kind == "sqrt":
            return (d[0] / 2, d[1] / 2, d[2] / 2)
        if kind == "square":
            return _add(d, d)
        return d
    a, b = tree_dim(t[1], dims), tree_dim(t[2], dims)
    if a is None or b is None:
        return None
    if kind in ("add", "sub"):
        return a if a == b else None
    return _add(a, b) if kind == "mul" else _sub(a, b)


def evaluate(t: Tree, env: dict[str, np.ndarray]) -> np.ndarray:
    kind = t[0]
    if kind == "var":
        return env[t[1]]
    if kind == "const":
        n = next(iter(env.values())).shape[0]
        return np.full(n, t[1], dtype=np.float64)
    with np.errstate(all="ignore"):
        if kind in UNARY:
            x = evaluate(t[1], env)
            if kind == "log":
                return np.log(np.abs(x) + EPS)
            if kind == "sqrt":
                return np.sqrt(np.abs(x))
            if kind == "tanh":
                return np.tanh(x)
            if kind == "exp":
                return np.exp(np.clip(x, -EXP_CLIP, EXP_CLIP))
            if kind == "square":
                return x * x
            if kind == "abs":
                return np.abs(x)
            return -x
        a, b = evaluate(t[1], env), evaluate(t[2], env)
        if kind == "add":
            return a + b
        if kind == "sub":
            return a - b
        if kind == "mul":
            return a * b
        return np.where(np.abs(b) > EPS, a / np.where(np.abs(b) > EPS, b, 1.0), np.nan)


def size(t: Tree) -> int:
    return 1 if t[0] in ("var", "const") else 1 + sum(size(c) for c in t[1:])


def depth(t: Tree) -> int:
    return 0 if t[0] in ("var", "const") else 1 + max(depth(c) for c in t[1:])


def to_str(t: Tree) -> str:
    kind = t[0]
    if kind == "var":
        return str(t[1])
    if kind == "const":
        return f"{t[1]:g}"
    if kind in UNARY:
        return f"-({to_str(t[1])})" if kind == "neg" else f"{kind}({to_str(t[1])})"
    sym = {"add": "+", "sub": "-", "mul": "*", "div": "/"}[kind]
    return f"({to_str(t[1])} {sym} {to_str(t[2])})"


def _subtrees(t: Tree, path: tuple[int, ...] = ()) -> list[tuple[int, ...]]:
    out = [path]
    if t[0] not in ("var", "const"):
        for i, c in enumerate(t[1:], start=1):
            out.extend(_subtrees(c, (*path, i)))
    return out


def _get(t: Tree, path: tuple[int, ...]) -> Tree:
    for i in path:
        t = t[i]
    return t


def _put(t: Tree, path: tuple[int, ...], new: Tree) -> Tree:
    if not path:
        return new
    i = path[0]
    return (*t[:i], _put(t[i], path[1:], new), *t[i + 1 :])


def _scaled_fit(f: np.ndarray, y: np.ndarray) -> tuple[float, float, float] | None:
    m = np.isfinite(f) & np.isfinite(y)
    if m.sum() < 50:
        return None
    fv, yv = f[m], y[m]
    var = float(fv.var())
    if var < EPS:
        return None
    b = float(((fv - fv.mean()) * (yv - yv.mean())).mean() / var)
    a = float(yv.mean() - b * fv.mean())
    mse = float(np.mean((yv - a - b * fv) ** 2))
    return a, b, mse


@dataclass
class GPConfig:
    population: int = 120
    generations: int = 20
    max_depth: int = 4
    parsimony: float = 0.002
    tournament: int = 3
    seed: int = 0
    max_seconds: float = 20.0
    optimize_share: float = 0.1
    optimize_iterations: int = 5


def gp_search(
    variables: list[Variable], y: np.ndarray, target_dim: Dim, tr: slice, va: slice, cfg: GPConfig
) -> dict[str, Any] | None:
    rng = np.random.default_rng(cfg.seed)
    names = [v.name for v in variables]
    dims = {v.name: v.dimension for v in variables}
    env_tr = {v.name: v.values[tr] for v in variables}
    env_va = {v.name: v.values[va] for v in variables}
    ytr, yva = y[tr], y[va]
    yvar = float(np.nanvar(ytr)) or 1.0
    cache: dict[str, tuple[float, Any]] = {}
    hall: dict[int, tuple[float, Tree]] = {}
    rejected_dims = 0
    started = time.monotonic()

    def fitness(t: Tree) -> tuple[float, Any]:
        nonlocal rejected_dims
        key = to_str(t)
        if key in cache:
            return cache[key]
        if depth(t) > cfg.max_depth or tree_dim(t, dims) != target_dim:
            rejected_dims += tree_dim(t, dims) != target_dim
            cache[key] = (math.inf, None)
            return cache[key]
        fit = _scaled_fit(evaluate(t, env_tr), ytr)
        if fit is None:
            cache[key] = (math.inf, None)
            return cache[key]
        loss = fit[2] / yvar
        score = loss + cfg.parsimony * size(t)
        cache[key] = (score, fit)
        # Hall of fame by complexity: the lowest training loss of each size.
        c = size(t)
        if c not in hall or loss < hall[c][0]:
            hall[c] = (loss, t)
        return cache[key]

    pop = [_rand_tree(rng, names, cfg.max_depth) for _ in range(cfg.population)]
    # Seed with each admissible single variable so the search starts from
    # the simplest models rather than from noise.
    pop[: len(names)] = [("var", n) for n in names]
    for _ in range(cfg.generations):
        if time.monotonic() - started > cfg.max_seconds:
            break
        # Constant optimisation during the search (as in PySR): a random share
        # of the members with constants is refitted on the training split.
        for i, t in enumerate(pop):
            if rng.random() < cfg.optimize_share and _constant_paths(t):
                lm = _lm(t, env_tr, ytr, cfg.optimize_iterations)
                if lm is not None and lm["sse"] < lm["sse0"]:
                    pop[i] = lm["tree"]
        scored = sorted(((fitness(t)[0], i) for i, t in enumerate(pop)))
        elite = [pop[i] for _, i in scored[: max(2, cfg.population // 20)]]
        nxt = list(elite)
        while len(nxt) < cfg.population:

            def pick() -> Tree:
                idx = rng.integers(len(pop), size=cfg.tournament)
                return min((pop[int(i)] for i in idx), key=lambda t: fitness(t)[0])

            a = pick()
            r = rng.random()
            if r < 0.6:
                b = pick()
                pa = _subtrees(a)[int(rng.integers(len(_subtrees(a))))]
                pb = _subtrees(b)[int(rng.integers(len(_subtrees(b))))]
                child = _put(a, pa, _get(b, pb))
            elif r < 0.8:
                pa = _subtrees(a)[int(rng.integers(len(_subtrees(a))))]
                child = _put(a, pa, _rand_tree(rng, names, 2))
            elif r < 0.9 and (cp := _constant_paths(a)):
                # Constant perturbation (as in PySR): scale or shift one constant.
                p = cp[int(rng.integers(len(cp)))]
                v = float(_get(a, p)[1])
                v = v * math.exp(rng.normal(0.0, 0.5)) if rng.random() < 0.5 \
                    else v + rng.normal(0.0, 1.0)
                child = _put(a, p, ("const", float(np.round(v, 4))))
            else:
                child = a
            nxt.append(child if depth(child) <= cfg.max_depth else a)
        pop = nxt
    for t in pop:
        fitness(t)
    # Every front member gets its constants refined (as PySR optimises the
    # constants of its candidates); the front is then rebuilt on the refined
    # training losses.
    refined_hall: dict[int, tuple[float, Tree]] = {}
    fits: dict[str, tuple[float, float, dict[str, Any] | None]] = {}
    for c, loss, t in pareto_front(hall):
        _, fit = fitness(t)
        a, b = fit[0], fit[1]
        ref = refine_constants(t, env_tr, ytr, env_va, yva)
        if ref is not None and ref["accepted"]:
            t, a, b = ref["tree"], ref["a"], ref["b"]
            loss = ref["train_loss_after"] / yvar
        refined_hall[c] = (loss, t)
        fits[to_str(t)] = (a, b, None if ref is None else {
            k: v for k, v in ref.items() if k not in ("tree", "a", "b", "train_loss_after")})
    front = pareto_front(refined_hall)
    if not front:
        return None
    rows = []
    for c, loss, t in front:
        a, b, ref = fits[to_str(t)]
        rows.append({"complexity": c, "tree": t, "a": a, "b": b, "train_loss": loss,
                     "validation_mse": _mse(a + b * evaluate(t, env_va), yva),
                     "refinement": ref})
    pick = select_by_score(rows, yvar)
    if pick is None:
        return None
    best = dict(rows[pick])
    best["train_score"] = best["train_loss"] + cfg.parsimony * best["complexity"]
    best["pareto_front"] = [
        {"complexity": r["complexity"], "structure": to_str(r["tree"]),
         "train_loss": r["train_loss"], "validation_loss": r["validation_loss"],
         "score": r["score"], "constants_refined": bool(r["refinement"]
                                                        and r["refinement"]["accepted"]),
         "selected": i == pick}
        for i, r in enumerate(rows)
    ]
    best["evaluated"] = len(cache)
    best["rejected_dimension"] = rejected_dims
    return best


def _mse(pred: np.ndarray, y: np.ndarray) -> float:
    m = np.isfinite(pred) & np.isfinite(y)
    if m.sum() < 20:
        return math.inf
    return float(np.mean((y[m] - pred[m]) ** 2))


# A loss that falls by less than this share is the same loss: floating-point
# noise must not add a front member or accept a constant refinement. (CP-035
# real run: an additive constant inside a + b*f is not identifiable, and
# Levenberg-Marquardt moved it from -0.502 to -1988.9 for a 1e-14 "gain".)
MIN_RELATIVE_GAIN = 1e-6


def pareto_front(hall: dict[int, tuple[float, Tree]]) -> list[tuple[int, float, Tree]]:
    """The members of the hall of fame that beat every simpler member by more
    than ``MIN_RELATIVE_GAIN``: the complexity/loss Pareto front, in order of
    complexity."""
    out: list[tuple[int, float, Tree]] = []
    for c in sorted(hall):
        loss, t = hall[c]
        if np.isfinite(loss) and (not out or loss < out[-1][1] * (1 - MIN_RELATIVE_GAIN)):
            out.append((c, loss, t))
    return out


def select_by_score(rows: list[dict[str, Any]], scale: float, tolerance: float = 1.5
                    ) -> int | None:
    """PySR's "best" rule on the validation split. Each front member's score is
    ``-d log(loss) / d complexity`` against the previous member (0 for the
    first); among members whose validation loss is within ``tolerance`` times
    the lowest, the highest score wins (ties: the simpler one). Adds
    ``validation_loss`` and ``score`` to every row."""
    prev = None
    for r in rows:
        r["validation_loss"] = r["validation_mse"] / scale if np.isfinite(
            r["validation_mse"]) else math.inf
        if prev is None or not (np.isfinite(r["validation_loss"])
                                and np.isfinite(prev["validation_loss"])
                                and r["validation_loss"] > 0 and prev["validation_loss"] > 0):
            r["score"] = 0.0
        else:
            r["score"] = float(-(math.log(r["validation_loss"]) - math.log(
                prev["validation_loss"])) / (r["complexity"] - prev["complexity"]))
        prev = r
    finite = [r["validation_loss"] for r in rows if np.isfinite(r["validation_loss"])]
    if not finite:
        return None
    limit = tolerance * min(finite)
    ok = [i for i, r in enumerate(rows) if r["validation_loss"] <= limit]
    return max(ok, key=lambda i: (rows[i]["score"], -rows[i]["complexity"]))


def _constant_paths(t: Tree) -> list[tuple[int, ...]]:
    return [p for p in _subtrees(t) if _get(t, p)[0] == "const"]


def _with_constants(t: Tree, paths: list[tuple[int, ...]], theta: np.ndarray) -> Tree:
    for p, v in zip(paths, theta, strict=True):
        t = _put(t, p, ("const", float(v)))
    return t


def _lm(t: Tree, env: dict[str, np.ndarray], y_all: np.ndarray, iterations: int
        ) -> dict[str, Any] | None:
    """Levenberg-Marquardt on the constants of ``t`` with the scaling a + b*f
    refitted at every step. None when there is nothing to fit."""
    paths = _constant_paths(t)
    if not paths:
        return None
    theta0 = np.array([_get(t, p)[1] for p in paths], dtype=np.float64)
    f0 = evaluate(t, env)
    rows = np.isfinite(f0) & np.isfinite(y_all)
    if rows.sum() < 50:
        return None
    y = y_all[rows]

    def residual(theta: np.ndarray) -> np.ndarray | None:
        f = evaluate(_with_constants(t, paths, theta), env)[rows]
        if not np.all(np.isfinite(f)) or float(f.var()) < EPS:
            return None
        b = float(((f - f.mean()) * (y - y.mean())).mean() / f.var())
        return y - (float(y.mean()) - b * float(f.mean())) - b * f

    r = residual(theta0)
    if r is None:
        return None
    theta, sse0 = theta0.copy(), float(r @ r)
    sse, lam, steps = sse0, 1e-3, 0
    for _ in range(iterations):
        jac = np.empty((r.size, theta.size))
        for j in range(theta.size):
            h = 1e-6 * max(1.0, abs(theta[j]))
            tj = theta.copy()
            tj[j] += h
            rj = residual(tj)
            if rj is None:
                return None
            jac[:, j] = (rj - r) / h
        g = jac.T @ jac
        improved = False
        for _ in range(8):
            try:
                step = np.linalg.solve(g + lam * np.diag(np.diag(g) + 1e-12), -(jac.T @ r))
            except np.linalg.LinAlgError:
                lam *= 10.0
                continue
            cand = theta + step
            rc = residual(cand)
            if rc is not None and float(rc @ rc) < sse:
                theta, r, improved = cand, rc, True
                lam = max(lam / 3.0, 1e-12)
                break
            lam *= 4.0
        if not improved:
            break
        steps += 1
        new = float(r @ r)
        done = sse - new <= 1e-12 * max(sse, EPS)
        sse = new
        if done:
            break
    return {"tree": _with_constants(t, paths, theta), "theta0": theta0, "theta": theta,
            "sse0": sse0, "sse": sse, "steps": steps}


def refine_constants(
    t: Tree,
    env_tr: dict[str, np.ndarray],
    ytr: np.ndarray,
    env_va: dict[str, np.ndarray],
    yva: np.ndarray,
    *,
    iterations: int = 30,
) -> dict[str, Any] | None:
    """Damped Gauss-Newton (Levenberg-Marquardt) on the tree's constants, with
    the linear scaling a + b*f refitted at every step, on the training split
    only. Kept when the training loss falls by more than
    ``MIN_RELATIVE_GAIN`` and the validation loss does not get worse. None
    when the tree has no constant."""
    lm = _lm(t, env_tr, ytr, iterations)
    if lm is None:
        return None
    refined = lm["tree"]
    fit0, fit1 = _scaled_fit(evaluate(t, env_tr), ytr), _scaled_fit(
        evaluate(refined, env_tr), ytr)
    if fit0 is None or fit1 is None:
        return None
    va0 = _mse(fit0[0] + fit0[1] * evaluate(t, env_va), yva)
    va1 = _mse(fit1[0] + fit1[1] * evaluate(refined, env_va), yva)
    accepted = bool(np.isfinite(va1) and va1 <= va0
                    and fit1[2] < fit0[2] * (1 - MIN_RELATIVE_GAIN))
    return {
        "method": "levenberg_marquardt",
        "min_relative_gain": MIN_RELATIVE_GAIN,
        "constants_before": [float(v) for v in lm["theta0"]],
        "constants_after": [float(v) for v in lm["theta"]],
        "iterations": lm["steps"],
        "train_mse_before": fit0[2],
        "train_mse_after": fit1[2],
        "validation_mse_before": va0,
        "validation_mse_after": va1,
        "accepted": accepted,
        "train_loss_after": fit1[2] if accepted else fit0[2],
        "tree": refined if accepted else t,
        "a": fit1[0] if accepted else fit0[0],
        "b": fit1[1] if accepted else fit0[1],
        "validation_mse": va1 if accepted else va0,
    }


# ------------------------------------------------------------- validation
def null_p(observed: float, null: list[float]) -> float:
    """Permutation p-value. When no null run reaches the observed value and
    there are at least 30 finite runs, the floor 1/(1+runs) is refined with
    the Gaussian tail of the null (never below 1e-6, never above the floor)."""
    exceed = sum(v >= observed for v in null)
    p = (1 + exceed) / (1 + len(null))
    finite = np.array([v for v in null if np.isfinite(v)], dtype=np.float64)
    if exceed == 0 and finite.size >= 30 and finite.std() > 0 and np.isfinite(observed):
        z = (observed - float(finite.mean())) / float(finite.std())
        p = min(p, max(1e-6, 0.5 * math.erfc(z / math.sqrt(2.0))))
    return p


@dataclass
class Equation:
    method: str
    formula: str
    target: str
    target_dimension: str
    variables: dict[str, dict[str, str]]
    complexity: int
    errors: dict[str, float]
    null_control: dict[str, Any]
    stability: dict[str, Any]
    fitting_data: dict[str, Any]
    assumptions: list[str]
    failure_conditions: list[str]
    status: str
    reasons: list[str] = field(default_factory=list)
    structure: str = ""

    def as_dict(self) -> dict[str, Any]:
        d = dict(self.__dict__)
        d["fingerprint"] = fingerprint(self)
        return d


def fingerprint(eq: Equation) -> str:
    body = json.dumps(
        {"m": eq.method, "f": eq.formula, "e": eq.errors, "d": eq.fitting_data},
        sort_keys=True,
        default=str,
    )
    return hashlib.sha256(body.encode()).hexdigest()


def _stability(design: np.ndarray, y: np.ndarray, tr: slice, blocks: int = 4) -> dict[str, Any]:
    idx = np.arange(tr.start or 0, tr.stop)
    signs, coefs = [], []
    for part in np.array_split(idx, blocks):
        x, yy = design[part], y[part]
        m = _finite_rows(x, yy)
        if m.sum() < 30:
            continue
        c = np.linalg.lstsq(np.column_stack([np.ones(m.sum()), x[m]]), yy[m], rcond=None)[0][1:]
        coefs.append(c)
        signs.append(np.sign(c))
    if len(signs) < 2:
        return {"blocks": len(signs), "sign_agreement": float("nan")}
    s = np.array(signs)
    agree = float(np.mean(np.all(s == s[0], axis=0)))
    c = np.array(coefs)
    return {
        "blocks": len(signs),
        "sign_agreement": agree,
        "coefficient_cv": [
            float(np.std(c[:, j]) / (abs(np.mean(c[:, j])) + EPS)) for j in range(c.shape[1])
        ],
    }


def discover(
    variables: list[Variable],
    target: Variable,
    *,
    method: str = "sparse",
    null_runs: int = 19,
    alpha: float = 0.05,
    gp: GPConfig | None = None,
    min_sign_agreement: float = 1.0,
    seed: int = 0,
) -> dict[str, Any]:
    """Run one search, its null control and its checks. Returns the equation
    (status ``rejected``, ``inconclusive`` or ``statistically_interesting``)
    or a rejection with reasons when no admissible model exists."""
    if method not in ("sparse", "gp"):
        raise ValueError("method must be sparse or gp")
    y = target.values
    n = y.shape[0]
    tr, va, te = splits(n)
    gp = gp or GPConfig(seed=seed)
    started = time.monotonic()

    def run(yy: np.ndarray) -> tuple[Any, float]:
        mean_only = r2(
            yy[va], np.full(va.stop - va.start, np.nanmean(yy[tr])), float(np.nanmean(yy[tr]))
        )
        if method == "sparse":
            terms = library(variables, target.dimension)
            fit = sparse_search(terms, yy, tr, va)
            if fit is None:
                # Selecting nothing is the mean model, not an infinitely bad one.
                return None, mean_only
            pred = _predict_terms(terms, fit)
            return (terms, fit), r2(yy[va], pred[va], float(np.nanmean(yy[tr])))
        best = gp_search(variables, yy, target.dimension, tr, va, gp)
        if best is None:
            return None, mean_only
        env = {v.name: v.values for v in variables}
        pred = best["a"] + best["b"] * evaluate(best["tree"], env)
        return best, r2(yy[va], pred[va], float(np.nanmean(yy[tr])))

    found, val_r2 = run(y)
    base = {
        "target": target.name,
        "target_dimension": dim_str(target.dimension),
        "method": method,
    }
    if found is None:
        return {
            **base,
            "status": "rejected",
            "reasons": ["no dimensionally admissible model could be fitted"],
            "equation": None,
        }
    # Pipeline-level null: the same search on circularly shifted targets.
    rng = np.random.default_rng(seed + 7919)
    lo = max(1, n // 10)
    null_r2 = []
    for s in rng.integers(lo, n - lo, size=null_runs):
        _, nr = run(np.roll(y, int(s)))
        null_r2.append(nr if np.isfinite(nr) else -math.inf)
    p_null = null_p(val_r2, null_r2)

    env = {v.name: v.values for v in variables}
    baseline = float(np.nanmean(y[tr]))
    if method == "sparse":
        terms, fit = found
        pred = _predict_terms(terms, fit)
        formula = _sparse_formula(terms, fit, target.name)
        design = np.column_stack([terms[i].values for i in fit["support"]])
        complexity = 1 + sum(terms[i].complexity for i in fit["support"])
        used = {name for i in fit["support"] for name in terms[i].name.replace("/", "*").split("*")}
        structure = " + ".join(sorted(terms[i].name for i in fit["support"]))
    else:
        tree = found["tree"]
        f = evaluate(tree, env)
        pred = found["a"] + found["b"] * f
        formula = f"{target.name} = {found['a']:.6g} + {found['b']:.6g}*{to_str(tree)}"
        design = f.reshape(-1, 1)
        complexity = size(tree) + 2
        used = {v.name for v in variables if v.name in to_str(tree)}
        structure = to_str(tree)
    errors = {
        "train_r2": r2(y[tr], pred[tr], baseline),
        "validation_r2": val_r2,
        "test_r2": r2(y[te], pred[te], baseline),
        "test_rmse": float(np.sqrt(np.nanmean((y[te] - pred[te]) ** 2))),
    }
    stability = _stability(design, y, tr)
    reasons: list[str] = []
    if not all(np.isfinite(v) for v in errors.values()):
        reasons.append("non-finite error measurement")
    if p_null > alpha:
        reasons.append(f"does not beat the null control (p={p_null:.3g} > {alpha})")
    if not errors["test_r2"] > 0:
        reasons.append(
            f"no out-of-sample improvement over the mean (test R²={errors['test_r2']:.3g})"
        )
    sa = stability.get("sign_agreement")
    if sa is None or not np.isfinite(sa) or sa < min_sign_agreement:
        reasons.append(f"coefficient signs unstable across training blocks ({sa})")
    if reasons and p_null > alpha:
        status = "rejected"
    elif reasons:
        status = "inconclusive"
    else:
        status = "statistically_interesting"
    eq = Equation(
        method="sparse_regression_stlsq" if method == "sparse" else "genetic_programming",
        formula=formula,
        target=target.name,
        target_dimension=dim_str(target.dimension),
        variables={
            v.name: {"definition": v.definition, "dimension": dim_str(v.dimension)}
            for v in variables
            if v.name in used
        },
        complexity=int(complexity),
        errors=errors,
        null_control={
            "kind": "whole search repeated on circularly shifted targets",
            "runs": null_runs,
            "p": p_null,
            "null_validation_r2_max": max(null_r2) if null_r2 else None,
        },
        stability=stability,
        fitting_data={
            "rows": n,
            "train": [tr.start, tr.stop],
            "validation": [va.start, va.stop],
            "test": [te.start, te.stop],
            "test_read": "once, after selection",
        },
        assumptions=[
            "relationship is stationary within the fitted window",
            "variables are measured without look-ahead (causal features)",
            "squared-error loss; coefficients are dimensionless",
        ],
        failure_conditions=[
            "regime or structural change after the fitted window",
            "inputs outside the fitted range (extrapolation)",
            "test R² is in-sample for the choice of target and variable set",
        ],
        status=status,
        reasons=reasons,
        structure=structure,
    )
    equation = eq.as_dict()
    if method == "gp":
        equation["pareto_front"] = found["pareto_front"]
        equation["refinement"] = found["refinement"]
        equation["selection"] = ("PySR score -dlog(loss)/dcomplexity on the validation split, "
                                 "among front members within 1.5x the lowest validation loss")
    return {
        **base,
        "status": status,
        "reasons": reasons,
        "seconds": round(time.monotonic() - started, 3),
        "equation": equation,
        "structure_spec": (
            {
                "kind": "sparse",
                "terms": [terms[i].name for i in fit["support"]],
                "coefficients": list(fit["coefficients"]),
            }
            if method == "sparse"
            else {"kind": "gp", "tree": tree_to_json(tree), "coefficients": [found["b"]]}
        ),
        "search": (
            {"library_terms": len(found[0])}
            if method == "sparse"
            else {
                "evaluated_trees": found["evaluated"],
                "rejected_dimensionally_inconsistent": found["rejected_dimension"],
                "gp_version": GP_VERSION,
                "operators": [*BINARY, *UNARY],
                "pareto_front_size": len(found["pareto_front"]),
            }
        ),
    }


# ----------------------------------------------------------- replication
def tree_to_json(t: Tree) -> list[Any]:
    if t[0] in ("var", "const"):
        return list(t)
    return [t[0], *[tree_to_json(c) for c in t[1:]]]


def tree_from_json(j: list[Any]) -> Tree:
    if j[0] in ("var", "const"):
        return tuple(j)
    return (j[0], *[tree_from_json(c) for c in j[1:]])


def _design(spec: dict[str, Any], variables: list[Variable], target_dim: Dim) -> np.ndarray | None:
    if spec["kind"] == "sparse":
        by_name = {t.name: t for t in library(variables, target_dim, max_terms=10_000)}
        if any(name not in by_name for name in spec["terms"]):
            return None
        return np.column_stack([by_name[name].values for name in spec["terms"]])
    if spec["kind"] == "template":
        # M14: a cross-disciplinary template; its columns are dimensionless
        # by construction and the target is fixed by the template.
        from research.infinity.templates import design

        return design(spec, variables)
    tree = tree_from_json(spec["tree"])
    dims = {v.name: v.dimension for v in variables}
    if tree_dim(tree, dims) != target_dim:
        return None
    return evaluate(tree, {v.name: v.values for v in variables}).reshape(-1, 1)


def replicate(
    spec: dict[str, Any],
    variables: list[Variable],
    target: Variable,
    *,
    null_runs: int = 99,
    alpha: float = 0.05,
    seed: int = 0,
) -> dict[str, Any]:
    """Test a structure found elsewhere on new data. The structure (terms or
    tree) is fixed; only its coefficients are refitted on the new training
    split. One pre-specified test, so no multiplicity correction applies.
    Replicates when the test R² beats the same fixed structure fitted to
    circularly shifted targets and every coefficient keeps its sign."""
    y = target.values
    n = y.shape[0]
    tr, _, te = splits(n)
    x = _design(spec, variables, target.dimension)
    if x is None:
        return {
            "status": "rejected",
            "reasons": ["structure cannot be built from these variables"],
        }

    def fit_eval(yy: np.ndarray) -> tuple[float, np.ndarray | None]:
        m = _finite_rows(x[tr], yy[tr])
        if m.sum() < 50:
            return float("nan"), None
        a = np.column_stack([np.ones(m.sum()), x[tr][m]])
        c = np.linalg.lstsq(a, yy[tr][m], rcond=None)[0]
        pred = c[0] + x @ c[1:]
        return r2(yy[te], pred[te], float(np.nanmean(yy[tr]))), c[1:]

    test_r2, coef = fit_eval(y)
    if coef is None or not np.isfinite(test_r2):
        return {"status": "rejected", "reasons": ["too few finite rows to refit"]}
    rng = np.random.default_rng(seed + 104729)
    lo = max(1, n // 10)
    null = [fit_eval(np.roll(y, int(s)))[0] for s in rng.integers(lo, n - lo, size=null_runs)]
    null = [v if np.isfinite(v) else -math.inf for v in null]
    p = null_p(test_r2, null)
    original = np.sign(np.asarray(spec.get("coefficients", []), dtype=float))
    same_sign = bool(original.size == coef.size and np.all(np.sign(coef) == original))
    reasons = []
    if p > alpha:
        reasons.append(f"does not beat the fixed-structure null (p={p:.3g})")
    if not test_r2 > 0:
        reasons.append(f"no out-of-sample improvement (test R²={test_r2:.3g})")
    if not same_sign:
        reasons.append("coefficient signs differ from the original fit")
    status = "reproduced" if not reasons else ("rejected" if p > alpha else "inconclusive")
    return {
        "status": status,
        "reasons": reasons,
        "test_r2": test_r2,
        "null_p": p,
        "null_runs": null_runs,
        "coefficients": [float(v) for v in coef],
        "same_sign": same_sign,
        "rows": n,
    }
