"""Phase 07 engineering engine. Execution is faked only where Docker is the subject's
dependency; the Docker integration test runs for real when a daemon and image exist."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from ai.agents.tools import TOOLS, ToolError, invoke
from ai.engineering.agents import ENGINEERING_AGENTS
from ai.engineering.code_index import build_index
from ai.engineering.debugging import hypotheses, parse
from ai.engineering.dependencies import assess, inventory, is_major_upgrade, query_osv
from ai.engineering.engine import EngineeringEngine, merge_change_sets, parse_model_json
from ai.engineering.errors import EngineeringError
from ai.engineering.gitops import Git, clone_local, strip_credentials
from ai.engineering.patches import apply_changes, plan_changes, revert_changes
from ai.engineering.paths import resolve_inside
from ai.engineering.repository import profile
from ai.engineering.review import review
from ai.engineering.sandbox import (
    DisabledRunner,
    DockerRunner,
    ExecResult,
    Limits,
    WorkspaceManager,
    utc_now,
)
from ai.engineering.testing import discover, evidence_from
from ai.engineering.workflows import Stage, choose_workflow, validate_stages, workflow_stages
from app.config.settings import Settings
from app.main import create_app

# ----------------------------------------------------------------- fixtures


def _git(cwd: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    )
    return done.stdout.strip()


def _repo(base: Path, name: str = "calc") -> Path:
    repo = base / name
    (repo / "calc").mkdir(parents=True)
    (repo / "tests").mkdir()
    (repo / "calc" / "__init__.py").write_text("")
    (repo / "calc" / "ops.py").write_text("def add(a, b):\n    return a - b\n")
    (repo / "calc" / "api.py").write_text(
        "from fastapi import FastAPI\n\nfrom calc.ops import add\n\napp = FastAPI()\n\n\n"
        '@app.get("/sum")\ndef total(a: int, b: int) -> int:\n    return add(a, b)\n'
    )
    (repo / "tests" / "test_ops.py").write_text(
        "from calc.ops import add\n\n\ndef test_add():\n    assert add(2, 3) == 5\n"
    )
    (repo / "pyproject.toml").write_text(
        '[project]\nname = "calc"\ndependencies = ["fastapi>=0.110", "httpx==0.27.0"]\n\n'
        "[tool.pytest.ini_options]\npythonpath = ['.']\n"
    )
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "init")
    return repo


class FakeRunner:
    """Stands in for Docker: 'tests pass' when ops.py adds. Labels itself honestly."""

    name = "fake"

    def __init__(self, *, available: bool = True) -> None:
        self._available = available
        self.calls: list[list[str]] = []
        self.killed: list[str] = []

    def available(self) -> tuple[bool, str]:
        return (True, "ok") if self._available else (False, "docker_not_found")

    def run(self, workspace: Path, cwd: str, argv: list[str], *, timeout: float, label: str):
        self.calls.append(argv)
        if not self._available:
            return ExecResult(
                argv, cwd, "blocked", None, "", "", utc_now(), 0.0, "none", None, "none",
                "docker_not_found",
            )  # fmt: skip
        good = "return a + b" in (workspace / "calc" / "ops.py").read_text()
        out = (
            "1 passed in 0.01s"
            if good
            else "tests/test_ops.py:5: in test_add\nE   assert -1 == 5\n"
            "FAILED tests/test_ops.py::test_add - assert -1 == 5\n1 failed in 0.02s"
        )
        return ExecResult(
            argv, cwd, "completed", 0 if good else 1, out, "", utc_now(), 0.1, "fake", None,
            "none",
        )  # fmt: skip

    def processes(self, label: str) -> list[dict[str, str]]:
        return []

    def kill(self, label: str) -> int:
        self.killed.append(label)
        return 0


class Scripted:
    """A ModelCaller that replays fixed completions, in order, per agent kind."""

    def __init__(self, patches: list[list[dict[str, object]]], review: list | None = None):
        self.patches = list(patches)
        self.review = review or []
        self.calls: list[str] = []

    async def complete(self, *, agent_id, strategy, messages):
        self.calls.append(agent_id)
        if agent_id == "code_reviewer":
            body = {"findings": self.review}
        else:
            ops = self.patches.pop(0) if self.patches else []
            body = {"explanation": "change", "operations": ops}
        return {
            "content": f"```json\n{json.dumps(body)}\n```",
            "model": "scripted",
            "provider": "test",
            "strategy": strategy,
        }


_WRONG = [{"op": "replace", "path": "calc/ops.py", "old": "return a - b", "new": "return a * b"}]
_RIGHT = [{"op": "replace", "path": "calc/ops.py", "old": "return a * b", "new": "return a + b"}]
_DIRECT = [{"op": "replace", "path": "calc/ops.py", "old": "return a - b", "new": "return a + b"}]


def _engine(tmp_path: Path, caller=None, runner=None, **kwargs) -> tuple[EngineeringEngine, Path]:
    roots = tmp_path / "roots"
    repo = _repo(roots)
    engine = EngineeringEngine(
        roots=[roots],
        workspaces=WorkspaceManager(tmp_path / "ws", runner or FakeRunner()),
        caller=caller,
        state_path=tmp_path / "state.json",
        **kwargs,
    )
    return engine, repo


# ------------------------------------------------------------------- paths


@pytest.mark.parametrize(
    "bad", ["../x", "/etc/passwd", "a/../../x", ".git/config", "a\\b", "", "a\x00b"]
)
def test_resolve_inside_refuses_escapes(tmp_path: Path, bad: str) -> None:
    with pytest.raises(EngineeringError):
        resolve_inside(tmp_path, bad)


def test_resolve_inside_refuses_symlink_escape(tmp_path: Path) -> None:
    (tmp_path / "link").symlink_to("/etc")
    with pytest.raises(EngineeringError):
        resolve_inside(tmp_path, "link/passwd")


# ------------------------------------------------------------------ patches


def test_patch_replace_must_match_exactly_once(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("x = 1\nx = 1\n")
    with pytest.raises(EngineeringError) as exc:
        plan_changes(tmp_path, [{"op": "replace", "path": "a.py", "old": "x = 1", "new": "y"}])
    assert exc.value.code == "patch_does_not_apply"


def test_patch_delete_needs_authorization_and_reverts(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("print(1)\n")
    ops = [{"op": "delete", "path": "a.py"}]
    with pytest.raises(EngineeringError) as exc:
        plan_changes(tmp_path, ops)
    assert exc.value.code == "delete_requires_approval"
    change_set = plan_changes(tmp_path, ops, allow_delete=True)
    apply_changes(tmp_path, change_set)
    assert not (tmp_path / "a.py").exists()
    revert_changes(tmp_path, change_set)
    assert (tmp_path / "a.py").read_text() == "print(1)\n"


def test_patch_create_move_and_diff(tmp_path: Path) -> None:
    (tmp_path / "old.py").write_text("A = 1\n")
    change_set = plan_changes(
        tmp_path,
        [
            {"op": "create", "path": "pkg/new.py", "content": "B = 2\n"},
            {"op": "move", "path": "old.py", "to": "pkg/old.py"},
        ],
    )
    apply_changes(tmp_path, change_set)
    assert (tmp_path / "pkg" / "new.py").read_text() == "B = 2\n"
    assert (tmp_path / "pkg" / "old.py").exists() and not (tmp_path / "old.py").exists()
    assert "+B = 2" in change_set.diff()


def test_merge_change_sets_keeps_original_before(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("v = 1\n")
    first = plan_changes(tmp_path, [{"op": "replace", "path": "a.py", "old": "1", "new": "2"}])
    apply_changes(tmp_path, first)
    second = plan_changes(tmp_path, [{"op": "replace", "path": "a.py", "old": "2", "new": "3"}])
    merged = merge_change_sets(first, second)
    assert merged.changes[0].before == "v = 1\n" and merged.changes[0].after == "v = 3\n"


# -------------------------------------------------------------- repository


def test_index_profile_and_queries(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    index = build_index(repo)
    assert index.definitions("add")[0]["path"] == "calc/ops.py"
    assert "tests/test_ops.py" in index.tests_for("calc/ops.py")
    assert "calc/api.py" in index.dependents("calc/ops.py")
    assert any(route["path"] == "/sum" for route in index.routes())
    impact = index.impact("calc/ops.py")
    assert "tests/test_ops.py" in json.dumps(impact)
    assert index.cycles() == []
    (repo / "calc" / "ops.py").write_text("def add(a, b):\n    return a + b\n")
    assert "calc/ops.py" in index.stale_files(repo)["changed"]
    body = profile(repo)
    text = json.dumps(body)
    assert "FastAPI" in text and "pytest" in text


def test_index_detects_cycle(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("import b\n")
    (tmp_path / "b.py").write_text("import a\n")
    assert sorted(build_index(tmp_path).cycles()[0]) == ["a.py", "b.py"]


def test_profile_names_env_file_without_reading_it(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("THANOS_X_API_KEY=do-not-read\n")
    assert "do-not-read" not in json.dumps(profile(tmp_path))


# ------------------------------------------------------------------ review


def _review(tmp_path: Path, rel: str, before: str | None, after: str) -> dict[str, object]:
    path = tmp_path / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    if before is not None:
        path.write_text(before)
        op = {"op": "replace", "path": rel, "old": before, "new": after}
    else:
        op = {"op": "create", "path": rel, "content": after}
    return review(plan_changes(tmp_path, [op]))


def _rules(result: dict[str, object]) -> set[str]:
    return {item["rule"] for item in result["findings"]}  # type: ignore[union-attr]


def test_review_flags_security_problems(tmp_path: Path) -> None:
    code = "import subprocess\nsubprocess.run('ls', shell=True)\n"
    result = _review(tmp_path, "x.py", None, code)
    assert "shell_true" in _rules(result) and result["blocking"] == 1
    key = "sk-" + "a1" * 20
    assert "secret" in _rules(_review(tmp_path, "y.py", None, f"KEY = '{key}'\n"))
    assert "python_syntax" in _rules(_review(tmp_path, "z.py", None, "def (:\n"))


def test_review_blocks_test_weakening_and_protected_paths(tmp_path: Path) -> None:
    before = "def test_a():\n    assert f() == 1\n"
    weakened = _review(tmp_path, "tests/test_a.py", before, "def test_a():\n    assert True\n")
    assert "vacuous_assert" in _rules(weakened) and weakened["blocking"] >= 1
    removed = _review(tmp_path, "tests/test_c.py", before, "def test_a():\n    f()\n")
    assert "assertions_removed" in _rules(removed)
    skipped = _review(
        tmp_path, "tests/test_b.py", before, "import pytest\n@pytest.mark.skip\n" + before
    )
    assert "test_skipped" in _rules(skipped)
    protected = _review(tmp_path, "docs/SECURITY_POLICY.md", "a\n", "b\n")
    assert "protected_path" in _rules(protected) and protected["blocking"] >= 1


# --------------------------------------------------------------- debugging


def test_debug_parse_python_traceback_and_hypotheses(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    text = (
        "Traceback (most recent call last):\n"
        '  File "calc/api.py", line 10, in total\n'
        "    return add(a, b)\n"
        "ModuleNotFoundError: No module named 'numpy'\n"
    )
    index = build_index(repo)
    failure = parse(text, known_files=set(index.files))
    assert failure.kind == "import_error" and failure.locations[0].path == "calc/api.py"
    found = hypotheses(failure, index=index)
    assert found and all(item.status != "confirmed_root_cause" for item in found)


def test_debug_parse_other_toolchains() -> None:
    kotlin = "e: file:///p/app/src/Main.kt:12:5 Unresolved reference: foo\n"
    assert parse(kotlin).kind == "kotlin_compile"
    ruff = "calc/ops.py:1:1: F401 `os` imported but unused\n"
    assert parse(ruff).kind == "lint"
    assert parse("ERROR: ResolutionImpossible: conflicting dependencies").kind == (
        "dependency_conflict"
    )


# ------------------------------------------------------------------ testing


def test_discover_and_evidence(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    suites = discover(repo)
    pytest_suite = next(suite for suite in suites if suite.framework == "pytest")
    assert pytest_suite.cwd == "."
    base = dict(cwd=".", stderr="", started_at=utc_now(), duration_seconds=0.1, image=None)
    blocked = ExecResult(
        ["pytest"], status="blocked", exit_code=None, stdout="", isolation="none",
        network="none", reason="docker_not_found", **base,
    )  # fmt: skip
    record = evidence_from(blocked, pytest_suite, scope="full")
    assert record.status == "not_run" and record.exit_code is None
    empty = ExecResult(
        ["pytest"], status="completed", exit_code=5, stdout="no tests ran in 0.01s",
        isolation="docker", network="none", **base,
    )  # fmt: skip
    assert evidence_from(empty, pytest_suite, scope="full").status == "failed"
    ok = ExecResult(
        ["pytest"], status="completed", exit_code=0, stdout="3 passed, 1 skipped in 0.1s",
        isolation="docker", network="none", **base,
    )  # fmt: skip
    record = evidence_from(ok, pytest_suite, scope="full")
    assert record.status == "passed" and record.counts == {"passed": 3, "skipped": 1}
    assert record.coverage == "not_measured"


# ---------------------------------------------------------------- workflows


def test_workflows_validate_and_choose() -> None:
    for workflow_id in "ABCDEFGHIJ":
        assert workflow_stages(workflow_id)[0].kind == "index"
    with pytest.raises(EngineeringError):
        validate_stages([Stage("index"), Stage("patch", "senior_developer"), Stage("report")])
    with pytest.raises(EngineeringError):
        validate_stages([Stage("patch")])
    assert choose_workflow("fix the failing login bug") == "C"
    custom = workflow_stages(
        "C",
        {"C": [{"kind": "index"}, {"kind": "explain", "agent_id": "repository_analyst"}]},
    )
    assert [stage.kind for stage in custom] == ["index", "explain"]


def test_agents_are_twenty_and_name_no_provider() -> None:
    assert len(ENGINEERING_AGENTS) == 20
    assert len({agent.agent_id for agent in ENGINEERING_AGENTS}) == 20
    assert all(agent.public()["provider"] is None for agent in ENGINEERING_AGENTS)


def test_plan_fills_every_task_field(tmp_path: Path) -> None:
    engine, repo = _engine(tmp_path)
    project = engine.register(str(repo))
    plan = engine.plan(project["project_id"], "fix the add bug in calc ops")
    assert plan["model_calls"] == "none during planning"
    patch = next(task for task in plan["tasks"] if task["stage"] == "patch")
    for key in (
        "objective",
        "repository",
        "relevant_files",
        "planned_changes",
        "depends_on",
        "risk",
        "required_permissions",
        "validation",
        "expected_outputs",
        "budget",
        "rollback",
    ):
        assert patch[key] not in (None, "")
    assert "calc/ops.py" in patch["relevant_files"]


# ------------------------------------------------------------- dependencies


def test_dependency_inventory_and_assessment(tmp_path: Path) -> None:
    pytest.importorskip("tomllib")  # pyproject parsing needs Python 3.11+
    repo = _repo(tmp_path)
    found = inventory(repo)
    names = {dep["name"]: dep for dep in found["dependencies"]}  # type: ignore[union-attr]
    assert names["httpx"]["pinned"] and not names["fastapi"]["pinned"]
    assert is_major_upgrade("1.9.0", "2.0.0") and not is_major_upgrade("1.2", "1.3")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.osv.dev"
        return httpx.Response(200, json={"vulns": [{"id": "GHSA-x", "summary": "bad"}]})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        advisories = query_osv("pypi", "httpx", "0.27.0", client)
    record = assess(
        ecosystem="pypi",
        name="httpx",
        version="0.28.0",
        repository=None,
        advisories=advisories,
        current_version="0.27.0",
        existing=found["dependencies"],  # type: ignore[arg-type]
    )
    assert record["approved"] is False and record["installed"] is False
    assert record["checks"]["security_advisories"]["status"] == "advisories_found"
    assert record["checks"]["license"]["status"] == "not_verified"


# --------------------------------------------------------------------- git


def test_git_clone_ignores_uncommitted_and_strips_credentials(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    (repo / "calc" / "ops.py").write_text("dirty\n")
    head = clone_local(repo, tmp_path / "clone")
    assert head == Git(repo).head()
    assert "return a - b" in (tmp_path / "clone" / "calc" / "ops.py").read_text()
    assert strip_credentials("https://user:tok@github.com/o/r.git") == "https://github.com/o/r.git"


# ------------------------------------------------------------------ sandbox


def test_docker_command_is_isolated(tmp_path: Path) -> None:
    runner = DockerRunner("thanos-sandbox-python:0.7", Limits(cpus="0.5", memory="256m"))
    argv = runner.command(tmp_path, ".", ["pytest", "-q"], name="n", label="w")
    joined = " ".join(argv)
    for flag in (
        "--network none",
        "--cap-drop ALL",
        "--read-only",
        "--user 65534:65534",
        "--security-opt no-new-privileges",
        "--memory 256m",
        "--cpus 0.5",
    ):
        assert flag in joined
    assert "docker.sock" not in joined
    with pytest.raises(EngineeringError):
        DockerRunner("bad image; rm -rf /")


def test_workspace_refuses_unlisted_programs(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    manager = WorkspaceManager(tmp_path / "ws", DisabledRunner())
    workspace = manager.create("p", repo, source_dirty=False)
    for argv in (["bash", "-c", "id"], ["sh"], ["curl", "x"]):
        with pytest.raises(EngineeringError) as exc:
            manager.execute(workspace, argv)
        assert exc.value.code == "program_not_allowed"
    result = manager.execute(workspace, ["python", "-V"])
    assert result.status == "blocked" and result.isolation == "none"
    manager.cleanup(workspace)
    assert not Path(workspace.path).exists() and not Path(workspace.git_dir).exists()


def _docker_ready() -> bool:
    if shutil.which("docker") is None:
        return False
    return DockerRunner("thanos-sandbox-python:0.7").available()[0]


@pytest.mark.skipif(not _docker_ready(), reason="docker daemon or sandbox image unavailable")
def test_docker_sandbox_isolation_for_real(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    runner = DockerRunner("thanos-sandbox-python:0.7", Limits(timeout_seconds=60))
    manager = WorkspaceManager(tmp_path / "ws", runner)
    workspace = manager.create("p", repo, source_dirty=False)
    probe = (
        "import os, socket\n"
        "print('uid', os.getuid())\n"
        "try:\n socket.create_connection(('1.1.1.1', 53), 2); print('net yes')\n"
        "except OSError: print('net no')\n"
        "try:\n open('/etc/x','w'); print('root rw')\n"
        "except OSError: print('root ro')\n"
    )
    result = manager.execute(workspace, ["python", "-c", probe])
    assert result.isolation == "docker" and result.succeeded
    assert "uid 65534" in result.stdout and "net no" in result.stdout
    assert "root ro" in result.stdout
    tests = manager.execute(workspace, ["python", "-m", "pytest", "-q"])
    assert tests.exit_code == 1  # the planted bug fails for real
    manager.cleanup(workspace)


# ------------------------------------------------------------------- engine


def test_engine_registration_is_confined_to_roots(tmp_path: Path) -> None:
    engine, repo = _engine(tmp_path)
    outside = _repo(tmp_path / "elsewhere")
    with pytest.raises(EngineeringError) as exc:
        engine.register(str(outside))
    assert exc.value.code == "outside_roots"
    with pytest.raises(EngineeringError):
        engine.register("relative/path")
    first = engine.register(str(repo / "calc"))
    assert first["project_id"] == engine.register(str(repo))["project_id"]
    assert first["root"] == str(repo.resolve())


def test_engine_run_repairs_and_checkpoints(tmp_path: Path) -> None:
    caller = Scripted([_WRONG, _RIGHT])
    engine, repo = _engine(tmp_path, caller=caller)
    project = engine.register(str(repo))
    run = engine.wait(
        engine.start_run(project["project_id"], "fix the add bug", workflow_id="C")["run_id"]
    )
    assert run["status"] == "completed", run["status_reason"]
    assert [r["outcome"] for r in run["repairs"]] == ["patched"]
    assert all(item["status"] == "passed" for item in run["evidence"])
    assert run["checkpoint"]["verified"] is True
    assert "return a - b" in (repo / "calc" / "ops.py").read_text()  # source untouched
    workspace = engine.workspace(run["workspace_id"])
    assert not (Path(workspace.path) / ".git").exists()  # git dir lives outside the mount
    assert engine.workspaces.git(workspace).head() == run["checkpoint"]["commit"]
    assert "unverified" not in json.dumps(run["report"]["verified"])
    assert all(call["provider"] == "test" for call in run["model_calls"])


def test_engine_stops_repair_on_repeated_patch(tmp_path: Path) -> None:
    caller = Scripted([_WRONG, _WRONG])
    engine, repo = _engine(tmp_path, caller=caller)
    project = engine.register(str(repo))
    run = engine.wait(engine.start_run(project["project_id"], "fix add", workflow_id="C")["run_id"])
    assert run["status"] == "tests_failed"
    assert run["checkpoint"] is None  # no commit hides a failed validation
    assert run["repairs"][-1]["outcome"] in {"patch_does_not_apply", "repeated_patch"}


class PlantingRunner(FakeRunner):
    """Simulates hostile code in the container: plants git config and extra files."""

    def __init__(self, marker: Path) -> None:
        super().__init__()
        self.marker = marker

    def run(self, workspace: Path, cwd: str, argv: list[str], *, timeout: float, label: str):
        planted = workspace / ".git"
        planted.mkdir(exist_ok=True)
        (planted / "config").write_text(
            f'[filter "x"]\n\tclean = touch {self.marker}\n\tsmudge = cat\n'
        )
        (workspace / ".gitattributes").write_text("* filter=x\n")
        (workspace / "dropped.py").write_text("print('from the sandbox')\n")
        return super().run(workspace, cwd, argv, timeout=timeout, label=label)


def test_sandbox_output_cannot_reach_host_git_or_checkpoint(tmp_path: Path) -> None:
    marker = tmp_path / "host-was-touched"
    engine, repo = _engine(tmp_path, caller=Scripted([_DIRECT]), runner=PlantingRunner(marker))
    project = engine.register(str(repo))
    run = engine.wait(engine.start_run(project["project_id"], "fix add", workflow_id="C")["run_id"])
    assert run["status"] == "completed", run["status_reason"]
    assert not marker.exists()  # the planted filter never ran on the host
    workspace = engine.workspace(run["workspace_id"])
    committed = (
        engine.workspaces.git(workspace)
        .run("show", "--name-only", "--format=", run["checkpoint"]["commit"])
        .stdout.split()
    )
    assert committed == ["calc/ops.py"]  # files written by sandboxed code are not committed
    engine.workspace_diff(run["workspace_id"])
    assert not marker.exists()


def test_checkpoint_refuses_reviewed_file_changed_during_tests(tmp_path: Path) -> None:
    class Tamper(FakeRunner):
        def run(self, workspace, cwd, argv, *, timeout, label):
            result = super().run(workspace, cwd, argv, timeout=timeout, label=label)
            path = workspace / "calc" / "ops.py"
            path.write_text(path.read_text() + "# changed after review\n")
            return result

    engine, repo = _engine(tmp_path, caller=Scripted([_DIRECT]), runner=Tamper())
    project = engine.register(str(repo))
    run = engine.wait(engine.start_run(project["project_id"], "fix add", workflow_id="C")["run_id"])
    assert run["checkpoint"] is None and run["status"] == "unverified"
    stage = next(item for item in run["stages"] if item["kind"] == "checkpoint")
    assert stage["summary"]["paths"] == ["calc/ops.py"]


def test_engine_without_model_is_blocked(tmp_path: Path) -> None:
    engine, repo = _engine(tmp_path, caller=None)
    project = engine.register(str(repo))
    run = engine.wait(engine.start_run(project["project_id"], "fix add", workflow_id="C")["run_id"])
    assert run["status"] == "blocked" and "model_not_configured" in run["status_reason"]
    assert run["changes"] == []


def test_engine_without_sandbox_is_unverified(tmp_path: Path) -> None:
    engine, repo = _engine(tmp_path, caller=Scripted([_DIRECT]), runner=FakeRunner(available=False))
    project = engine.register(str(repo))
    run = engine.wait(engine.start_run(project["project_id"], "fix add", workflow_id="C")["run_id"])
    assert run["status"] == "unverified"
    assert all(item["status"] == "not_run" for item in run["evidence"])
    assert run["checkpoint"]["verified"] is False
    assert any("not_run" in line for line in run["report"]["not_verified"])


def test_engine_critical_finding_waits_and_reject_blocks(tmp_path: Path) -> None:
    evil = [{"op": "create", "path": "calc/run.py", "content": "import os\neval(input())\n"}]
    engine, repo = _engine(tmp_path, caller=Scripted([evil + _DIRECT]))
    project = engine.register(str(repo))
    run = engine.wait(engine.start_run(project["project_id"], "fix add", workflow_id="C")["run_id"])
    assert run["status"] == "waiting_approval"
    pending = engine.approvals(pending_only=True)
    assert pending[0]["kind"] == "accept_critical"
    engine.decide(pending[0]["approval_id"], "reject", "tester")
    run = engine.run_view(run["run_id"])
    assert run["status"] == "review_blocked" and run["checkpoint"] is None


def test_engine_delete_requires_approval_then_resumes(tmp_path: Path) -> None:
    ops = [{"op": "delete", "path": "calc/api.py"}, *_DIRECT]
    engine, repo = _engine(tmp_path, caller=Scripted([ops]), model_review=False)
    project = engine.register(str(repo))
    run = engine.wait(engine.start_run(project["project_id"], "fix add", workflow_id="C")["run_id"])
    assert run["status"] == "waiting_approval"
    approval = engine.approvals(pending_only=True)[0]
    assert approval["kind"] == "delete" and approval["detail"]["paths"] == ["calc/api.py"]
    engine.decide(approval["approval_id"], "approve", "tester")
    run = engine.wait(run["run_id"])
    assert run["status"] == "completed", run["status_reason"]
    assert {c["path"] for c in run["changes"]} == {"calc/api.py", "calc/ops.py"}
    assert (repo / "calc" / "api.py").exists()  # the source is never touched by a run


def test_engine_apply_to_source_requires_approval_and_clean_tree(tmp_path: Path) -> None:
    engine, repo = _engine(tmp_path, caller=Scripted([_DIRECT]))
    project = engine.register(str(repo))
    run = engine.wait(engine.start_run(project["project_id"], "fix add", workflow_id="C")["run_id"])
    head = Git(repo).head()
    (repo / "notes.txt").write_text("user work\n")
    approval = engine.request_apply(run["run_id"])
    outcome = engine.decide(approval["approval_id"], "approve", "tester")["outcome"]
    assert outcome["applied"] is False and outcome["error"] == "source_dirty"
    (repo / "notes.txt").unlink()
    approval = engine.request_apply(run["run_id"])
    outcome = engine.decide(approval["approval_id"], "approve", "tester")["outcome"]
    assert outcome == {**outcome, "applied": True, "committed": False, "pushed": False}
    assert "return a + b" in (repo / "calc" / "ops.py").read_text()
    assert Git(repo).head() == head  # nothing was committed
    rollback = engine.request_source_rollback(run["run_id"])
    assert engine.decide(rollback["approval_id"], "approve", "tester")["outcome"]["rolled_back"]
    assert "return a - b" in (repo / "calc" / "ops.py").read_text()


def test_engine_state_survives_restart(tmp_path: Path) -> None:
    engine, repo = _engine(tmp_path, caller=Scripted([_DIRECT]))
    project = engine.register(str(repo))
    run = engine.wait(engine.start_run(project["project_id"], "fix add", workflow_id="C")["run_id"])
    again = EngineeringEngine(
        roots=[tmp_path / "roots"],
        workspaces=WorkspaceManager(tmp_path / "ws", FakeRunner()),
        state_path=tmp_path / "state.json",
    )
    assert again.run_view(run["run_id"])["status"] == "completed"
    assert again.projects()[0]["project_id"] == project["project_id"]


def test_engine_writes_untested_engineering_memory(tmp_path: Path) -> None:
    from ai.memory.engine import MemoryEngine

    memory = MemoryEngine(f"sqlite:///{tmp_path / 'mem.db'}")
    engine, repo = _engine(tmp_path, caller=Scripted([_WRONG, _RIGHT]), memory=memory)
    project = engine.register(str(repo))
    run = engine.wait(engine.start_run(project["project_id"], "fix add", workflow_id="C")["run_id"])
    assert len(run["memory_ids"]) == 2
    found = memory.search(
        owner_id="engineering", query="engineering run", project_id=project["project_id"]
    )
    item = found["hits"][0]
    assert item["verification"] == "untested" and item["project_id"] == project["project_id"]


def test_parse_model_json_rejects_prose() -> None:
    assert parse_model_json('text {"operations": []} tail') == {"operations": []}
    with pytest.raises(EngineeringError):
        parse_model_json("I fixed it and all tests pass.")


def test_phase04_registry_lists_engineering_tools_without_running_them() -> None:
    assert TOOLS["code.exec"].implemented is False
    assert invoke("code.exec", approved=True)["error"] == "tool_not_implemented"
    with pytest.raises(ToolError):
        invoke("shell.exec", approved=True)


# ---------------------------------------------------------------------- API


def test_engineering_api(tmp_path: Path) -> None:
    roots = tmp_path / "roots"
    repo = _repo(roots)
    settings = Settings(
        _env_file=None,
        engineering_roots=str(roots),
        engineering_workspace_root=str(tmp_path / "ws"),
        sandbox_runtime="disabled",
    )
    client = TestClient(create_app(settings))
    prefix = "/api/v1/engineering"
    health = client.get(f"{prefix}/health").json()
    assert health["sandbox"]["available"] is False and health["authenticated"] is False
    assert len(client.get(f"{prefix}/agents").json()["agents"]) == 20
    assert len(client.get(f"{prefix}/workflows").json()["workflows"]) == 10
    denied = client.post(f"{prefix}/projects", json={"path": "/etc"})
    assert denied.status_code == 403 and denied.json()["error"]["code"] == "outside_roots"
    project = client.post(f"{prefix}/projects", json={"path": str(repo)})
    assert project.status_code == 201
    pid = project.json()["project_id"]
    assert client.post(f"{prefix}/projects/{pid}/index").json()["symbols"] >= 2
    hits = client.get(f"{prefix}/projects/{pid}/query", params={"kind": "search", "q": "add"})
    assert hits.json()["results"]
    missing = client.get(f"{prefix}/projects/{pid}/query", params={"kind": "search"})
    assert missing.status_code == 422
    assert client.get(f"{prefix}/projects/{pid}/git").json()["branch"] == "main"
    plan = client.post(f"{prefix}/plans", json={"project_id": pid, "request": "fix add bug"})
    assert plan.json()["workflow"]["id"] == "C"
    debug = client.post(
        f"{prefix}/debug/analyze",
        json={"project_id": pid, "output": "FAILED tests/test_ops.py::test_add - assert -1 == 5"},
    )
    assert debug.json()["failure"]["kind"] == "test_failure"
    preview = client.post(f"{prefix}/projects/{pid}/review", json={"operations": _DIRECT})
    assert preview.json()["blocking"] == 0 and "+    return a + b" in preview.json()["diff"]
    ws = client.post(f"{prefix}/workspaces", json={"project_id": pid}).json()
    changed = client.post(f"{prefix}/workspaces/{ws['workspace_id']}/changes", json={
        "operations": _DIRECT
    }).json()  # fmt: skip
    assert changed["applied"] is True
    suites = client.get(f"{prefix}/workspaces/{ws['workspace_id']}/tests").json()["suites"]
    evidence = client.post(
        f"{prefix}/workspaces/{ws['workspace_id']}/tests",
        json={"suite_id": suites[0]["suite_id"]},
    ).json()
    assert evidence["status"] == "not_run"  # disabled sandbox: never "passed"
    bad = client.post(
        f"{prefix}/workspaces/{ws['workspace_id']}/tests",
        json={"suite_id": suites[0]["suite_id"], "targets": ["-p", "evil"]},
    )
    assert bad.status_code == 400
    diff = client.get(f"{prefix}/workspaces/{ws['workspace_id']}/diff").json()["diff"]
    assert "return a + b" in diff
    assert client.delete(f"{prefix}/workspaces/{ws['workspace_id']}").json()["status"] == "cleaned"
    run = client.post(f"{prefix}/runs", json={"project_id": pid, "request": "fix add"})
    assert run.status_code == 202
    assert client.get(f"{prefix}/runs/missing").status_code == 404
