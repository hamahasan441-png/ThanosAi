"""The engineering engine: projects, indexes, runs, approvals, and workspaces.

A run executes the planned stages against a private clone of the project.
The source checkout is read for registration and indexing and is written only
by an approved ``apply_to_source``, which never commits or pushes. Model work
goes through the Phase 04 ``ModelCaller`` (the Phase 03 gateway and router).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import tempfile
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from ai.core.prompts import wrap_untrusted
from ai.engineering.agents import PATCH_OUTPUT, REVIEW_OUTPUT
from ai.engineering.agents import by_id as agents_by_id
from ai.engineering.code_index import RepoIndex, build_index
from ai.engineering.debugging import hypotheses, parse
from ai.engineering.dependencies import inventory
from ai.engineering.errors import EngineeringError
from ai.engineering.gitops import Git, strip_credentials
from ai.engineering.patches import ChangeSet, FileChange, apply_changes, plan_changes
from ai.engineering.paths import resolve_inside
from ai.engineering.repository import profile
from ai.engineering.review import SEVERITIES, Finding, review, summarize
from ai.engineering.sandbox import (
    Workspace,
    WorkspaceManager,
    share_with_sandbox,
    utc_now,
)
from ai.engineering.testing import Suite, TestEvidence, discover, evidence_from, select_python_tests
from ai.engineering.workflows import WORKFLOWS
from ai.engineering.workflows import plan as make_plan

RUN_STATUSES = (
    "planned",
    "running",
    "waiting_approval",
    "review_blocked",
    "tests_failed",
    "unverified",
    "completed",
    "failed",
    "cancelled",
    "blocked",
)
_FINAL = {"review_blocked", "tests_failed", "unverified", "completed", "failed", "cancelled"}
_FINAL_WITH_BLOCKED = _FINAL | {"blocked"}
APPROVAL_KINDS = ("proceed", "delete", "accept_critical", "apply_to_source", "rollback_source")
_MODEL_GAPS = {"provider_not_configured", "no_eligible_model", "model_not_configured"}
MAX_REPAIRS = 2
MAX_ACTIVE_RUNS = 2
_RUN_CAP = 200
_CONTEXT_FILE_BYTES = 12_000
_CONTEXT_FILES = 8
_INSTRUCTION_FILES = ("AGENTS.md", "CLAUDE.md", ".github/copilot-instructions.md")
_JSON_BLOCK = re.compile(r"\{.*\}", re.S)


@dataclass
class Project:
    project_id: str
    name: str
    root: str
    remote: str | None
    registered_at: str

    def as_dict(self) -> dict[str, object]:
        return dict(self.__dict__)


@dataclass
class _Cached:
    index: RepoIndex
    head: str | None


@dataclass
class _Live:
    """In-memory state of a run that is not persisted (it is rebuilt or discarded)."""

    change_set: ChangeSet = field(default_factory=ChangeSet)
    index: RepoIndex | None = None
    cancel: threading.Event = field(default_factory=threading.Event)


def _project_id(toplevel: Path) -> str:
    return hashlib.sha256(str(toplevel).encode("utf-8")).hexdigest()[:12]


def _patch_hash(operations: list[dict[str, object]]) -> str:
    return hashlib.sha256(json.dumps(operations, sort_keys=True).encode()).hexdigest()[:16]


def parse_model_json(content: object) -> dict[str, object]:
    """Read the first JSON object in a completion. Fenced or prose-wrapped JSON is accepted."""

    if not isinstance(content, str) or not content.strip():
        raise EngineeringError("model_output_invalid", "the model returned no content", 502)
    text = content.strip()
    candidates = [text]
    match = _JSON_BLOCK.search(text)
    if match:
        candidates.append(match.group(0))
    for candidate in candidates:
        try:
            value = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return value
    raise EngineeringError("model_output_invalid", "the model output is not a JSON object", 502)


def _operations(payload: dict[str, object]) -> list[dict[str, object]]:
    ops = payload.get("operations")
    if not isinstance(ops, list) or not ops or not all(isinstance(op, dict) for op in ops):
        raise EngineeringError("model_output_invalid", "the model returned no operations", 502)
    return ops  # type: ignore[return-value]


def _inside_or_none(root: Path, rel: str) -> Path | None:
    """Resolve ``rel`` under ``root``; None when it escapes, even through a symlinked parent."""

    try:
        return resolve_inside(root, rel)
    except EngineeringError:
        return None


def _drifted(root: Path, change_set: ChangeSet) -> list[str]:
    """Paths whose bytes on disk no longer match the reviewed change set."""

    out = []
    for change in change_set.changes:
        path = root / change.path
        if path.is_symlink():
            out.append(change.path)
            continue
        if change.after is None:
            if path.exists():
                out.append(change.path)
            continue
        try:
            current = path.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            out.append(change.path)
            continue
        if current != change.after:
            out.append(change.path)
    return out


def merge_change_sets(first: ChangeSet, second: ChangeSet) -> ChangeSet:
    """Combine two applied change sets into one from the original to the latest state."""

    by_path: dict[str, FileChange] = {change.path: change for change in first.changes}
    for change in second.changes:
        earlier = by_path.get(change.path)
        if earlier is None:
            by_path[change.path] = change
            continue
        before = earlier.before
        if before is None and change.after is None:
            del by_path[change.path]
            continue
        action = "create" if before is None else "delete" if change.after is None else "modify"
        by_path[change.path] = FileChange(
            change.path, action, before, change.after, earlier.moved_from
        )
    return ChangeSet([c for c in by_path.values() if c.before != c.after])


class EngineeringEngine:
    def __init__(
        self,
        *,
        roots: list[Path],
        workspaces: WorkspaceManager,
        caller: object | None = None,
        memory: object | None = None,
        state_path: Path | None = None,
        memory_owner: str = "engineering",
        model_review: bool = True,
    ) -> None:
        self.roots = [root.resolve() for root in roots]
        self.workspaces = workspaces
        self.caller = caller
        self.memory = memory
        self.state_path = state_path
        self.memory_owner = memory_owner
        self.model_review = model_review
        self._lock = threading.RLock()
        self._projects: dict[str, Project] = {}
        self._runs: dict[str, dict[str, object]] = {}
        self._approvals: dict[str, dict[str, object]] = {}
        self._workspaces: dict[str, Workspace] = {}
        self._indexes: dict[str, _Cached] = {}
        self._live: dict[str, _Live] = {}
        self._threads: dict[str, threading.Thread] = {}
        self._load()

    # ------------------------------------------------------------------ health

    def health(self) -> dict[str, object]:
        ok, reason = self.workspaces.runner.available()
        return {
            "roots_configured": bool(self.roots),
            "projects": len(self._projects),
            "sandbox": {
                "runtime": self.workspaces.runner.name,
                "available": ok,
                "reason": None if ok else reason,
                "network": "none",
            },
            "model_caller": "configured" if self.caller is not None else "not_configured",
            "memory": "configured" if self.memory is not None else "not_configured",
            "persistence": "file" if self.state_path else "memory_only",
            "index_languages": ["Python"],
            "authenticated": False,
        }

    # ---------------------------------------------------------------- projects

    def _inside_roots(self, path: Path) -> bool:
        return any(path == root or root in path.parents for root in self.roots)

    def register(self, raw_path: str) -> dict[str, object]:
        if not self.roots:
            raise EngineeringError(
                "roots_not_configured", "THANOS_ENGINEERING_ROOTS is not set", 503
            )
        candidate = Path(raw_path).expanduser()
        if not candidate.is_absolute():
            raise EngineeringError("bad_path", "an absolute path is required")
        resolved = candidate.resolve()
        if not self._inside_roots(resolved):
            raise EngineeringError("outside_roots", "the path is outside the allowed roots", 403)
        if not resolved.is_dir():
            raise EngineeringError("not_found", "the directory does not exist", 404)
        git = Git(resolved)
        if not git.is_repository():
            raise EngineeringError("not_a_repository", "the directory is not a git repository")
        toplevel = git.toplevel().resolve()
        if not self._inside_roots(toplevel):
            raise EngineeringError("outside_roots", "the repository root is outside the roots", 403)
        project_id = _project_id(toplevel)
        with self._lock:
            existing = self._projects.get(project_id)
            if existing is None:
                remote = Git(toplevel).remote_url()
                existing = Project(
                    project_id,
                    toplevel.name,
                    str(toplevel),
                    strip_credentials(remote) if remote else None,
                    utc_now(),
                )
                self._projects[project_id] = existing
                self._save()
        return self.project(project_id)

    def _project(self, project_id: str) -> Project:
        with self._lock:
            project = self._projects.get(project_id)
        if project is None:
            raise EngineeringError("project_not_found", "project is not registered", 404)
        return project

    def _root(self, project: Project) -> Path:
        root = Path(project.root)
        if not root.is_dir() or not self._inside_roots(root.resolve()):
            raise EngineeringError("project_unavailable", "the project directory is gone", 410)
        return root

    def project(self, project_id: str) -> dict[str, object]:
        project = self._project(project_id)
        git = Git(self._root(project))
        status = git.status()
        body = project.as_dict()
        body.update(
            {
                "head": git.head(),
                "branch": git.branch(),
                "dirty": bool(status),
                "uncommitted": len(status),
                "index": self._index_state(project),
            }
        )
        return body

    def projects(self) -> list[dict[str, object]]:
        with self._lock:
            ids = sorted(self._projects)
        out = []
        for project_id in ids:
            try:
                out.append(self.project(project_id))
            except EngineeringError as exc:
                body = self._projects[project_id].as_dict()
                body["error"] = exc.code
                out.append(body)
        return out

    def forget(self, project_id: str) -> None:
        """Unregister a project. Files on disk are never touched."""

        with self._lock:
            self._project(project_id)
            if any(
                run["project_id"] == project_id and run["status"] not in _FINAL_WITH_BLOCKED
                for run in self._runs.values()
            ):
                raise EngineeringError("project_busy", "a run is active for this project", 409)
            del self._projects[project_id]
            self._indexes.pop(project_id, None)
            self._save()

    def instructions(self, project_id: str) -> dict[str, object]:
        """Project instruction files, returned as untrusted text."""

        root = self._root(self._project(project_id))
        found = []
        for rel in _INSTRUCTION_FILES:
            path = _inside_or_none(root, rel)
            if path is not None and path.is_file():
                text = path.read_text(encoding="utf-8", errors="replace")[:20_000]
                found.append({"path": rel, "content": wrap_untrusted(text), "trust": "untrusted"})
        return {"project_id": project_id, "files": found}

    def profile(self, project_id: str) -> dict[str, object]:
        project = self._project(project_id)
        root = self._root(project)
        git = Git(root)
        info = {
            "head": git.head(),
            "branch": git.branch(),
            "remote": project.remote,
            "dirty": not git.is_clean(),
            "recent_commits": git.log(5),
        }
        return profile(root, git=info)

    # ------------------------------------------------------------------- index

    def _index_state(self, project: Project) -> dict[str, object]:
        cached = self._indexes.get(project.project_id)
        if cached is None:
            return {"status": "not_built"}
        return {
            "status": "built",
            "commit": cached.head,
            "built_at": cached.index.built_at,
        }

    def index(self, project_id: str, *, refresh: bool = False) -> RepoIndex:
        project = self._project(project_id)
        root = self._root(project)
        head = Git(root).head()
        with self._lock:
            cached = self._indexes.get(project_id)
        if (
            cached
            and not refresh
            and cached.head == head
            and not any(cached.index.stale_files(root).values())
        ):
            return cached.index
        built = build_index(root, commit=head)
        with self._lock:
            self._indexes[project_id] = _Cached(built, head)
        return built

    def index_summary(self, project_id: str, *, refresh: bool = False) -> dict[str, object]:
        project = self._project(project_id)
        built = self.index(project_id, refresh=refresh)
        body = built.summary()
        body["stale"] = built.stale_files(self._root(project))
        return body

    def query(self, project_id: str, kind: str, argument: str = "") -> object:
        built = self.index(project_id)
        if kind == "search":
            return built.search(argument, limit=20)
        if kind == "impact":
            return built.impact(argument)
        if kind == "definitions":
            return built.definitions(argument)
        if kind == "callers":
            return built.callers(argument)
        if kind == "cycles":
            return built.cycles()
        if kind == "duplicates":
            return built.duplicates()
        if kind == "dead_code":
            return built.dead_code_candidates()
        if kind == "routes":
            return built.routes()
        if kind == "models":
            return built.models()
        if kind == "tests_for":
            return built.tests_for(argument)
        raise EngineeringError("bad_query", f"query {kind} is not supported")

    def git_view(self, project_id: str) -> dict[str, object]:
        git = Git(self._root(self._project(project_id)))
        return {
            "head": git.head(),
            "branch": git.branch(),
            "status": git.status(),
            "branches": git.branches(),
            "log": git.log(20),
            "writes": "never: no commit, push, reset, or branch deletion on the source",
        }

    def dependencies(self, project_id: str) -> dict[str, object]:
        return inventory(self._root(self._project(project_id)))

    def debug(self, project_id: str | None, text: str) -> dict[str, object]:
        built = self.index(project_id) if project_id else None
        failure = parse(text, known_files=set(built.files) if built else None)
        return {
            "failure": failure.as_dict(),
            "hypotheses": [item.as_dict() for item in hypotheses(failure, index=built)],
            "note": "Hypotheses are not confirmed until a fix is verified by an executed test.",
        }

    def preview_review(
        self, project_id: str, operations: list[dict[str, object]]
    ) -> dict[str, object]:
        """Validate and review operations against the source without writing anything."""

        root = self._root(self._project(project_id))
        change_set = plan_changes(root, operations, allow_delete=True)
        return {"diff": change_set.diff(), "changes": change_set.records(), **review(change_set)}

    # -------------------------------------------------------------- workspaces

    def create_workspace(self, project_id: str) -> Workspace:
        project = self._project(project_id)
        root = self._root(project)
        workspace = self.workspaces.create(project_id, root, source_dirty=not Git(root).is_clean())
        with self._lock:
            self._workspaces[workspace.workspace_id] = workspace
            self._save()
        return workspace

    def workspace(self, workspace_id: str) -> Workspace:
        with self._lock:
            workspace = self._workspaces.get(workspace_id)
        if workspace is None:
            raise EngineeringError("workspace_not_found", "workspace does not exist", 404)
        return workspace

    def workspace_view(self, workspace_id: str) -> dict[str, object]:
        workspace = self.workspace(workspace_id)
        body = workspace.public()
        body["usage"] = self.workspaces.usage(workspace)
        if workspace.status == "ready":
            git = self.workspaces.git(workspace)
            body["head"] = git.head()
            body["changed_files"] = git.changed_files(workspace.base_commit)
        return body

    def workspace_list(self) -> list[dict[str, object]]:
        with self._lock:
            items = list(self._workspaces.values())
        return [item.public() for item in items]

    def _workspace_busy(self, workspace_id: str) -> bool:
        return any(
            run.get("workspace_id") == workspace_id and run["status"] not in _FINAL_WITH_BLOCKED
            for run in self._runs.values()
        )

    def cleanup_workspace(self, workspace_id: str) -> dict[str, object]:
        workspace = self.workspace(workspace_id)
        with self._lock:
            if self._workspace_busy(workspace_id):
                raise EngineeringError("workspace_busy", "a run is using this workspace", 409)
        self.workspaces.cleanup(workspace)
        with self._lock:
            self._save()
        return workspace.public()

    def workspace_change(
        self,
        workspace_id: str,
        operations: list[dict[str, object]],
        *,
        allow_delete: bool = False,
    ) -> dict[str, object]:
        """Operator-supplied operations, applied in a workspace after static review."""

        workspace = self.workspace(workspace_id)
        if self._workspace_busy(workspace_id):
            raise EngineeringError("workspace_busy", "a run is using this workspace", 409)
        root = self.workspaces.root(workspace)
        change_set = plan_changes(root, operations, allow_delete=allow_delete)
        result = review(change_set)
        if result["blocking"]:
            return {"applied": False, "diff": change_set.diff(), **result}
        apply_changes(root, change_set)
        share_with_sandbox(root)
        workspace.history.append(
            {"change": change_set.records(), "applied_at": utc_now(), "source": "operator"}
        )
        with self._lock:
            self._save()
        return {
            "applied": True,
            "diff": change_set.diff(),
            "changes": change_set.records(),
            **result,
        }

    def workspace_diff(self, workspace_id: str) -> str:
        workspace = self.workspace(workspace_id)
        git = self.workspaces.git(workspace)
        git.run("add", "-A", "--intent-to-add")
        return git.diff(workspace.base_commit)

    def workspace_reset(self, workspace_id: str) -> dict[str, object]:
        """Discard every change in the workspace and return it to its base commit."""

        workspace = self.workspace(workspace_id)
        if self._workspace_busy(workspace_id):
            raise EngineeringError("workspace_busy", "a run is using this workspace", 409)
        root = self.workspaces.root(workspace)
        git = self.workspaces.git(workspace)
        git.run("checkout", "--quiet", "-B", workspace.branch, workspace.base_commit)
        git.run("reset", "--quiet", "--hard", workspace.base_commit)
        git.run("clean", "-fdq")
        share_with_sandbox(root)
        workspace.history.append({"reset_to": workspace.base_commit, "at": utc_now()})
        with self._lock:
            self._save()
        return workspace.public()

    def suites(self, workspace_id: str) -> list[dict[str, object]]:
        root = self.workspaces.root(self.workspace(workspace_id))
        return [suite.as_dict() for suite in discover(root)]

    def run_suite(
        self,
        workspace_id: str,
        suite_id: str,
        *,
        targets: list[str] | None = None,
        timeout: float = 600.0,
    ) -> dict[str, object]:
        workspace = self.workspace(workspace_id)
        root = self.workspaces.root(workspace)
        suite = next((s for s in discover(root) if s.suite_id == suite_id), None)
        if suite is None:
            raise EngineeringError("suite_not_found", "suite was not discovered", 404)
        argv = list(suite.argv)
        scope = "full"
        if targets:
            if suite.framework != "pytest":
                raise EngineeringError("bad_targets", "targets are supported for pytest only")
            base = root if suite.cwd == "." else resolve_inside(root, suite.cwd)
            for target in targets:
                # A target is a test path or node id, never an option such as -p or --rootdir.
                if not target or target.startswith("-"):
                    raise EngineeringError("bad_targets", "targets are test paths only")
                resolve_inside(base, target.split("::", 1)[0])
            argv.extend(targets)
            scope = "targeted"
        result = self.workspaces.execute(workspace, argv, cwd=suite.cwd, timeout=timeout)
        with self._lock:
            self._save()
        return evidence_from(result, suite, scope=scope).as_dict()

    # -------------------------------------------------------------------- runs

    def plan(
        self,
        project_id: str,
        request: str,
        *,
        workflow_id: str | None = None,
        overrides: dict[str, list[dict[str, str]]] | None = None,
    ) -> dict[str, object]:
        project = self.project(project_id)
        return make_plan(
            request,
            project=project,
            index=self.index(project_id),
            workflow_id=workflow_id,
            overrides=overrides,
        )

    def start_run(
        self,
        project_id: str,
        request: str,
        *,
        workflow_id: str | None = None,
        overrides: dict[str, list[dict[str, str]]] | None = None,
        allow_delete: bool = False,
    ) -> dict[str, object]:
        plan = self.plan(project_id, request, workflow_id=workflow_id, overrides=overrides)
        with self._lock:
            active = sum(
                1 for run in self._runs.values() if run["status"] in {"planned", "running"}
            )
            if active >= MAX_ACTIVE_RUNS:
                raise EngineeringError("too_many_runs", "two runs are already active", 429)
            run_id = uuid.uuid4().hex[:12]
            now = utc_now()
            run: dict[str, object] = {
                "run_id": run_id,
                "project_id": project_id,
                "request": plan["request"],
                "plan": plan,
                "status": "planned",
                "status_reason": None,
                "created_at": now,
                "updated_at": now,
                "cursor": 0,
                "workspace_id": None,
                "base_commit": None,
                "allow_delete": allow_delete,
                "granted": [],
                "stages": [],
                "context": {},
                "changes": [],
                "diff": "",
                "patch_hashes": [],
                "failure_signatures": [],
                "repairs": [],
                "evidence": [],
                "baseline": [],
                "review": None,
                "model_calls": [],
                "checkpoint": None,
                "approvals": [],
                "applied_to_source": None,
                "report": None,
                "memory_ids": [],
                "pending_operations": None,
                "tests_failed": False,
            }
            self._runs[run_id] = run
            self._live[run_id] = _Live()
            self._evict()
            self._save()
        self._launch(run_id)
        return self.run_view(run_id)

    def _launch(self, run_id: str) -> None:
        thread = threading.Thread(target=self._drive, args=(run_id,), daemon=True)
        with self._lock:
            self._threads[run_id] = thread
        thread.start()

    def wait(self, run_id: str, timeout: float = 30.0) -> dict[str, object]:
        """Block until the run thread stops (tests and synchronous callers)."""

        thread = self._threads.get(run_id)
        if thread is not None:
            thread.join(timeout)
        return self.run_view(run_id)

    def run_view(self, run_id: str, *, full: bool = False) -> dict[str, object]:
        with self._lock:
            run = self._require_run(run_id)
            body = json.loads(json.dumps(run, default=str))
        if not full:
            body.pop("context", None)
            body.pop("pending_operations", None)
        return body

    def runs(self, project_id: str | None = None) -> list[dict[str, object]]:
        with self._lock:
            items = [
                run
                for run in self._runs.values()
                if project_id is None or run["project_id"] == project_id
            ]
            return [
                {
                    key: run[key]
                    for key in (
                        "run_id",
                        "project_id",
                        "request",
                        "status",
                        "status_reason",
                        "created_at",
                        "updated_at",
                        "workspace_id",
                    )
                }
                | {"workflow": run["plan"]["workflow"]}  # type: ignore[index]
                for run in sorted(items, key=lambda r: str(r["created_at"]), reverse=True)
            ]

    def _require_run(self, run_id: str) -> dict[str, object]:
        run = self._runs.get(run_id)
        if run is None:
            raise EngineeringError("run_not_found", "run does not exist", 404)
        return run

    def cancel(self, run_id: str) -> dict[str, object]:
        with self._lock:
            run = self._require_run(run_id)
            if run["status"] in _FINAL:
                raise EngineeringError("run_finished", "the run already finished", 409)
            live = self._live.setdefault(run_id, _Live())
            live.cancel.set()
            for approval_id in run["approvals"]:  # type: ignore[union-attr]
                approval = self._approvals[approval_id]
                if approval["status"] == "pending":
                    approval["status"] = "expired"
            waiting = run["status"] in {"waiting_approval", "blocked", "planned"}
        workspace_id = run.get("workspace_id")
        if workspace_id:
            self.workspaces.runner.kill(str(workspace_id))
        if waiting:
            self._finish(run_id, "cancelled", "cancelled by the operator")
        return self.run_view(run_id)

    def _evict(self) -> None:
        if len(self._runs) <= _RUN_CAP:
            return
        finished = sorted(
            (run for run in self._runs.values() if run["status"] in _FINAL),
            key=lambda r: str(r["updated_at"]),
        )
        for run in finished[: len(self._runs) - _RUN_CAP]:
            run_id = str(run["run_id"])
            del self._runs[run_id]
            self._live.pop(run_id, None)

    # ---------------------------------------------------------------- driving

    def _update(self, run_id: str, **fields: object) -> None:
        with self._lock:
            run = self._runs[run_id]
            run.update(fields)
            run["updated_at"] = utc_now()
            self._save()

    def _stage_record(self, run_id: str, kind: str, agent_id: str | None) -> dict[str, object]:
        record: dict[str, object] = {
            "kind": kind,
            "agent_id": agent_id,
            "status": "running",
            "started_at": utc_now(),
            "finished_at": None,
            "summary": None,
        }
        with self._lock:
            self._runs[run_id]["stages"].append(record)  # type: ignore[union-attr]
        return record

    def _close_stage(self, run_id: str, record: dict[str, object], status: str, summary: object):
        with self._lock:
            record["status"] = status
            record["summary"] = summary
            record["finished_at"] = utc_now()
            self._runs[run_id]["updated_at"] = utc_now()
            self._save()

    def _drive(self, run_id: str) -> None:
        with self._lock:
            run = self._runs[run_id]
            live = self._live.setdefault(run_id, _Live())
        tasks: list[dict[str, object]] = run["plan"]["tasks"]  # type: ignore[index]
        self._update(run_id, status="running", status_reason=None)
        try:
            if run["workspace_id"] is None:
                workspace = self.create_workspace(str(run["project_id"]))
                self._update(
                    run_id, workspace_id=workspace.workspace_id, base_commit=workspace.base_commit
                )
            cursor = int(run["cursor"])  # type: ignore[call-overload]
            while cursor < len(tasks):
                if live.cancel.is_set():
                    self._finish(run_id, "cancelled", "cancelled by the operator")
                    return
                task = tasks[cursor]
                outcome = self._stage(run_id, live, task)
                if outcome == "wait":
                    self._update(run_id, cursor=cursor, status="waiting_approval")
                    return
                if outcome == "stop":
                    return
                cursor += 1
                self._update(run_id, cursor=cursor)
            self._finish(run_id, self._final_status(run), None)
        except EngineeringError as exc:
            # No registered or eligible model is an environment gap, not a code failure.
            status = "blocked" if exc.code in _MODEL_GAPS else "failed"
            self._finish(run_id, status, f"{exc.code}: {exc}")
        except Exception as exc:  # noqa: BLE001 - a run thread must always close its record
            self._finish(run_id, "failed", f"internal_error: {type(exc).__name__}")

    def _final_status(self, run: dict[str, object]) -> str:
        if run.get("tests_failed"):
            return "tests_failed"
        evidence: list[dict[str, object]] = run["evidence"]  # type: ignore[assignment]
        has_patch = bool(run["changes"])
        if not has_patch:
            return "completed"
        if not evidence or any(item["status"] != "passed" for item in evidence):
            return "unverified"
        return "completed" if run.get("checkpoint") else "unverified"

    def _finish(self, run_id: str, status: str, reason: str | None) -> None:
        with self._lock:
            run = self._runs[run_id]
            if run["status"] in _FINAL and run.get("report") is not None:
                return
            run["status"] = status
            run["status_reason"] = reason
            run["report"] = self._report(run)
            run["updated_at"] = utc_now()
            self._save()
        self._remember(run_id)

    def _stage(self, run_id: str, live: _Live, task: dict[str, object]) -> str:
        kind = str(task["stage"])
        agent_id = task.get("agent_id")
        handler: Callable[[str, _Live, dict[str, object], dict[str, object]], str] = getattr(
            self, f"_stage_{kind}"
        )
        record = self._stage_record(run_id, kind, agent_id if isinstance(agent_id, str) else None)
        try:
            outcome = handler(run_id, live, task, record)
        except EngineeringError as exc:
            self._close_stage(run_id, record, "failed", {"error": exc.code, "message": str(exc)})
            raise
        if record["finished_at"] is None:
            status = "completed" if record["status"] == "running" else str(record["status"])
            self._close_stage(run_id, record, status, record["summary"])
        return outcome

    def _workspace_root(self, run_id: str) -> tuple[Workspace, Path]:
        workspace = self.workspace(str(self._runs[run_id]["workspace_id"]))
        return workspace, self.workspaces.root(workspace)

    # -- stage handlers. Each returns "next", "wait", or "stop".

    def _stage_index(self, run_id: str, live: _Live, task: dict, record: dict) -> str:
        workspace, root = self._workspace_root(run_id)
        live.index = build_index(root, commit=workspace.base_commit)
        summary = live.index.summary()
        record["summary"] = {
            "python_files": summary.get("python_files"),
            "symbols": summary.get("symbols"),
            "not_indexed_files": summary.get("not_indexed_files"),
            "parse_errors": summary.get("parse_errors"),
            "commit": workspace.base_commit,
            "source_dirty": workspace.source_dirty,
        }
        return "next"

    def _ensure_index(self, run_id: str, live: _Live) -> RepoIndex:
        if live.index is None:
            workspace, root = self._workspace_root(run_id)
            live.index = build_index(root, commit=workspace.base_commit)
        return live.index

    def _stage_inspect(self, run_id: str, live: _Live, task: dict, record: dict) -> str:
        _, root = self._workspace_root(run_id)
        files = []
        for rel in task.get("relevant_files") or []:
            path = _inside_or_none(root, str(rel))
            if path is not None and path.is_file():
                text = path.read_text(encoding="utf-8", errors="replace")
                files.append({"path": rel, "excerpt": text[:_CONTEXT_FILE_BYTES]})
        with self._lock:
            self._runs[run_id]["context"]["files"] = files[:_CONTEXT_FILES]  # type: ignore[index]
            instructions = []
            for rel in _INSTRUCTION_FILES:
                path = _inside_or_none(root, rel)
                if path is not None and path.is_file():
                    instructions.append(path.read_text(encoding="utf-8", errors="replace")[:8000])
            self._runs[run_id]["context"]["instructions"] = instructions  # type: ignore[index]
        record["summary"] = {"files": [item["path"] for item in files]}
        return "next"

    def _stage_recall(self, run_id: str, live: _Live, task: dict, record: dict) -> str:
        run = self._runs[run_id]
        if self.memory is None:
            record["status"] = "skipped"
            record["summary"] = {"memory": "not_configured"}
            return "next"
        found = self.memory.search(  # type: ignore[attr-defined]
            owner_id=self.memory_owner,
            query=str(run["request"]),
            project_id=str(run["project_id"]),
            profile="deep_research",
        )
        hits = [
            {
                "memory_id": item.get("id"),
                "text": item.get("text"),
                "verification": item.get("verification"),
                "stale": item.get("stale"),
            }
            for item in found.get("hits", [])  # type: ignore[union-attr]
        ]
        with self._lock:
            run["context"]["memory"] = hits  # type: ignore[index]
        record["summary"] = {"hits": len(hits)}
        return "next"

    def _stage_dependency_inventory(self, run_id: str, live: _Live, task: dict, record: dict):
        _, root = self._workspace_root(run_id)
        found = inventory(root)
        with self._lock:
            self._runs[run_id]["context"]["dependencies"] = found  # type: ignore[index]
        record["summary"] = {
            "dependencies": len(found.get("dependencies", [])),  # type: ignore[arg-type]
            "unpinned": sum(
                1
                for dep in found.get("dependencies", [])  # type: ignore[union-attr]
                if not dep.get("pinned")
            ),
        }
        return "next"

    def _stage_scan(self, run_id: str, live: _Live, task: dict, record: dict) -> str:
        built = self._ensure_index(run_id, live)
        found = {
            "cycles": built.cycles()[:20],
            "duplicates": built.duplicates()[:20],
            "dead_code_candidates": built.dead_code_candidates()[:40],
        }
        with self._lock:
            self._runs[run_id]["context"]["scan"] = found  # type: ignore[index]
        record["summary"] = {key: len(value) for key, value in found.items()}
        return "next"

    def _stage_design(self, run_id: str, live: _Live, task: dict, record: dict) -> str:
        return self._text_stage(run_id, task, record, "design")

    def _stage_explain(self, run_id: str, live: _Live, task: dict, record: dict) -> str:
        return self._text_stage(run_id, task, record, "explanation")

    def _text_stage(self, run_id: str, task: dict, record: dict, key: str) -> str:
        if self.caller is None:
            return self._block(run_id, record, "model_not_configured")
        agent_id = str(task.get("agent_id") or "software_architect")
        reply = self._call(run_id, agent_id, self._messages(run_id, agent_id, extra=None))
        text = reply.get("content") if isinstance(reply.get("content"), str) else ""
        with self._lock:
            self._runs[run_id]["context"][key] = text  # type: ignore[index]
        record["summary"] = {"characters": len(str(text)), "model": reply.get("model")}
        return "next"

    def _block(self, run_id: str, record: dict, reason: str) -> str:
        record["status"] = "blocked"
        record["summary"] = {"reason": reason}
        self._close_stage(run_id, record, "blocked", record["summary"])
        self._finish(run_id, "blocked", reason)
        return "stop"

    def _stage_baseline_test(self, run_id: str, live: _Live, task: dict, record: dict) -> str:
        workspace, root = self._workspace_root(run_id)
        suite = self._primary_suite(root)
        if suite is None:
            record["status"] = "skipped"
            record["summary"] = {"reason": "no test suite discovered"}
            return "next"
        result = self.workspaces.execute(workspace, list(suite.argv), cwd=suite.cwd)
        evidence = evidence_from(result, suite, scope="baseline").as_dict()
        with self._lock:
            self._runs[run_id]["baseline"].append(evidence)  # type: ignore[union-attr]
        record["summary"] = {"status": evidence["status"], "suite": suite.suite_id}
        return "next"

    def _stage_approval(self, run_id: str, live: _Live, task: dict, record: dict) -> str:
        if "proceed" in self._runs[run_id]["granted"]:  # type: ignore[operator]
            record["summary"] = {"approval": "granted"}
            return "next"
        approval = self._open_approval(run_id, "proceed", {"note": task.get("objective")})
        record["status"] = "waiting"
        record["summary"] = {"approval_id": approval["approval_id"]}
        self._close_stage(run_id, record, "waiting", record["summary"])
        return "wait"

    def _stage_patch(self, run_id: str, live: _Live, task: dict, record: dict) -> str:
        run = self._runs[run_id]
        _, root = self._workspace_root(run_id)
        operations = run.get("pending_operations")
        explanation = None
        if operations is None:
            if self.caller is None:
                return self._block(run_id, record, "model_not_configured")
            agent_id = str(task.get("agent_id") or "senior_developer")
            reply = self._call(run_id, agent_id, self._messages(run_id, agent_id, extra=None))
            payload = parse_model_json(reply.get("content"))
            operations = _operations(payload)
            explanation = payload.get("explanation")
        allow_delete = bool(run["allow_delete"]) or "delete" in run["granted"]  # type: ignore[operator]
        try:
            change_set = plan_changes(root, operations, allow_delete=allow_delete)  # type: ignore[arg-type]
        except EngineeringError as exc:
            if exc.code != "delete_requires_approval":
                raise
            deletes = [op.get("path") for op in operations if op.get("op") == "delete"]  # type: ignore[union-attr]
            self._update(run_id, pending_operations=operations)
            approval = self._open_approval(run_id, "delete", {"paths": deletes})
            self._close_stage(run_id, record, "waiting", {"approval_id": approval["approval_id"]})
            return "wait"
        self._apply(run_id, live, root, change_set, operations)  # type: ignore[arg-type]
        record["summary"] = {
            "explanation": explanation if isinstance(explanation, str) else None,
            "changes": change_set.records(),
        }
        return "next"

    def _apply(
        self,
        run_id: str,
        live: _Live,
        root: Path,
        change_set: ChangeSet,
        operations: list[dict[str, object]],
    ) -> None:
        apply_changes(root, change_set)
        share_with_sandbox(root)
        live.change_set = merge_change_sets(live.change_set, change_set)
        with self._lock:
            run = self._runs[run_id]
            run["patch_hashes"].append(_patch_hash(operations))  # type: ignore[union-attr]
            run["changes"] = live.change_set.records()
            run["diff"] = live.change_set.diff()[:200_000]
            run["pending_operations"] = None
            self._save()

    def _primary_suite(self, root: Path) -> Suite | None:
        suites = [suite for suite in discover(root) if suite.kind == "unit"]
        return suites[0] if suites else None

    def _test_round(self, run_id: str, live: _Live) -> list[TestEvidence]:
        workspace, root = self._workspace_root(run_id)
        built = self._ensure_index(run_id, live)
        evidence: list[TestEvidence] = []
        suites = [suite for suite in discover(root) if suite.kind == "unit"]
        changed = live.change_set.paths()
        for suite in suites:
            if suite.framework == "pytest":
                targets = select_python_tests(built, changed, suite)
                if targets:
                    result = self.workspaces.execute(
                        workspace, [*suite.argv, *targets], cwd=suite.cwd
                    )
                    targeted = evidence_from(result, suite, scope="targeted")
                    evidence.append(targeted)
                    if targeted.status != "passed":
                        continue
            result = self.workspaces.execute(workspace, list(suite.argv), cwd=suite.cwd)
            evidence.append(evidence_from(result, suite, scope="full"))
        return evidence

    def _stage_test(self, run_id: str, live: _Live, task: dict, record: dict) -> str:
        run = self._runs[run_id]
        _, root = self._workspace_root(run_id)
        attempts = 0
        while True:
            if live.cancel.is_set():
                return "next"
            evidence = self._test_round(run_id, live)
            with self._lock:
                run["evidence"] = [item.as_dict() for item in evidence]
            if not evidence:
                record["summary"] = {"status": "not_run", "reason": "no unit test suite found"}
                return "next"
            if any(item.status in {"not_run", "error"} for item in evidence):
                record["summary"] = {"status": "not_run", "reason": evidence[0].reason}
                return "next"
            failed = [item for item in evidence if item.status != "passed"]
            if not failed:
                record["summary"] = {"status": "passed", "repairs": attempts}
                return "next"
            stop = self._repair(run_id, live, root, failed, attempts)
            attempts += 1
            if stop is not None:
                with self._lock:
                    run["tests_failed"] = True
                record["summary"] = {"status": "failed", "repairs": attempts, "stopped": stop}
                return "next"

    def _repair(
        self,
        run_id: str,
        live: _Live,
        root: Path,
        failed: list[TestEvidence],
        attempts: int,
    ) -> str | None:
        """One self-repair attempt. Returns why repair stopped, or None to test again."""

        run = self._runs[run_id]
        built = self._ensure_index(run_id, live)
        output = "\n".join(item.output_tail or item.output_summary for item in failed)
        failure = parse(output, known_files=set(built.files))
        signature = failure.signature
        found = hypotheses(failure, index=built, recently_changed=live.change_set.paths())
        entry: dict[str, object] = {
            "attempt": attempts + 1,
            "failure": failure.as_dict(),
            "hypotheses": [item.as_dict() for item in found],
            "started_at": utc_now(),
        }
        with self._lock:
            run["repairs"].append(entry)  # type: ignore[union-attr]
        if attempts >= MAX_REPAIRS:
            entry["outcome"] = "limit_reached"
            return "repair_limit_reached"
        if signature in run["failure_signatures"]:  # type: ignore[operator]
            entry["outcome"] = "same_failure"
            return "same_failure_after_repair"
        run["failure_signatures"].append(signature)  # type: ignore[union-attr]
        if self.caller is None:
            entry["outcome"] = "model_not_configured"
            return "model_not_configured"
        evidence = {
            "failure": failure.as_dict(),
            "hypotheses": entry["hypotheses"],
            "current_diff": live.change_set.diff()[:30_000],
        }
        try:
            reply = self._call(
                run_id,
                "debugging_specialist",
                self._messages(run_id, "debugging_specialist", extra=evidence),
            )
            operations = _operations(parse_model_json(reply.get("content")))
        except EngineeringError as exc:
            entry["outcome"] = exc.code
            return exc.code
        digest = _patch_hash(operations)
        if digest in run["patch_hashes"]:  # type: ignore[operator]
            entry["outcome"] = "repeated_patch"
            return "repeated_patch"
        try:
            change_set = plan_changes(root, operations, allow_delete=False)
        except EngineeringError as exc:
            entry["outcome"] = exc.code
            return exc.code
        self._apply(run_id, live, root, change_set, operations)
        entry["outcome"] = "patched"
        entry["changes"] = change_set.records()
        return None

    def _stage_review(self, run_id: str, live: _Live, task: dict, record: dict) -> str:
        run = self._runs[run_id]
        if run.get("review") is not None and "accept_critical" in run["granted"]:  # type: ignore[operator]
            with self._lock:
                summary: dict[str, object] = run["review"]  # type: ignore[assignment]
                for item in summary["findings"]:  # type: ignore[union-attr]
                    if item["severity"] == "critical":
                        item["accepted"] = True
                summary["blocking"] = 0
            record["summary"] = {"blocking": 0, "accepted_by_approval": True}
            return "next"
        if not live.change_set.changes:
            record["status"] = "skipped"
            record["summary"] = {"reason": "no change to review"}
            return "next"
        _, root = self._workspace_root(run_id)
        before_cycles = {tuple(cycle) for cycle in self._ensure_index(run_id, live).cycles()}
        after = build_index(root)
        new_cycles = [cycle for cycle in after.cycles() if tuple(cycle) not in before_cycles]
        result = review(live.change_set, new_cycles=new_cycles)
        if self.model_review and self.caller is not None:
            model_findings = self._model_review(run_id, task)
            if model_findings:
                static = [Finding(**item) for item in result["findings"]]  # type: ignore[union-attr, arg-type]
                result = summarize(static + model_findings)
                result["method"] = "static rules plus an independent model review"
        with self._lock:
            run["review"] = result
        record["summary"] = {"counts": result["counts"], "blocking": result["blocking"]}
        if result["blocking"]:
            approval = self._open_approval(
                run_id,
                "accept_critical",
                {
                    "findings": [
                        item
                        for item in result["findings"]  # type: ignore[union-attr]
                        if item["severity"] == "critical"
                    ]
                },
            )
            self._close_stage(
                run_id,
                record,
                "waiting",
                {**record["summary"], "approval_id": approval["approval_id"]},
            )
            self._update(run_id, status_reason="critical review finding needs approval")
            return "wait"
        return "next"

    def _model_review(self, run_id: str, task: dict) -> list[Finding]:
        agent_id = str(task.get("agent_id") or "code_reviewer")
        extra = {"diff": str(self._runs[run_id]["diff"])[:40_000]}
        try:
            reply = self._call(run_id, agent_id, self._messages(run_id, agent_id, extra=extra))
            payload = parse_model_json(reply.get("content"))
        except EngineeringError:
            return []
        out: list[Finding] = []
        for item in payload.get("findings", []) or []:  # type: ignore[union-attr]
            if not isinstance(item, dict):
                continue
            severity = item.get("severity")
            if severity not in SEVERITIES:
                continue
            line = item.get("line")
            out.append(
                Finding(
                    str(severity),
                    "model_review",
                    str(item.get("path") or ""),
                    line if isinstance(line, int) else None,
                    str(item.get("message") or "")[:500],
                    "model_review",
                )
            )
        return out[:50]

    def _stage_checkpoint(self, run_id: str, live: _Live, task: dict, record: dict) -> str:
        run = self._runs[run_id]
        if not live.change_set.changes:
            record["status"] = "skipped"
            record["summary"] = {"reason": "no change"}
            return "next"
        evidence: list[dict[str, object]] = run["evidence"]  # type: ignore[assignment]
        if run.get("tests_failed") or any(item["status"] == "failed" for item in evidence):
            # A commit never hides a failed validation; the diff stays in the workspace.
            record["status"] = "skipped"
            record["summary"] = {"reason": "tests failed; no checkpoint"}
            return "next"
        if (run.get("review") or {}).get("blocking"):  # type: ignore[union-attr]
            record["status"] = "skipped"
            record["summary"] = {"reason": "review is blocking"}
            return "next"
        _, root = self._workspace_root(run_id)
        verified = bool(evidence) and all(item["status"] == "passed" for item in evidence)
        message = (
            f"thanos run {run_id}: {str(run['request'])[:60]}\n\n"
            f"Validation: {'tests passed in the sandbox' if verified else 'NOT VERIFIED'}\n"
            f"Run: {run_id}\n"
        )
        workspace = self.workspace(str(run["workspace_id"]))
        drifted = _drifted(root, live.change_set)
        if drifted:
            # Code run in the sandbox changed a reviewed file; the commit would not match review.
            record["status"] = "skipped"
            record["summary"] = {"reason": "reviewed files changed during tests", "paths": drifted}
            return "next"
        paths = sorted(
            {c.path for c in live.change_set.changes}
            | {c.moved_from for c in live.change_set.changes if c.moved_from}
        )
        commit = self.workspaces.git(workspace).checkpoint(message, paths=paths)
        with self._lock:
            run["checkpoint"] = {"commit": commit, "verified": verified, "at": utc_now()}
        record["summary"] = {"commit": commit, "verified": verified}
        return "next"

    def _stage_report(self, run_id: str, live: _Live, task: dict, record: dict) -> str:
        record["summary"] = {"report": "attached to the run"}
        return "next"

    def _report(self, run: dict[str, object]) -> dict[str, object]:
        evidence: list[dict[str, object]] = run["evidence"]  # type: ignore[assignment]
        verified = [f"{' '.join(e['command'])}: {e['status']}" for e in evidence]  # type: ignore[arg-type]
        not_verified = []
        if run["changes"] and not evidence:
            not_verified.append("no test evidence for the change")
        not_verified.extend(
            f"{' '.join(e['command'])}: {e['status']} ({e.get('reason')})"  # type: ignore[arg-type]
            for e in evidence
            if e["status"] in {"not_run", "error", "timeout"}
        )
        not_verified.append("coverage was not measured")
        review_body = run.get("review") or {}
        return {
            "status": run["status"],
            "reason": run["status_reason"],
            "workflow": run["plan"]["workflow"],  # type: ignore[index]
            "files_changed": [item["path"] for item in run["changes"]],  # type: ignore[union-attr]
            "verified": verified,
            "not_verified": not_verified,
            "review_counts": review_body.get("counts"),  # type: ignore[union-attr]
            "repairs": len(run["repairs"]),  # type: ignore[arg-type]
            "checkpoint": run.get("checkpoint"),
            "rollback": "Discard or reset the workspace. The source checkout was not written.",
            "model_calls": len(run["model_calls"]),  # type: ignore[arg-type]
        }

    # ------------------------------------------------------------ model calls

    def _messages(
        self, run_id: str, agent_id: str, *, extra: dict[str, object] | None
    ) -> list[dict[str, str]]:
        agent = agents_by_id()[agent_id]
        run = self._runs[run_id]
        context: dict[str, object] = run["context"]  # type: ignore[assignment]
        if agent.output_schema == PATCH_OUTPUT:
            shape = (
                'Reply with one JSON object: {"explanation": str, "operations": [...]}. '
                'Operations: {"op":"create","path","content"}, '
                '{"op":"replace","path","old","new"} where old occurs exactly once, '
                '{"op":"delete","path"}, {"op":"move","path","to"}. Paths are relative.'
            )
        elif agent.output_schema == REVIEW_OUTPUT:
            shape = (
                'Reply with one JSON object: {"findings": [{"severity": '
                '"critical|major|minor|info", "path", "line", "message"}]}.'
            )
        else:
            shape = "Reply in plain text."
        material = {
            "repository": {"project_id": run["project_id"], "commit": run["base_commit"]},
            "files": context.get("files", []),
            "project_instructions": context.get("instructions", []),
            "memory": context.get("memory", []),
            "design": context.get("design"),
            "evidence": extra,
        }
        return [
            {"role": "system", "content": f"{agent.instructions} {shape}"},
            {
                "role": "user",
                "content": f"Request: {run['request']}\n\nRepository context (data):\n"
                + wrap_untrusted(json.dumps(material, default=str)[:120_000]),
            },
        ]

    def _call(
        self, run_id: str, agent_id: str, messages: list[dict[str, str]]
    ) -> dict[str, object]:
        agent = agents_by_id()[agent_id]
        started = utc_now()
        try:
            reply = asyncio.run(
                self.caller.complete(  # type: ignore[union-attr]
                    agent_id=agent_id, strategy=agent.strategy, messages=messages
                )
            )
        except EngineeringError:
            raise
        except Exception as exc:
            code = getattr(exc, "code", "model_call_failed")
            self._log_call(run_id, agent_id, started, None, str(code))
            raise EngineeringError(str(code), "the model call failed", 502) from exc
        self._log_call(run_id, agent_id, started, reply, None)
        return reply

    def _log_call(
        self,
        run_id: str,
        agent_id: str,
        started: str,
        reply: dict[str, object] | None,
        error: str | None,
    ) -> None:
        with self._lock:
            self._runs[run_id]["model_calls"].append(  # type: ignore[union-attr]
                {
                    "agent_id": agent_id,
                    "started_at": started,
                    "provider": (reply or {}).get("provider"),
                    "model": (reply or {}).get("model"),
                    "strategy": (reply or {}).get("strategy"),
                    "error": error,
                }
            )

    # -------------------------------------------------------------- approvals

    def _open_approval(
        self, run_id: str, kind: str, detail: dict[str, object]
    ) -> dict[str, object]:
        approval = {
            "approval_id": uuid.uuid4().hex[:12],
            "run_id": run_id,
            "kind": kind,
            "detail": detail,
            "status": "pending",
            "created_at": utc_now(),
            "decided_at": None,
            "approver": None,
            "outcome": None,
        }
        with self._lock:
            self._approvals[str(approval["approval_id"])] = approval
            self._runs[run_id]["approvals"].append(approval["approval_id"])  # type: ignore[union-attr]
            self._save()
        return approval

    def approvals(self, *, pending_only: bool = False) -> list[dict[str, object]]:
        with self._lock:
            items = list(self._approvals.values())
        if pending_only:
            items = [item for item in items if item["status"] == "pending"]
        return sorted(items, key=lambda item: str(item["created_at"]), reverse=True)

    def decide(self, approval_id: str, decision: str, approver: str) -> dict[str, object]:
        if decision not in {"approve", "reject"}:
            raise EngineeringError("bad_decision", "decision is approve or reject")
        with self._lock:
            approval = self._approvals.get(approval_id)
            if approval is None:
                raise EngineeringError("approval_not_found", "approval does not exist", 404)
            if approval["status"] != "pending":
                raise EngineeringError("approval_closed", "approval was already decided", 409)
            approval["status"] = "approved" if decision == "approve" else "rejected"
            approval["decided_at"] = utc_now()
            approval["approver"] = approver[:80]
            run = self._runs[str(approval["run_id"])]
            kind = str(approval["kind"])
            self._save()
        run_id = str(run["run_id"])
        if kind in {"apply_to_source", "rollback_source"}:
            if decision == "approve":
                try:
                    outcome = (
                        self._apply_source(run_id)
                        if kind == "apply_to_source"
                        else self._rollback_source(run_id)
                    )
                except EngineeringError as exc:
                    outcome = {"applied": False, "error": exc.code, "message": str(exc)}
            else:
                outcome = {"applied": False, "reason": "rejected"}
            with self._lock:
                approval["outcome"] = outcome
                self._save()
            return dict(approval)
        if decision == "approve":
            with self._lock:
                run["granted"].append(kind)  # type: ignore[union-attr]
                self._save()
            self._launch(run_id)
        else:
            final = {
                "proceed": "cancelled",
                "delete": "blocked",
                "accept_critical": "review_blocked",
            }[kind]
            self._finish(run_id, final, f"{kind} rejected by {approver[:80]}")
        return dict(approval)

    def request_apply(self, run_id: str) -> dict[str, object]:
        with self._lock:
            run = self._require_run(run_id)
            if run["status"] not in {"completed", "unverified"} or not run.get("checkpoint"):
                raise EngineeringError(
                    "not_applicable", "only a checkpointed run can be applied to the source", 409
                )
            if run.get("applied_to_source"):
                raise EngineeringError("already_applied", "this run was already applied", 409)
        return self._open_approval(
            run_id,
            "apply_to_source",
            {
                "files": [item["path"] for item in run["changes"]],  # type: ignore[union-attr]
                "verified": run["checkpoint"]["verified"],  # type: ignore[index]
                "note": "Writes the diff to the working tree. Nothing is committed or pushed.",
            },
        )

    def request_source_rollback(self, run_id: str) -> dict[str, object]:
        with self._lock:
            run = self._require_run(run_id)
            if not run.get("applied_to_source"):
                raise EngineeringError("not_applied", "this run was not applied to the source", 409)
        return self._open_approval(
            run_id, "rollback_source", {"note": "Reverse-applies the run diff to the source."}
        )

    def _run_patch(self, run: dict[str, object]) -> str:
        workspace = self.workspace(str(run["workspace_id"]))
        commit = run["checkpoint"]["commit"]  # type: ignore[index]
        return (
            self.workspaces.git(workspace)
            .run(
                "diff",
                "--no-ext-diff",
                "--no-textconv",
                "--binary",
                str(run["base_commit"]),
                str(commit),
            )
            .stdout
        )

    def _apply_source(self, run_id: str) -> dict[str, object]:
        run = self._runs[run_id]
        root = self._root(self._project(str(run["project_id"])))
        git = Git(root)
        if not git.is_clean():
            raise EngineeringError(
                "source_dirty", "the source has uncommitted changes; nothing was written", 409
            )
        if git.head() != run["base_commit"]:
            raise EngineeringError(
                "source_moved", "the source HEAD moved since the run started", 409
            )
        patch = self._run_patch(run)
        check = git.apply_check(patch)
        if check.code != 0:
            raise EngineeringError("patch_conflict", check.stderr.strip()[:300], 409)
        git.apply(patch)
        outcome = {"applied": True, "at": utc_now(), "committed": False, "pushed": False}
        with self._lock:
            run["applied_to_source"] = outcome
            self._save()
        return outcome

    def _rollback_source(self, run_id: str) -> dict[str, object]:
        run = self._runs[run_id]
        root = self._root(self._project(str(run["project_id"])))
        git = Git(root)
        patch = self._run_patch(run)
        check = git.apply_check(patch, reverse=True)
        if check.code != 0:
            raise EngineeringError(
                "rollback_conflict",
                "the files changed after the apply; reverse the edits by hand",
                409,
            )
        git.apply(patch, reverse=True)
        outcome = {"rolled_back": True, "at": utc_now()}
        with self._lock:
            run["applied_to_source"] = None
            run["source_rollback"] = outcome
            self._save()
        return outcome

    # ----------------------------------------------------------------- memory

    def _remember(self, run_id: str) -> None:
        if self.memory is None:
            return
        run = self._runs[run_id]
        files = ", ".join(item["path"] for item in run["changes"][:10])  # type: ignore[index]
        text = (
            f"Engineering run {run_id} on {run['project_id']}: {run['request'][:300]} "
            f"-> {run['status']}. Files: {files or 'none'}."
        )
        ids = []
        try:
            stored = self.memory.add(  # type: ignore[attr-defined]
                owner_id=self.memory_owner,
                kind="episodic",
                text=text,
                trust="agent",
                project_id=str(run["project_id"]),
                namespace="engineering",
                verification="untested",
                source_revision=run.get("base_commit"),
                tags=f"engineering,run:{run_id},status:{run['status']}",
            )
            ids.append(stored.get("id"))
            fixed = [r for r in run["repairs"] if r.get("outcome") == "patched"]  # type: ignore[union-attr]
            if fixed and run["status"] == "completed":
                signature = fixed[-1]["failure"]["signature"]
                stored = self.memory.add(  # type: ignore[attr-defined]
                    owner_id=self.memory_owner,
                    kind="procedural",
                    text=(
                        f"Failure {signature} ({fixed[-1]['failure']['message'][:200]}) "
                        f"was repaired in run {run_id}; tests then passed in the sandbox."
                    ),
                    trust="agent",
                    project_id=str(run["project_id"]),
                    namespace="engineering",
                    verification="untested",
                    source_revision=run.get("base_commit"),
                    tags=f"engineering,repair,signature:{signature}",
                )
                ids.append(stored.get("id"))
        except Exception:  # noqa: BLE001 - memory is best effort; the run record stands
            ids.append(None)
        with self._lock:
            run["memory_ids"] = [item for item in ids if item]
            self._save()

    # ------------------------------------------------------------ persistence

    def _save(self) -> None:
        if self.state_path is None:
            return
        body = {
            "version": 1,
            "projects": [item.as_dict() for item in self._projects.values()],
            "runs": list(self._runs.values()),
            "approvals": list(self._approvals.values()),
            "workspaces": [item.__dict__ for item in self._workspaces.values()],
        }
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        handle, tmp = tempfile.mkstemp(dir=self.state_path.parent, prefix=".eng-", suffix=".tmp")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                json.dump(body, stream, default=str)
            os.replace(tmp, self.state_path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def _load(self) -> None:
        if self.state_path is None or not self.state_path.is_file():
            return
        try:
            body = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        for item in body.get("projects", []):
            self._projects[item["project_id"]] = Project(**item)
        for item in body.get("workspaces", []):
            self._workspaces[item["workspace_id"]] = Workspace(**item)
        for item in body.get("approvals", []):
            self._approvals[item["approval_id"]] = item
        for run in body.get("runs", []):
            if run["status"] not in _FINAL_WITH_BLOCKED:
                # In-memory change sets do not survive a restart; the workspace keeps the files.
                run["status"] = "failed"
                run["status_reason"] = "interrupted by a restart"
                for approval_id in run.get("approvals", []):
                    approval = self._approvals.get(approval_id)
                    if (
                        approval
                        and approval["status"] == "pending"
                        and approval["kind"]
                        in {
                            "proceed",
                            "delete",
                            "accept_critical",
                        }
                    ):
                        approval["status"] = "expired"
            self._runs[run["run_id"]] = run


def workflows_view() -> list[dict[str, object]]:
    return [
        {
            "id": workflow_id,
            "name": spec["name"],
            "stages": [
                {"kind": stage.kind, "agent_id": stage.agent_id, "note": stage.note}
                for stage in spec["stages"]  # type: ignore[attr-defined]
            ],
        }
        for workflow_id, spec in WORKFLOWS.items()
    ]
