"""THANOS Infinity M16: controlled self-improvement. Proposals only.

The system never changes its own source tree. A proposal is a recorded
change set against one base commit; the system checks it, tests it in the
Phase 07 Docker sandbox, and after a human other than the proposer approves
it, hands out a versioned forward patch and its reverse patch. A human
applies the patch with ``git apply`` and reverts it with the reverse patch.

What a proposal may touch is fixed in code (``classify``):

* ``research/infinity/<module>.py``: the search and analysis code, except
  the modules in ``PROTECTED_MODULES`` (the M9 verification gates, the
  holdout registry, the strategy route, agent governance, compute quotas
  and this module);
* a new ``backend/tests/test_infinity_<name>.py`` file. Existing tests are
  never modified or deleted, and the M16 tests are never touched.

Everything else is refused, and security, settings, trading, MT5,
permissions, CI, migrations, AGENTS.md and the security policy are refused
by name. Only ``create`` and ``replace`` operations exist: no delete, no
move.

The regression gate runs the Infinity test files, ruff and a fixed-seed
calibration benchmark on the base commit and on the patched commit inside
the sandbox. Without a reachable Docker daemon and image the gate is
``blocked`` and nothing is marked as passed. The gate is evidence for the
reviewer, not a proof: patched code runs in the same process as the test
reporter, so a hostile patch could falsify its own report. The human
review of the diff is the control.
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ai.engineering.errors import EngineeringError
from ai.engineering.gitops import Git
from ai.engineering.patches import MAX_FILE_BYTES, ChangeSet, FileChange, apply_changes
from ai.engineering.review import review
from ai.engineering.sandbox import WorkspaceManager, share_with_sandbox
from research.amqi_x.knowledge import KnowledgeStore

KIND = "improvement_proposal"
EVAL_KIND = "improvement_evaluation"
DECISION_KIND = "improvement_decision"
VERSION = "infinity-improve-1"
SOURCE = "infinity.improve"

MAX_OPERATIONS = 10
MAX_DIFF_BYTES = 200_000
OPERATIONS = ("create", "replace")
DECISIONS = ("approve", "reject")
GATE_STATUSES = ("passed", "failed", "blocked", "error")
REPORT_DIR = ".thanos-m16"
TEST_GLOB = "test_infinity*.py"

EDITABLE = re.compile(r"^research/infinity/[a-z][a-z0-9_]*\.py$")
NEW_TEST = re.compile(r"^backend/tests/test_infinity_[a-z0-9_]+\.py$")
OWN_TESTS = re.compile(r"^backend/tests/test_infinity_m16[a-z0-9_]*\.py$")

# Modules of research/infinity that stay out of reach: the M9 gates and the
# holdout decide what counts as evidence; the strategy route touches trading;
# agents carries governance; compute_jobs carries quotas; improve is this policy.
PROTECTED_MODULES: dict[str, str] = {
    "holdout.py": "holdout_registry",
    "verification.py": "m9_gate",
    "controls.py": "m9_gate",
    "calibration.py": "m9_gate",
    "sign.py": "m9_gate",
    "reliability.py": "m9_gate",
    "temporal.py": "m9_gate",
    "sensitivity.py": "m9_gate",
    "strategy_dna.py": "trading_safety",
    "signal.py": "trading_safety",
    "agents.py": "permissions",
    "compute_jobs.py": "resource_limits",
    "improve.py": "self_improvement_policy",
    "__init__.py": "package_boundary",
}

# Named refusals, checked before the allowlist so the reason is specific.
HARD_REFUSALS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^backend/app/security/"), "security"),
    (re.compile(r"(^|/)SECURITY_POLICY\.md$"), "security"),
    (re.compile(r"^docs/SECURITY"), "security"),
    (re.compile(r"(^|/)rbac|route_policy|enforcement"), "permissions"),
    (re.compile(r"^ai/core/governance"), "permissions"),
    (re.compile(r"^backend/app/config/"), "settings"),
    (re.compile(r"(^|/)\.env"), "settings"),
    (re.compile(r"^research/trading/"), "trading"),
    (re.compile(r"(?i)(^|/)(mt5|mql5)"), "trading"),
    (re.compile(r"(^|/)(risk|promotion|broker)"), "trading"),
    (re.compile(r"^backend/migrations/"), "migrations"),
    (re.compile(r"^\.github/"), "ci"),
    (re.compile(r"(^|/)(Dockerfile|[a-z-]+\.Dockerfile|compose\.ya?ml)$"), "ci"),
    (re.compile(r"(^|/)AGENTS\.md$"), "agent_rules"),
    (re.compile(r"^ai/engineering/"), "sandbox"),
)

# Modules a proposal may not import: process and network access, dynamic
# loading, and every layer outside research code.
BANNED_IMPORTS: dict[str, str] = {
    "subprocess": "process", "os": "process_or_environment", "pty": "process",
    "multiprocessing": "process", "signal": "process", "shutil": "filesystem",
    "socket": "network", "ssl": "network", "http": "network", "urllib": "network",
    "requests": "network", "httpx": "network", "aiohttp": "network", "ftplib": "network",
    "smtplib": "network", "telnetlib": "network", "asyncio": "network",
    "ctypes": "native_code", "importlib": "dynamic_import", "pickle": "deserialization",
    "marshal": "deserialization", "app": "backend_layer", "builtins": "dynamic_code",
}
BANNED_PREFIXES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("research", "trading"), "trading"),
    (("ai", "engineering"), "sandbox"),
    (("ai", "core", "governance"), "permissions"),
    (("ai", "providers"), "provider_access"),
    (("research", "infinity", "holdout"), "holdout_registry"),
)
BANNED_CALLS: dict[str, str] = {
    "eval": "dynamic_code", "exec": "dynamic_code", "compile": "dynamic_code",
    "__import__": "dynamic_import", "open": "filesystem", "breakpoint": "debugger",
    "globals": "dynamic_code", "setattr": "monkeypatch", "delattr": "monkeypatch",
}

# Fixed-seed benchmark: two null scenarios (false-positive rates), two with a
# planted effect (power) and one leakage control. Small enough to run twice.
BENCHMARK = {
    "scenarios": ("random_walk", "white_noise", "planted_feature", "planted_te",
                  "time_shifted"),
    "seeds": 5, "n": 3000, "alpha": 0.05, "permutations": 49, "base_seed": 0,
}
NEVER = (
    "write to the source tree",
    "apply a patch",
    "approve its own proposal",
    "touch security, trading, permissions, settings, CI or migrations",
    "modify or delete an existing test",
    "mark a gate passed without the sandbox",
)


class ImprovementError(ValueError):
    def __init__(self, code: str, message: str, status: int = 400,
                 details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code, self.status, self.details = code, status, details or {}


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ------------------------------------------------------------------ policy
def _normal(path: object) -> str | None:
    if not isinstance(path, str) or not path or len(path) > 200:
        return None
    if path.startswith("/") or "\\" in path or "\x00" in path:
        return None
    parts = path.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return None
    return path


def classify(path: str, op: str, exists: bool) -> str | None:
    """None when the operation is allowed, else the refusal reason."""
    for pattern, reason in HARD_REFUSALS:
        if pattern.search(path):
            return f"protected:{reason}"
    if OWN_TESTS.match(path):
        return "protected:self_improvement_tests"
    if path.startswith("backend/tests/") or "/tests/" in f"/{path}":
        if exists or op != "create":
            return "existing_test_modified"
        return None if NEW_TEST.match(path) else "outside_allowlist"
    if EDITABLE.match(path):
        name = path.rsplit("/", 1)[-1]
        if name in PROTECTED_MODULES:
            return f"protected:{PROTECTED_MODULES[name]}"
        return None
    return "outside_allowlist"


def _imported(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Import):
        return [a.name for a in node.names]
    if isinstance(node, ast.ImportFrom):
        if node.level:
            return [f"research.infinity.{node.module or ''}".rstrip(".")]
        base = node.module or ""
        return [base, *(f"{base}.{a.name}" for a in node.names)]
    return []


def forbidden(path: str, text: str | None) -> list[tuple[str, str]]:
    """(rule, detail) pairs for banned constructs in one Python file."""
    if text is None or not path.endswith(".py"):
        return []
    try:
        tree = ast.parse(text, filename=path)
    except SyntaxError as exc:
        return [("syntax_error", f"line {exc.lineno}: {exc.msg}")]
    out: list[tuple[str, str]] = []
    for node in ast.walk(tree):
        for name in _imported(node):
            parts = tuple(name.split("."))
            if parts and parts[0] in BANNED_IMPORTS:
                out.append((BANNED_IMPORTS[parts[0]], f"import {name}"))
            for prefix, rule in BANNED_PREFIXES:
                if parts[: len(prefix)] == prefix:
                    out.append((rule, f"import {name}"))
        if isinstance(node, ast.Call):
            fn = node.func
            called = fn.id if isinstance(fn, ast.Name) else (
                fn.attr if isinstance(fn, ast.Attribute) else "")
            if called in BANNED_CALLS:
                out.append((BANNED_CALLS[called], f"call {called}()"))
        if isinstance(node, ast.Attribute) and node.attr in ("environ", "getenv", "system",
                                                             "popen", "__subclasses__",
                                                             "__globals__", "__builtins__"):
            out.append(("process_or_environment", f"attribute .{node.attr}"))
    return sorted(set(out))


def _new_findings(change: FileChange) -> list[dict[str, str]]:
    before: dict[tuple[str, str], int] = {}
    for item in forbidden(change.path, change.before):
        before[item] = before.get(item, 0) + 1
    rows = []
    for item in forbidden(change.path, change.after):
        if before.get(item):
            before[item] -= 1
            continue
        rows.append({"path": change.path, "rule": item[0], "detail": item[1]})
    return rows


# ------------------------------------------------------------------ planning
@dataclass
class Source:
    """The git checkout proposals are planned against. Read only."""

    root: Path

    def git(self) -> Git:
        return Git(self.root)

    def head(self) -> str:
        if not self.git().is_repository():
            raise ImprovementError("source_not_a_repository",
                                   "the improvement source is not a git checkout", 503)
        head = self.git().head()
        if head is None:
            raise ImprovementError("source_empty", "the improvement source has no commit", 503)
        return head

    def read(self, commit: str, path: str) -> str | None:
        done = self.git().run("cat-file", "-e", f"{commit}:{path}", check=False)
        if done.code != 0:
            return None
        raw = self.git().run("show", f"{commit}:{path}").stdout
        if len(raw.encode("utf-8")) > MAX_FILE_BYTES:
            raise ImprovementError("file_too_large", f"{path} is larger than the edit limit", 413)
        return raw

    def has_commit(self, commit: str) -> bool:
        return self.git().run("cat-file", "-e", f"{commit}^{{commit}}", check=False).code == 0


def plan(source: Source, base_commit: str, operations: list[dict[str, Any]]
         ) -> tuple[ChangeSet, list[dict[str, str]]]:
    """Validate operations against the base commit. Returns the change set and
    every policy violation (empty when the proposal is admissible). Nothing is
    written anywhere."""
    if not operations:
        raise ImprovementError("empty_proposal", "a proposal needs at least one operation")
    if len(operations) > MAX_OPERATIONS:
        raise ImprovementError("too_many_operations", f"at most {MAX_OPERATIONS} operations")
    if not re.fullmatch(r"[0-9a-f]{40}", base_commit) or not source.has_commit(base_commit):
        raise ImprovementError("unknown_base_commit", "the base commit is not in the source", 409)
    violations: list[dict[str, str]] = []
    virtual: dict[str, str | None] = {}
    originals: dict[str, str | None] = {}
    for number, op in enumerate(operations, start=1):
        kind, path = op.get("op"), _normal(op.get("path"))
        if path is None:
            violations.append({"op": str(number), "path": str(op.get("path"))[:200],
                               "reason": "bad_path"})
            continue
        if kind not in OPERATIONS:
            violations.append({"op": str(number), "path": path,
                               "reason": f"operation_not_allowed:{str(kind)[:20]}"})
            continue
        if path not in virtual:
            virtual[path] = originals[path] = source.read(base_commit, path)
        reason = classify(path, kind, originals[path] is not None)
        if reason:
            violations.append({"op": str(number), "path": path, "reason": reason})
            continue
        if kind == "create":
            content = op.get("content")
            if virtual[path] is not None:
                violations.append({"op": str(number), "path": path, "reason": "file_exists"})
            elif not isinstance(content, str) or not content.strip():
                violations.append({"op": str(number), "path": path, "reason": "empty_content"})
            else:
                virtual[path] = content
        else:
            old, new = op.get("old"), op.get("new")
            current = virtual[path]
            if current is None:
                violations.append({"op": str(number), "path": path, "reason": "file_missing"})
            elif not isinstance(old, str) or not old or not isinstance(new, str):
                violations.append({"op": str(number), "path": path, "reason": "bad_replace"})
            elif current.count(old) != 1:
                violations.append({"op": str(number), "path": path,
                                   "reason": "old_text_not_unique"})
            else:
                virtual[path] = current.replace(old, new, 1)
    changes = [
        FileChange(p, "create" if originals[p] is None else "modify", originals[p], virtual[p])
        for p in sorted(virtual) if virtual[p] != originals[p]
    ]
    cs = ChangeSet(changes)
    if not changes and not violations:
        violations.append({"op": "-", "path": "-", "reason": "no_effect"})
    if len(cs.diff().encode("utf-8")) > MAX_DIFF_BYTES:
        violations.append({"op": "-", "path": "-", "reason": "diff_too_large"})
    return cs, violations


def reverse(cs: ChangeSet) -> ChangeSet:
    return ChangeSet([FileChange(c.path, "delete" if c.before is None else "modify",
                                 c.after, c.before) for c in cs.changes])


def static_checks(cs: ChangeSet) -> dict[str, Any]:
    """Phase 07 review (secrets, vendor SDKs, protected paths, skipped tests)
    plus the M16 construct ban. ``blocking`` counts both."""
    phase07 = review(cs)
    banned = [row for change in cs.changes for row in _new_findings(change)]
    return {"phase07": phase07, "forbidden": banned,
            "blocking": int(phase07["blocking"]) + len(banned),
            "method": "Phase 07 static review plus an ast scan for banned imports and calls"}


# ------------------------------------------------------------------ records
def _common(base_commit: str) -> dict[str, Any]:
    return {"source": SOURCE, "dataset": f"source:{base_commit}", "instrument": "SOURCE",
            "timeframe": "-", "series": "source", "data_end": 0, "code_version": VERSION}


LIMITATIONS = [
    "a proposal is not applied by the system; a human applies the approved patch",
    "static checks are rules, not a proof that the code is safe",
    "the sandbox gate covers the Infinity tests, ruff and a small fixed-seed benchmark only",
]


AUTHOR_KINDS = ("human", "service")


def propose(store: KnowledgeStore, source: Source, *, author: str, title: str,
            motivation: str, operations: list[dict[str, Any]],
            base_commit: str | None = None, author_kind: str = "human") -> dict[str, Any]:
    """Record a proposal. A refused proposal is recorded too (status
    ``refused`` with every reason); callers turn it into a 400. No model
    drafts proposals in M16: the author is a person or a service token."""
    if not author or not title.strip() or not motivation.strip():
        raise ImprovementError("bad_proposal", "author, title and motivation are required")
    if author_kind not in AUTHOR_KINDS:
        raise ImprovementError("bad_author", f"author_kind must be one of {list(AUTHOR_KINDS)}")
    base = base_commit or source.head()
    cs, violations = plan(source, base, operations)
    static = static_checks(cs) if cs.changes else {"blocking": 0, "forbidden": [],
                                                    "phase07": None}
    reasons = [f"{v['path']}: {v['reason']}" for v in violations]
    reasons += [f"{f['path']}: forbidden {f['rule']} ({f['detail']})"
                for f in static["forbidden"]]
    if static.get("phase07"):
        reasons += [f"{f['path']}: {f['message']}" for f in static["phase07"]["findings"]
                    if f["severity"] == "critical"]
    status = "refused" if reasons else "proposed"
    diff = cs.diff()
    rev = reverse(cs).diff()
    ops = [{k: op.get(k) for k in ("op", "path", "content", "old", "new") if k in op}
           for op in operations]
    return store.add(
        kind=KIND, **_common(base), config={"base": base, "diff": sha(diff), "author": author,
                                            "ops": sha(json.dumps(ops, sort_keys=True))},
        evidence_grade="not_graded", confidence={"status": status},
        limitations=LIMITATIONS, title=f"Improvement: {title.strip()}"[:300],
        payload={
            "improve_version": VERSION, "status": status, "reasons": reasons,
            "title": title.strip()[:200], "motivation": motivation.strip()[:4000],
            "author": author[:120], "author_kind": author_kind,
            "base_commit": base, "operations": ops, "changes": cs.records(),
            "paths": cs.paths(), "violations": violations, "static": static,
            "diff": diff, "diff_sha256": sha(diff),
            "reverse_diff": rev, "reverse_diff_sha256": sha(rev), "never": list(NEVER),
        },
    )


def _require(store: KnowledgeStore, proposal_id: str) -> dict[str, Any]:
    r = store.get(proposal_id)
    if r is None or r["kind"] != KIND:
        raise ImprovementError("proposal_not_found", f"no improvement proposal {proposal_id}",
                               404)
    return r


def history(store: KnowledgeStore, proposal_id: str) -> dict[str, Any]:
    """The proposal with its evaluations (oldest first) and decision."""
    r = _require(store, proposal_id)
    evals, decision = [], None
    for child in store.lineage(proposal_id)["children"]:
        c = store.get(child["id"])
        if c is None:
            continue
        if c["kind"] == EVAL_KIND:
            evals.append(c)
        elif c["kind"] == DECISION_KIND:
            decision = c
    evals.sort(key=lambda e: e["payload"].get("attempt", 0))
    p = r["payload"]
    if decision is not None:
        state = "approved" if decision["payload"]["decision"] == "approve" else "rejected"
    elif p["status"] == "refused":
        state = "refused"
    elif evals:
        state = f"evaluated_{evals[-1]['payload']['status']}"
    else:
        state = "proposed"
    return {"proposal": r, "evaluations": evals, "decision": decision, "state": state}


# ------------------------------------------------------------------ the gate
def benchmark() -> dict[str, Any]:
    """The fixed-seed calibration benchmark. Runs inside the sandbox."""
    from research.infinity import controls

    out: dict[str, Any] = {"config": {**BENCHMARK, "scenarios": list(BENCHMARK["scenarios"])},
                           "scenarios": {}}
    for name in BENCHMARK["scenarios"]:
        try:
            res = controls.run_scenario(name, seeds=BENCHMARK["seeds"], n=BENCHMARK["n"],
                                        alpha=BENCHMARK["alpha"],
                                        permutations=BENCHMARK["permutations"],
                                        base_seed=BENCHMARK["base_seed"])
            out["scenarios"][name] = {
                "passed": bool(res["passed"]),
                "checks": {k: {"rate": float(v.get("rate", 0.0)), "passed": bool(v["passed"])}
                           for k, v in res["checks"].items()},
            }
        except Exception as exc:  # noqa: BLE001 - a crash is a result, recorded
            out["scenarios"][name] = {"error": type(exc).__name__}
    return out


def compare_benchmarks(base: dict[str, Any], patched: dict[str, Any]) -> list[str]:
    """Regressions: a scenario that passed and now fails or crashes, a
    false-positive rate that rises, or a power or integrity rate that falls."""
    out = []
    for name, b in (base.get("scenarios") or {}).items():
        p = (patched.get("scenarios") or {}).get(name)
        if p is None or "error" in p:
            if "error" not in b:
                out.append(f"benchmark {name}: missing or crashed after the patch")
            continue
        if b.get("passed") and not p.get("passed"):
            out.append(f"benchmark {name}: passed before, fails after")
        for check, bc in (b.get("checks") or {}).items():
            pc = (p.get("checks") or {}).get(check)
            if pc is None:
                out.append(f"benchmark {name}.{check}: check missing after the patch")
                continue
            if "false_positive" in check and pc["rate"] > bc["rate"] + 1e-12:
                out.append(f"benchmark {name}.{check}: false-positive rate "
                           f"{bc['rate']:.3f} -> {pc['rate']:.3f}")
            if ("power" in check or "integrity" in check) and pc["rate"] < bc["rate"] - 1e-12:
                out.append(f"benchmark {name}.{check}: rate {bc['rate']:.3f} -> "
                           f"{pc['rate']:.3f}")
    return out


def compare_tests(base: dict[str, str], patched: dict[str, str]) -> list[str]:
    """Test ids that passed on the base commit and do not pass after the patch."""
    return sorted(t for t, outcome in base.items()
                  if outcome == "passed" and patched.get(t) != "passed")


@dataclass
class GateConfig:
    timeout_seconds: float = 1500.0
    tests: list[str] = field(default_factory=list)  # empty: every test_infinity*.py

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _read_report(path: Path) -> dict[str, str] | None:
    """Outcomes written by the pytest hook below. Untrusted: size-bounded,
    parsed as JSON only."""
    if not path.is_file() or path.stat().st_size > 5_000_000:
        return None
    out: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and isinstance(row.get("id"), str):
            outcome = str(row.get("outcome"))
            # setup/teardown failures override a call pass
            if out.get(row["id"]) in ("failed", "error") and outcome == "passed":
                continue
            out[row["id"][:300]] = outcome[:16]
    return out


def _read_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file() or path.stat().st_size > 2_000_000:
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _summary(result: Any) -> dict[str, Any]:
    return {"status": result.status, "exit_code": result.exit_code,
            "isolation": result.isolation, "image": result.image, "network": result.network,
            "duration_seconds": result.duration_seconds, "reason": result.reason,
            "stdout_tail": (result.stdout or "")[-2000:],
            "stderr_tail": (result.stderr or "")[-2000:]}


def _pytest(files: list[str], label: str) -> list[str]:
    return ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider",
            "-p", "research.infinity.improve",
            "-o", f"thanos_m16_report={REPORT_DIR}/{label}.jsonl", *files]


def _bench(label: str) -> list[str]:
    return ["python", "-m", "research.infinity.improve", "benchmark",
            f"{REPORT_DIR}/{label}-bench.json"]


def _run_side(mgr: WorkspaceManager, ws: Any, root: Path, files: list[str], label: str,
              timeout: float) -> dict[str, Any]:
    tests = mgr.execute(ws, _pytest(files, label), timeout=timeout)
    bench = mgr.execute(ws, _bench(label), timeout=timeout)
    return {"tests_run": _summary(tests), "bench_run": _summary(bench),
            "outcomes": _read_report(root / REPORT_DIR / f"{label}.jsonl"),
            "benchmark": _read_json(root / REPORT_DIR / f"{label}-bench.json"),
            "blocked": "blocked" in (tests.status, bench.status)}


def run_gate(proposal: dict[str, Any], source: Source, mgr: WorkspaceManager,
             cfg: GateConfig) -> dict[str, Any]:
    """Base vs patched in the sandbox. Returns the gate result; never writes
    outside the throwaway workspace."""
    p = proposal["payload"]
    started = time.monotonic()
    out: dict[str, Any] = {"status": "blocked", "reasons": [], "runner": mgr.runner.name,
                           "gate": "not_run", "base_commit": p["base_commit"],
                           "diff_sha256": p["diff_sha256"], "config": cfg.as_dict()}
    ok, why = mgr.runner.available()
    if not ok:
        out["reasons"] = [f"sandbox unavailable: {why}"]
        return out
    ws = None
    try:
        ws = mgr.create(f"m16-{proposal['record_id']}", source.root, source_dirty=False)
        git = mgr.git(ws)
        if ws.base_commit != p["base_commit"]:
            git.run("checkout", "--quiet", "--detach", p["base_commit"])
        root = mgr.root(ws)
        (root / REPORT_DIR).mkdir(exist_ok=True)
        share_with_sandbox(root)
        tests_dir = root / "backend" / "tests"
        files = cfg.tests or sorted(f"backend/tests/{f.name}" for f in tests_dir.glob(TEST_GLOB))
        base = _run_side(mgr, ws, root, files, "base", cfg.timeout_seconds)
        cs, violations = plan(source, p["base_commit"], p["operations"])
        if violations or sha(cs.diff()) != p["diff_sha256"]:
            out.update(status="error", gate="run",
                       reasons=["the stored operations no longer reproduce the proposed diff"])
            return out
        apply_changes(root, cs)
        share_with_sandbox(root)
        added = [c.path for c in cs.changes if NEW_TEST.match(c.path)]
        patched = _run_side(mgr, ws, root, sorted({*files, *added}), "patched",
                            cfg.timeout_seconds)
        py = [c.path for c in cs.changes if c.path.endswith(".py")]
        lint = mgr.execute(ws, ["ruff", "check", *py], timeout=cfg.timeout_seconds)
        out.update(gate="run", base={k: v for k, v in base.items() if k != "outcomes"},
                   patched={k: v for k, v in patched.items() if k != "outcomes"},
                   ruff=_summary(lint), tests=files, added_tests=added)
        if base["blocked"] or patched["blocked"] or lint.status == "blocked":
            out.update(status="blocked", gate="not_run",
                       reasons=["the sandbox refused a run (see each run's reason)"])
            return out
        reasons: list[str] = []
        b_out, p_out = base["outcomes"], patched["outcomes"]
        if b_out is None or p_out is None:
            reasons.append("a test report is missing; the run did not finish")
        else:
            broken = compare_tests(b_out, p_out)
            reasons += [f"test regressed: {t}" for t in broken[:50]]
            new_fail = [t for t in p_out if t not in b_out and p_out[t] != "passed"]
            reasons += [f"new test does not pass: {t}" for t in new_fail[:50]]
            out["test_counts"] = {
                "base": _count(b_out), "patched": _count(p_out),
                "regressions": len(broken), "new_failing": len(new_fail)}
        if not lint.succeeded:
            reasons.append("ruff reported problems in the changed files")
        if base["benchmark"] is None or patched["benchmark"] is None:
            reasons.append("a benchmark report is missing")
        else:
            reasons += compare_benchmarks(base["benchmark"], patched["benchmark"])
        out.update(status="failed" if reasons else "passed", reasons=reasons)
        return out
    except EngineeringError as exc:
        out.update(status="error", reasons=[f"{exc.code}: {exc}"[:300]])
        return out
    finally:
        out["seconds"] = round(time.monotonic() - started, 2)
        if ws is not None:
            mgr.cleanup(ws)


def _count(outcomes: dict[str, str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for v in outcomes.values():
        counts[v] = counts.get(v, 0) + 1
    return counts


def evaluate(store: KnowledgeStore, source: Source, mgr: WorkspaceManager, proposal_id: str,
             cfg: GateConfig | None = None, *, actor: str = "system") -> dict[str, Any]:
    """Run the gate and record the result as an ``improvement_evaluation``."""
    h = history(store, proposal_id)
    if h["state"] == "refused":
        raise ImprovementError("proposal_refused", "a refused proposal is not evaluated", 409)
    if h["decision"] is not None:
        raise ImprovementError("proposal_decided", "the proposal already has a decision", 409)
    cfg = cfg or GateConfig()
    result = run_gate(h["proposal"], source, mgr, cfg)
    attempt = len(h["evaluations"]) + 1
    p = h["proposal"]["payload"]
    return store.add(
        kind=EVAL_KIND, **_common(p["base_commit"]),
        config={"proposal": proposal_id, "attempt": attempt},
        evidence_grade="not_graded", confidence={"status": result["status"]},
        limitations=LIMITATIONS + ["a passed gate is evidence for the reviewer, not a proof"],
        title=f"Improvement gate {result['status']} for {proposal_id} (#{attempt})",
        payload={**result, "attempt": attempt, "actor": actor[:120],
                 "proposal_id": proposal_id},
        parents=[(proposal_id, "tests")],
    )


# ------------------------------------------------------------------ decision
def decide(store: KnowledgeStore, proposal_id: str, *, decision: str, actor: str,
           reason: str) -> dict[str, Any]:
    """A human decision. Approval needs a passed gate on the same diff and an
    approver who is not the proposer. Nothing is applied."""
    if decision not in DECISIONS:
        raise ImprovementError("bad_decision", f"decision must be one of {list(DECISIONS)}")
    if not reason.strip():
        raise ImprovementError("reason_required", "a decision needs a reason")
    h = history(store, proposal_id)
    p = h["proposal"]["payload"]
    if h["decision"] is not None:
        raise ImprovementError("proposal_decided", "the proposal already has a decision", 409)
    last = h["evaluations"][-1] if h["evaluations"] else None
    if decision == "approve":
        if h["state"] == "refused":
            raise ImprovementError("proposal_refused", "a refused proposal cannot be approved",
                                   409)
        if actor == p["author"]:
            raise ImprovementError("self_approval",
                                   "the proposer cannot approve their own proposal", 403)
        if last is None or last["payload"]["status"] != "passed":
            raise ImprovementError(
                "gate_not_passed",
                "approval needs a passed sandbox gate; the latest is "
                f"{last['payload']['status'] if last else 'missing'}", 409)
        if last["payload"].get("diff_sha256") != p["diff_sha256"]:
            raise ImprovementError("gate_stale", "the gate ran on a different diff", 409)
    version = f"m16-{proposal_id}-{p['diff_sha256'][:12]}"
    return store.add(
        kind=DECISION_KIND, **_common(p["base_commit"]),
        config={"proposal": proposal_id},
        evidence_grade="not_graded", confidence={"decision": decision},
        limitations=LIMITATIONS,
        title=f"Improvement {decision}d: {proposal_id}"[:300],
        payload={"decision": decision, "actor": actor[:120], "reason": reason.strip()[:2000],
                 "proposal_id": proposal_id, "author": p["author"],
                 "evaluation_id": last["record_id"] if last else None,
                 "version": version if decision == "approve" else None,
                 "patch_sha256": p["diff_sha256"] if decision == "approve" else None,
                 "reverse_patch_sha256": p["reverse_diff_sha256"]
                 if decision == "approve" else None,
                 "applied_by_system": False},
        parents=[(proposal_id, "validates")],
    )


def patch(store: KnowledgeStore, proposal_id: str, direction: str = "forward",
          source: Source | None = None) -> dict[str, Any]:
    """The approved patch (or its reverse) for a human to apply. With a
    source, also says whether it applies cleanly to the current HEAD
    (``git apply --check``, which runs no project code)."""
    if direction not in ("forward", "reverse"):
        raise ImprovementError("bad_direction", "direction must be forward or reverse")
    h = history(store, proposal_id)
    d = h["decision"]
    if d is None or d["payload"]["decision"] != "approve":
        raise ImprovementError("not_approved", "only an approved proposal has a patch", 409)
    p = h["proposal"]["payload"]
    text = p["diff"] if direction == "forward" else p["reverse_diff"]
    out = {"proposal_id": proposal_id, "version": d["payload"]["version"],
           "direction": direction, "base_commit": p["base_commit"], "patch": text,
           "sha256": sha(text), "paths": p["paths"],
           "apply": "a human runs: git apply <file> (the reverse patch undoes it)",
           "applied_by_system": False, "applies_to_head": None}
    if source is not None and direction == "forward":
        try:
            out["applies_to_head"] = source.git().apply_check(text).code == 0
        except EngineeringError:
            out["applies_to_head"] = None
    return out


# ------------------------------------------------------------------ in the sandbox
# A pytest plugin (``-p research.infinity.improve``) that writes one JSON line
# per test outcome to the path in the ``thanos_m16_report`` ini option.
_REPORT_PATH = ""


def pytest_addoption(parser: Any) -> None:
    parser.addini("thanos_m16_report", "M16 gate: JSON-lines outcome report path", default="")


def pytest_configure(config: Any) -> None:
    global _REPORT_PATH
    raw = config.getini("thanos_m16_report")
    if raw:
        target = Path(raw)
        if not target.is_absolute():
            target = Path(config.invocation_params.dir) / target
        target.parent.mkdir(parents=True, exist_ok=True)
        _REPORT_PATH = str(target)


def pytest_runtest_logreport(report: Any) -> None:
    if not _REPORT_PATH:
        return
    if report.when == "call":
        outcome = report.outcome
    elif report.outcome == "failed":
        outcome = "error"
    elif report.outcome == "skipped":
        outcome = "skipped"
    else:
        return
    with open(_REPORT_PATH, "a", encoding="utf-8") as handle:
        handle.write(json.dumps({"id": report.nodeid, "outcome": outcome}) + "\n")


def _main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[0] == "benchmark":
        Path(argv[1]).write_text(json.dumps(benchmark(), sort_keys=True), encoding="utf-8")
        return 0
    print("usage: python -m research.infinity.improve benchmark OUT.json", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv[1:]))

