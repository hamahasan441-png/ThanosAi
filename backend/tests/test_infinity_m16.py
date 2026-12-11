"""THANOS Infinity M16: controlled self-improvement (proposals only).

Every refusal of the policy, the construct ban, a patch that breaks a test,
a benchmark regression, a missing Docker daemon, self-approval, and the
API under enforced authentication.

The real Docker gate is not executed here: CI and this container have no
daemon. Gate tests use ``ScriptedRunner``, which executes nothing. It writes
the report files a sandbox run would write, and decides each outcome by
reading the workspace (so "the patch breaks a test" depends on the patched
file really being in the workspace). The blocked path uses the real
``DockerRunner`` and ``DisabledRunner``.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from ai.engineering.patches import apply_changes
from ai.engineering.sandbox import DisabledRunner, DockerRunner, ExecResult, WorkspaceManager
from research.amqi_x.knowledge import KnowledgeStore
from research.infinity import improve as im

ROOT = Path(__file__).resolve().parents[2]
NOVELTY = "def score(x):\n    return x + 1\n"
GOOD_TEST = "from research.infinity.novelty import score\n\n\ndef test_score():\n" \
            "    assert score(1) == 2\n"


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                           *args], cwd=root, check=True, capture_output=True,
                          text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    src = tmp_path / "src"
    for rel, text in {
        "research/infinity/novelty.py": NOVELTY,
        "research/infinity/holdout.py": "X = 1\n",
        "research/infinity/legacy.py": "import os\n\nPATH = os.sep\n",
        "backend/tests/test_infinity.py": GOOD_TEST,
        "backend/app/security/rbac.py": "ROLES = {}\n",
    }.items():
        (src / rel).parent.mkdir(parents=True, exist_ok=True)
        (src / rel).write_text(text)
    _git(src, "init", "-q")
    _git(src, "add", ".")
    _git(src, "commit", "-qm", "base")
    return src


@pytest.fixture
def store(tmp_path: Path) -> KnowledgeStore:
    return KnowledgeStore(f"sqlite:///{tmp_path / 'k.db'}")


def _propose(store: KnowledgeStore, repo: Path, ops: list[dict[str, Any]],
             author: str = "alice") -> dict[str, Any]:
    return im.propose(store, im.Source(repo), author=author, title="tighten novelty",
                      motivation="a measured reason", operations=ops)


IMPROVE = [{"op": "replace", "path": "research/infinity/novelty.py",
            "old": "return x + 1", "new": "return x + 1  # same value"},
           {"op": "create", "path": "backend/tests/test_infinity_novelty_extra.py",
            "content": GOOD_TEST.replace("test_score", "test_score_again")}]
BREAK = [{"op": "replace", "path": "research/infinity/novelty.py",
          "old": "return x + 1", "new": "return x + 2"}]


# ------------------------------------------------------------------ policy
@pytest.mark.parametrize("path,op,exists,reason", [
    ("backend/app/security/rbac.py", "replace", True, "protected:security"),
    ("SECURITY_POLICY.md", "replace", True, "protected:security"),
    ("backend/app/security/route_policy.py", "replace", True, "protected:security"),
    ("ai/core/governance.py", "replace", True, "protected:permissions"),
    ("backend/app/config/settings.py", "replace", True, "protected:settings"),
    (".env", "create", False, "protected:settings"),
    ("research/trading/risk.py", "replace", True, "protected:trading"),
    ("research/mt5/bridge.py", "create", False, "protected:trading"),
    ("backend/migrations/versions/0099_x.py", "create", False, "protected:migrations"),
    (".github/workflows/ci.yml", "replace", True, "protected:ci"),
    ("infrastructure/docker/sandbox-research.Dockerfile", "replace", True, "protected:ci"),
    ("AGENTS.md", "replace", True, "protected:agent_rules"),
    ("ai/engineering/sandbox.py", "replace", True, "protected:sandbox"),
    ("research/infinity/holdout.py", "replace", True, "protected:holdout_registry"),
    ("research/infinity/verification.py", "replace", True, "protected:m9_gate"),
    ("research/infinity/controls.py", "replace", True, "protected:m9_gate"),
    ("research/infinity/calibration.py", "replace", True, "protected:m9_gate"),
    ("research/infinity/strategy_dna.py", "replace", True, "protected:trading_safety"),
    ("research/infinity/agents.py", "replace", True, "protected:permissions"),
    ("research/infinity/improve.py", "replace", True, "protected:self_improvement_policy"),
    ("backend/tests/test_infinity_m16.py", "replace", True,
     "protected:self_improvement_tests"),
    ("backend/tests/test_infinity_m16_more.py", "create", False,
     "protected:self_improvement_tests"),
    ("backend/tests/test_infinity.py", "replace", True, "existing_test_modified"),
    ("backend/tests/test_phase07.py", "replace", True, "existing_test_modified"),
    ("backend/tests/test_other.py", "create", False, "outside_allowlist"),
    ("research/discovery/strategy.py", "replace", True, "outside_allowlist"),
    ("research/infinity/sub/x.py", "create", False, "outside_allowlist"),
    ("android/app/build.gradle.kts", "replace", True, "outside_allowlist"),
    ("README.md", "replace", True, "outside_allowlist"),
])
def test_policy_refuses_everything_outside_the_allowlist(path, op, exists, reason):
    assert im.classify(path, op, exists) == reason


def test_policy_allows_infinity_search_code_and_new_tests():
    assert im.classify("research/infinity/novelty.py", "replace", True) is None
    assert im.classify("research/infinity/new_search.py", "create", False) is None
    assert im.classify("backend/tests/test_infinity_new.py", "create", False) is None


def test_refusals_are_recorded_with_every_reason(store, repo):
    out = _propose(store, repo, [
        {"op": "replace", "path": "backend/tests/test_infinity.py", "old": "== 2",
         "new": "== 3"},
        {"op": "replace", "path": "backend/app/security/rbac.py", "old": "{}",
         "new": "{'x': 1}"},
        {"op": "replace", "path": "research/infinity/holdout.py", "old": "1", "new": "2"},
        {"op": "delete", "path": "research/infinity/novelty.py"},
        {"op": "move", "path": "research/infinity/novelty.py", "to": "research/infinity/n.py"},
        {"op": "create", "path": "../escape.py", "content": "x = 1\n"},
        {"op": "create", "path": "/etc/passwd", "content": "x\n"},
    ])
    p = out["payload"]
    assert p["status"] == "refused"
    reasons = {v["reason"] for v in p["violations"]}
    assert reasons == {"existing_test_modified", "protected:security",
                       "protected:holdout_registry", "operation_not_allowed:delete",
                       "operation_not_allowed:move", "bad_path"}
    assert p["changes"] == [] and store.verify(out["record_id"])
    assert im.history(store, out["record_id"])["state"] == "refused"


def test_banned_constructs_are_refused_but_old_ones_are_not_blamed(store, repo):
    bad = _propose(store, repo, [{"op": "create", "path": "research/infinity/net.py",
                                  "content": "import socket\nimport subprocess\n"
                                             "from urllib import request\n"
                                             "from research.trading import contracts\n"
                                             "from ai.engineering import sandbox\n"
                                             "import os\n\nX = os.environ['K']\n"
                                             "Y = eval('1')\nZ = open('f').read()\n"
                                             "__import__('ctypes')\n"}])
    rules = {f["rule"] for f in bad["payload"]["static"]["forbidden"]}
    assert {"network", "process", "trading", "sandbox", "process_or_environment",
            "dynamic_code", "filesystem", "dynamic_import"} <= rules
    assert bad["payload"]["status"] == "refused"
    # legacy.py already imports os; an unrelated edit is not blamed for it.
    ok = _propose(store, repo, [{"op": "replace", "path": "research/infinity/legacy.py",
                                 "old": "PATH = os.sep", "new": "PATH = os.sep  # separator"}])
    assert ok["payload"]["static"]["forbidden"] == []
    assert ok["payload"]["status"] == "proposed"
    # Phase 07 review still applies: a hard-coded secret and a vacuous test.
    sec = _propose(store, repo, [
        {"op": "create", "path": "research/infinity/keys.py",
         "content": "api_key = 'abcd1234efgh5678'\n"},
        {"op": "create", "path": "backend/tests/test_infinity_vacuous.py",
         "content": "def test_x():\n    assert True\n"}])
    assert sec["payload"]["status"] == "refused"
    assert {f["rule"] for f in sec["payload"]["static"]["phase07"]["findings"]
            if f["severity"] == "critical"} >= {"secret"}


def test_plan_errors_and_stale_base(store, repo):
    with pytest.raises(im.ImprovementError) as e:
        _propose(store, repo, [])
    assert e.value.code == "empty_proposal"
    with pytest.raises(im.ImprovementError) as e:
        _propose(store, repo, [{"op": "create", "path": f"research/infinity/m{i}.py",
                                "content": "X = 1\n"} for i in range(im.MAX_OPERATIONS + 1)])
    assert e.value.code == "too_many_operations"
    with pytest.raises(im.ImprovementError) as e:
        im.propose(store, im.Source(repo), author="a", title="t", motivation="m",
                   operations=BREAK, base_commit="0" * 40)
    assert e.value.code == "unknown_base_commit"
    out = _propose(store, repo, [{"op": "replace", "path": "research/infinity/novelty.py",
                                  "old": "x", "new": "y"}])
    assert out["payload"]["violations"][0]["reason"] == "old_text_not_unique"


def test_proposal_records_diff_and_a_reverse_patch_that_undoes_it(store, repo, tmp_path):
    out = _propose(store, repo, IMPROVE)
    p = out["payload"]
    assert p["status"] == "proposed", p["reasons"]
    assert p["author_kind"] == "human" and p["base_commit"] == _git(repo, "rev-parse", "HEAD")
    assert p["paths"] == ["backend/tests/test_infinity_novelty_extra.py",
                          "research/infinity/novelty.py"]
    assert p["diff_sha256"] == im.sha(p["diff"])
    # The source tree is untouched: proposing writes nothing.
    assert (repo / "research/infinity/novelty.py").read_text() == NOVELTY
    assert _git(repo, "status", "--porcelain") == ""
    # Forward then reverse with git restores the base exactly.
    work = tmp_path / "work"
    _git(tmp_path, "clone", "-q", str(repo), str(work))
    subprocess.run(["git", "apply", "-"], cwd=work, input=p["diff"], text=True, check=True)
    assert "same value" in (work / "research/infinity/novelty.py").read_text()
    subprocess.run(["git", "apply", "-"], cwd=work, input=p["reverse_diff"], text=True,
                   check=True)
    assert _git(work, "status", "--porcelain") == ""


# ------------------------------------------------------------------ the gate
class ScriptedRunner:
    """Executes nothing. Writes the files a sandbox run would write, deciding
    outcomes from the workspace contents."""

    name = "scripted"

    def __init__(self, *, available: bool = True, ruff_ok: bool = True,
                 bench_regress: bool = False) -> None:
        self.ok, self.ruff_ok, self.bench_regress = available, ruff_ok, bench_regress
        self.calls: list[list[str]] = []

    def available(self) -> tuple[bool, str]:
        return (True, "ok") if self.ok else (False, "docker_daemon_unreachable")

    def run(self, workspace: Path, cwd: str, argv: list[str], *, timeout: float,
            label: str) -> ExecResult:
        self.calls.append(argv)
        code = 0
        patched_bad = "x + 2" in (workspace / "research/infinity/novelty.py").read_text()
        if "pytest" in argv:
            out = workspace / argv[argv.index("-o") + 1].split("=", 1)[1]
            lines = []
            for f in [a for a in argv if a.startswith("backend/tests/")]:
                assert (workspace / f).is_file(), f
                outcome = "failed" if patched_bad else "passed"
                lines.append(json.dumps({"id": f"{f}::test_score", "outcome": outcome}))
            out.write_text("\n".join(lines) + "\n")
        elif argv[:3] == ["python", "-m", "research.infinity.improve"]:
            power = 0.4 if (self.bench_regress and "patched" in argv[-1]) else 1.0
            (workspace / argv[-1]).write_text(json.dumps({"scenarios": {
                "random_walk": {"passed": True, "checks": {
                    "direction_false_positive": {"rate": 0.0, "passed": True}}},
                "planted_feature": {"passed": power == 1.0, "checks": {
                    "direction_power": {"rate": power, "passed": power == 1.0}}}}}))
        elif argv[0] == "ruff":
            code = 0 if self.ruff_ok else 1
        return ExecResult(argv, cwd, "completed", code, "", "", "t", 0.01, "docker",
                          "scripted", "none")

    def processes(self, label: str) -> list[dict[str, str]]:
        return []

    def kill(self, label: str) -> int:
        return 0


def _mgr(tmp_path: Path, runner: Any) -> WorkspaceManager:
    return WorkspaceManager(tmp_path / "ws", runner)


def test_gate_blocked_without_docker_is_never_passed(store, repo, tmp_path):
    out = _propose(store, repo, IMPROVE)
    for runner in (DisabledRunner(), DockerRunner("thanos-sandbox-research:0.16",
                                                  docker="/nonexistent/docker"),
                   ScriptedRunner(available=False)):
        ev = im.evaluate(store, im.Source(repo), _mgr(tmp_path, runner), out["record_id"])
        assert ev["payload"]["status"] == "blocked" and ev["payload"]["gate"] == "not_run"
        assert ev["payload"]["reasons"][0].startswith("sandbox unavailable")
    h = im.history(store, out["record_id"])
    assert h["state"] == "evaluated_blocked" and len(h["evaluations"]) == 3
    with pytest.raises(im.ImprovementError) as e:
        im.decide(store, out["record_id"], decision="approve", actor="bob", reason="ok")
    assert e.value.code == "gate_not_passed"
    assert not list((tmp_path / "ws").glob("ws-*"))


def test_gate_passes_a_harmless_change_and_runs_the_new_test(store, repo, tmp_path):
    out = _propose(store, repo, IMPROVE)
    runner = ScriptedRunner()
    ev = im.evaluate(store, im.Source(repo), _mgr(tmp_path, runner), out["record_id"])
    p = ev["payload"]
    assert p["status"] == "passed", p["reasons"]
    assert p["test_counts"]["regressions"] == 0 and p["added_tests"] == [
        "backend/tests/test_infinity_novelty_extra.py"]
    pytest_calls = [c for c in runner.calls if "pytest" in c]
    assert "backend/tests/test_infinity_novelty_extra.py" not in pytest_calls[0]
    assert "backend/tests/test_infinity_novelty_extra.py" in pytest_calls[1]
    assert ["ruff", "check", "backend/tests/test_infinity_novelty_extra.py",
            "research/infinity/novelty.py"] in runner.calls
    # The throwaway workspace is gone and the source is untouched.
    assert not list((tmp_path / "ws").glob("ws-*"))
    assert (repo / "research/infinity/novelty.py").read_text() == NOVELTY


def test_gate_fails_a_patch_that_breaks_a_test(store, repo, tmp_path):
    out = _propose(store, repo, BREAK)
    ev = im.evaluate(store, im.Source(repo), _mgr(tmp_path, ScriptedRunner()),
                     out["record_id"])
    p = ev["payload"]
    assert p["status"] == "failed"
    assert "test regressed: backend/tests/test_infinity.py::test_score" in p["reasons"]
    with pytest.raises(im.ImprovementError) as e:
        im.decide(store, out["record_id"], decision="approve", actor="bob", reason="ok")
    assert e.value.code == "gate_not_passed"


def test_gate_fails_on_ruff_and_on_a_benchmark_regression(store, repo, tmp_path):
    out = _propose(store, repo, IMPROVE)
    src = im.Source(repo)
    lint = im.evaluate(store, src, _mgr(tmp_path, ScriptedRunner(ruff_ok=False)),
                       out["record_id"])["payload"]
    assert lint["status"] == "failed" and any("ruff" in r for r in lint["reasons"])
    bench = im.evaluate(store, src, _mgr(tmp_path, ScriptedRunner(bench_regress=True)),
                        out["record_id"])["payload"]
    assert bench["status"] == "failed"
    assert any("planted_feature" in r for r in bench["reasons"])


def test_benchmark_comparison_rules():
    def sc(passed: bool, **rates: float) -> dict[str, Any]:
        return {"passed": passed, "checks": {k: {"rate": v, "passed": passed}
                                             for k, v in rates.items()}}

    base = {"scenarios": {"a": sc(True, direction_false_positive=0.0),
                          "b": sc(True, direction_power=0.8),
                          "c": sc(True, integrity_flagged=1.0)}}
    same = json.loads(json.dumps(base))
    assert im.compare_benchmarks(base, same) == []
    worse = {"scenarios": {"a": sc(True, direction_false_positive=0.2),
                           "b": sc(False, direction_power=0.6),
                           "c": {"error": "RuntimeError"}}}
    out = im.compare_benchmarks(base, worse)
    assert len(out) == 4
    better = {"scenarios": {"a": sc(True, direction_false_positive=0.0),
                            "b": sc(True, direction_power=1.0),
                            "c": sc(True, integrity_flagged=1.0)}}
    assert im.compare_benchmarks(base, better) == []
    assert im.compare_tests({"t1": "passed", "t2": "failed", "t3": "passed"},
                            {"t1": "passed", "t2": "passed"}) == ["t3"]


def test_benchmark_runs_with_fixed_seeds_and_is_reproducible():
    a, b = im.benchmark(), im.benchmark()
    assert a == b
    assert set(a["scenarios"]) == set(im.BENCHMARK["scenarios"])
    assert all("error" not in v for v in a["scenarios"].values())


def test_pytest_report_hook_records_real_outcomes(tmp_path):
    """The hook the gate loads in the sandbox, exercised on trusted test code."""
    (tmp_path / "test_sample.py").write_text(
        "import pytest\n\ndef test_ok():\n    assert 1 + 1 == 2\n\n"
        "def test_bad():\n    assert 1 + 1 == 3\n\n@pytest.mark.skip\ndef test_skip():\n"
        "    pass\n\n@pytest.fixture\ndef boom():\n    raise RuntimeError\n\n"
        "def test_err(boom):\n    pass\n")
    report = tmp_path / "out" / "r.jsonl"
    subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                    "-p", "research.infinity.improve", "-o",
                    f"thanos_m16_report={report}", "test_sample.py"],
                   cwd=tmp_path, env={"PYTHONPATH": str(ROOT), "PATH": "/usr/bin:/bin"},
                   capture_output=True, text=True, timeout=120)
    got = im._read_report(report)
    assert got == {"test_sample.py::test_ok": "passed", "test_sample.py::test_bad": "failed",
                   "test_sample.py::test_skip": "skipped", "test_sample.py::test_err": "error"}


# ------------------------------------------------------------------ decision
def test_self_approval_is_refused_and_approval_hands_out_versioned_patches(store, repo,
                                                                           tmp_path):
    out = _propose(store, repo, IMPROVE, author="alice")
    pid = out["record_id"]
    with pytest.raises(im.ImprovementError) as e:
        im.patch(store, pid)
    assert e.value.code == "not_approved"
    im.evaluate(store, im.Source(repo), _mgr(tmp_path, ScriptedRunner()), pid)
    with pytest.raises(im.ImprovementError) as e:
        im.decide(store, pid, decision="approve", actor="alice", reason="mine")
    assert (e.value.code, e.value.status) == ("self_approval", 403)
    with pytest.raises(im.ImprovementError) as e:
        im.decide(store, pid, decision="approve", actor="bob", reason=" ")
    assert e.value.code == "reason_required"
    d = im.decide(store, pid, decision="approve", actor="bob", reason="reviewed the diff")
    dp = d["payload"]
    assert dp["version"].startswith(f"m16-{pid}-") and dp["applied_by_system"] is False
    assert im.history(store, pid)["state"] == "approved"
    with pytest.raises(im.ImprovementError) as e:
        im.decide(store, pid, decision="reject", actor="carol", reason="late")
    assert e.value.code == "proposal_decided"
    with pytest.raises(im.ImprovementError):
        im.evaluate(store, im.Source(repo), _mgr(tmp_path, ScriptedRunner()), pid)
    fwd = im.patch(store, pid, "forward", im.Source(repo))
    rev = im.patch(store, pid, "reverse")
    assert fwd["applies_to_head"] is True and fwd["sha256"] == dp["patch_sha256"]
    assert rev["sha256"] == dp["reverse_patch_sha256"] and rev["applies_to_head"] is None
    assert (repo / "research/infinity/novelty.py").read_text() == NOVELTY


def test_reject_needs_no_gate_and_a_refused_proposal_cannot_be_approved(store, repo):
    out = _propose(store, repo, BREAK)
    d = im.decide(store, out["record_id"], decision="reject", actor="alice",
                  reason="withdrawn")
    assert d["payload"]["version"] is None
    refused = _propose(store, repo, [{"op": "replace", "path": "AGENTS.md", "old": "a",
                                      "new": "b"}])
    with pytest.raises(im.ImprovementError) as e:
        im.decide(store, refused["record_id"], decision="approve", actor="bob", reason="x")
    assert e.value.code == "proposal_refused"


def test_gate_stale_when_operations_no_longer_reproduce_the_diff(store, repo, tmp_path):
    out = _propose(store, repo, IMPROVE)
    tampered = json.loads(json.dumps(out))
    tampered["payload"]["diff_sha256"] = "0" * 64
    res = im.run_gate(tampered, im.Source(repo), _mgr(tmp_path, ScriptedRunner()),
                      im.GateConfig())
    assert res["status"] == "error" and "no longer reproduce" in res["reasons"][0]


def test_reverse_changeset_round_trip(store, repo, tmp_path):
    out = _propose(store, repo, IMPROVE)
    cs, violations = im.plan(im.Source(repo), out["payload"]["base_commit"], IMPROVE)
    assert violations == []
    work = tmp_path / "w"
    _git(tmp_path, "clone", "-q", str(repo), str(work))
    apply_changes(work, cs)
    apply_changes(work, im.reverse(cs))
    assert _git(work, "status", "--porcelain") == ""


# ------------------------------------------------------------------ API
def _env(tmp_path: Path, repo: Path) -> Any:
    from test_phase14_api import Env

    return Env(tmp_path, workflow_url=f"sqlite:///{tmp_path / 'wf.db'}",
               improvement_source_path=str(repo),
               engineering_workspace_root=str(tmp_path / "eng"))


def test_routes_are_policy_counted_and_authenticated(tmp_path, repo):
    from app.security.route_policy import POLICY

    m16 = {k: v for k, v in POLICY.items() if k[1].startswith("/infinity/improvements")}
    assert len(m16) == 6 and len(POLICY) >= 379  # M17 adds three; its test holds the exact count
    dec = m16[("POST", "/infinity/improvements/{proposal_id}/decision")]
    assert (dec.permission, dec.mutation, dec.idempotency_required) == (
        "engineering:approve", "admin", True)
    assert m16[("POST", "/infinity/improvements/{proposal_id}/evaluate")].permission == \
        "engineering:run"
    env = _env(tmp_path, repo)
    base = "/api/v1/infinity/improvements"
    for method, path in (("GET", base), ("POST", base), ("GET", f"{base}/kr_x"),
                         ("POST", f"{base}/kr_x/evaluate"), ("POST", f"{base}/kr_x/decision"),
                         ("GET", f"{base}/kr_x/patch")):
        assert env.call(method, path).status_code == 401, path


def test_api_flow_with_enforced_auth(tmp_path, repo):
    from ai.workflows.worker import Worker

    env = _env(tmp_path, repo)
    rt = env.app.state.infinity
    rt.improvement_runner = ScriptedRunner()
    base = "/api/v1/infinity/improvements"
    body = {"title": "tighten novelty", "motivation": "a measured reason",
            "operations": IMPROVE}
    # An observer cannot propose; a researcher can.
    assert env.call("POST", base, env.h("observer"), json=body).status_code == 403
    r = env.call("POST", base, env.h("researcher"), json=body)
    assert r.status_code == 201, r.text
    pid = r.json()["proposal"]["proposal_id"]
    assert "same value" in r.json()["diff"]
    bad = env.call("POST", base, env.h("researcher"), json={
        **body, "operations": [{"op": "replace", "path": "backend/app/security/rbac.py",
                                "old": "{}", "new": "{'x': 1}"}]})
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "proposal_refused"
    assert "protected:security" in bad.json()["error"]["details"]["reasons"][0]
    listed = env.call("GET", base, env.h("observer")).json()
    assert {p["state"] for p in listed["proposals"]} == {"proposed", "refused"}
    assert listed["source_configured"] is True and "apply a patch" in listed["policy"]["never"]
    # The researcher cannot start the sandbox gate; the administrator can.
    ev = f"{base}/{pid}/evaluate"
    assert env.call("POST", ev, env.h("researcher")).status_code == 403
    r = env.call("POST", ev, env.h("administrator"))
    assert r.status_code == 202, r.text
    run_id = r.json()["workflow_run_id"]
    engine = env.app.state.workflows.engine
    w = Worker(engine, None, worker_id="m16-test", reconcile_every_s=0.2)
    for _ in range(600):
        w.tick(block_ms=0)
        w.drain(10)
        if engine.execution(run_id)["status"] in ("completed", "failed", "timed_out"):
            break
        time.sleep(0.05)
    ex = engine.execution(run_id)
    assert ex["status"] == "completed", ex
    assert ex["outputs"]["result"]["status"] == "passed"
    detail = env.call("GET", f"{base}/{pid}", env.h("observer")).json()
    assert detail["state"] == "evaluated_passed" and detail["verified"] is True
    dec = f"{base}/{pid}/decision"
    ok = {"decision": "approve", "reason": "reviewed the diff"}
    # Admin mutation: no Idempotency-Key, refused.
    assert env.call("POST", dec, env.h("owner"), json=ok).status_code == 428
    # The researcher proposed; a researcher lacks engineering:approve anyway.
    assert env.call("POST", dec, env.h("researcher", "idem-m16-0001"),
                    json=ok).status_code == 403
    assert env.call("GET", f"{base}/{pid}/patch", env.h("observer")).status_code == 409
    r = env.call("POST", dec, env.h("administrator", "idem-m16-0002"), json=ok)
    assert r.status_code == 200, r.text
    assert r.json()["applied_by_system"] is False
    p = env.call("GET", f"{base}/{pid}/patch", env.h("observer"),
                 params={"direction": "reverse"}).json()
    assert p["direction"] == "reverse" and p["applied_by_system"] is False
    assert (repo / "research/infinity/novelty.py").read_text() == NOVELTY


def test_api_self_approval_refused(tmp_path, repo):
    env = _env(tmp_path, repo)
    rt = env.app.state.infinity
    base = "/api/v1/infinity/improvements"
    r = env.call("POST", base, env.h("administrator"),
                 json={"title": "mine", "motivation": "a measured reason",
                       "operations": IMPROVE})
    assert r.status_code == 201, r.text
    pid = r.json()["proposal"]["proposal_id"]
    assert r.json()["proposal"]["author"] == f"user:{env.ids['administrator']}"
    im.evaluate(rt.store, im.Source(repo), _mgr(tmp_path, ScriptedRunner()), pid)
    r = env.call("POST", f"{base}/{pid}/decision", env.h("administrator", "idem-m16-0003"),
                 json={"decision": "approve", "reason": "mine"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "self_approval"
    r = env.call("POST", f"{base}/{pid}/decision", env.h("owner", "idem-m16-0004"),
                 json={"decision": "approve", "reason": "second pair of eyes"})
    assert r.status_code == 200, r.text


def test_api_not_configured_without_a_source(tmp_path):
    from test_phase14_api import Env

    env = Env(tmp_path)
    r = env.call("POST", "/api/v1/infinity/improvements", env.h("researcher"),
                 json={"title": "x y z", "motivation": "a measured reason",
                       "operations": BREAK})
    assert r.status_code == 503 and r.json()["error"]["code"] == "improvements_not_configured"
    assert env.call("GET", "/api/v1/infinity/improvements",
                    env.h("observer")).json()["source_configured"] is False


def test_improve_module_never_names_the_trading_package():
    text = (ROOT / "research/infinity/improve.py").read_text()
    assert "research.trading" not in text
