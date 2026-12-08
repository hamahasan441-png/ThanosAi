"""Workspaces and isolated execution.

Commands run only inside a Docker container with no network, dropped
capabilities, a read-only root filesystem, CPU, memory, and PID limits, and the
task workspace as the only writable mount. When Docker is not reachable the
runner reports ``blocked``. There is no host-subprocess fallback: generated code
is never executed on the host.

The backend process talks to the Docker daemon. The container it starts gets no
Docker socket, no host directory except its workspace, and no environment
variables from the backend.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol

from ai.engineering.errors import EngineeringError
from ai.engineering.gitops import Git, clone_local

DEFAULT_PROGRAMS = frozenset(
    {
        "python",
        "python3",
        "pytest",
        "ruff",
        "mypy",
        "node",
        "npm",
        "npx",
        "gradle",
        "./gradlew",
        "go",
        "cargo",
        "mvn",
        "dotnet",
        "make",
    }
)
_OUTPUT_LIMIT = 20_000
_IMAGE = re.compile(r"^[a-z0-9][a-z0-9._/:@-]{0,199}$")


_CACHE_PATTERNS = (
    "__pycache__/",
    "*.pyc",
    ".pytest_cache/",
    ".ruff_cache/",
    ".mypy_cache/",
    ".gradle/",
    "node_modules/",
    "target/",
)


def share_with_sandbox(root: Path) -> None:
    """The container runs as an unprivileged uid; the private base keeps others out."""

    os.chmod(root, 0o777)
    for current, dirs, files in os.walk(root):
        if Path(current) == root and ".git" in dirs:
            dirs.remove(".git")
        for name in dirs:
            if not os.path.islink(os.path.join(current, name)):
                os.chmod(os.path.join(current, name), 0o777)
        for name in files:
            if not os.path.islink(os.path.join(current, name)):
                os.chmod(os.path.join(current, name), 0o666)


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


@dataclass
class ExecResult:
    argv: list[str]
    cwd: str
    status: str  # completed | timeout | blocked | error
    exit_code: int | None
    stdout: str
    stderr: str
    started_at: str
    duration_seconds: float
    isolation: str  # docker | none
    image: str | None
    network: str
    reason: str | None = None

    @property
    def succeeded(self) -> bool:
        return self.status == "completed" and self.exit_code == 0

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True)
class Limits:
    cpus: str = "1.0"
    memory: str = "1g"
    pids: int = 256
    timeout_seconds: float = 600.0
    tmpfs: str = "/tmp:rw,size=512m"


class Runner(Protocol):
    name: str

    def available(self) -> tuple[bool, str]: ...

    def run(
        self, workspace: Path, cwd: str, argv: list[str], *, timeout: float, label: str
    ) -> ExecResult: ...

    def processes(self, label: str) -> list[dict[str, str]]: ...

    def kill(self, label: str) -> int: ...


def _tail(text: str) -> str:
    return text if len(text) <= _OUTPUT_LIMIT else "[truncated]\n" + text[-_OUTPUT_LIMIT:]


class DockerRunner:
    name = "docker"

    def __init__(self, image: str, limits: Limits | None = None, *, docker: str = "docker") -> None:
        if not _IMAGE.fullmatch(image):
            raise EngineeringError("bad_image", "sandbox image name is not valid")
        self.image = image
        self.limits = limits or Limits()
        self.docker = docker

    def _docker(self, *args: str, timeout: float = 20.0) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [self.docker, *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            env={"PATH": os.environ.get("PATH", "/usr/bin:/bin")},
        )

    def available(self) -> tuple[bool, str]:
        if shutil.which(self.docker) is None:
            return False, "docker_cli_missing"
        try:
            done = self._docker("info", "--format", "{{.ServerVersion}}")
        except (OSError, subprocess.TimeoutExpired):
            return False, "docker_daemon_unreachable"
        if done.returncode != 0:
            return False, "docker_daemon_unreachable"
        image = self._docker("image", "inspect", self.image)
        if image.returncode != 0:
            return False, "sandbox_image_missing"
        return True, "ok"

    def command(
        self, workspace: Path, cwd: str, argv: list[str], *, name: str, label: str
    ) -> list[str]:
        workdir = "/workspace" if cwd in {"", "."} else f"/workspace/{cwd}"
        return [
            self.docker,
            "run",
            "--rm",
            "--name",
            name,
            "--label",
            f"thanos.workspace={label}",
            "--network",
            "none",
            "--cpus",
            self.limits.cpus,
            "--memory",
            self.limits.memory,
            "--memory-swap",
            self.limits.memory,
            "--pids-limit",
            str(self.limits.pids),
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--read-only",
            "--tmpfs",
            self.limits.tmpfs,
            "--user",
            "65534:65534",
            "--env",
            "HOME=/tmp",
            "--env",
            "PYTHONDONTWRITEBYTECODE=1",
            "--volume",
            f"{workspace.resolve()}:/workspace:rw",
            "--workdir",
            workdir,
            self.image,
            *argv,
        ]

    def run(
        self, workspace: Path, cwd: str, argv: list[str], *, timeout: float, label: str
    ) -> ExecResult:
        started = utc_now()
        clock = time.monotonic()
        ok, reason = self.available()
        if not ok:
            return ExecResult(
                argv, cwd, "blocked", None, "", "", started, 0.0, "none", self.image, "none", reason
            )
        name = f"thanos-{label}-{uuid.uuid4().hex[:8]}"
        command = self.command(workspace, cwd, argv, name=name, label=label)
        try:
            done = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=min(timeout, self.limits.timeout_seconds),
                check=False,
                env={"PATH": os.environ.get("PATH", "/usr/bin:/bin")},
            )
        except subprocess.TimeoutExpired as exc:
            self._docker("kill", name)
            return ExecResult(
                argv,
                cwd,
                "timeout",
                None,
                _tail(_text(exc.stdout)),
                _tail(_text(exc.stderr)),
                started,
                round(time.monotonic() - clock, 3),
                "docker",
                self.image,
                "none",
                "execution_timeout",
            )
        except OSError as exc:
            return ExecResult(
                argv,
                cwd,
                "error",
                None,
                "",
                str(exc)[:300],
                started,
                0.0,
                "docker",
                self.image,
                "none",
                "docker_failed",
            )
        return ExecResult(
            argv,
            cwd,
            "completed",
            done.returncode,
            _tail(done.stdout),
            _tail(done.stderr),
            started,
            round(time.monotonic() - clock, 3),
            "docker",
            self.image,
            "none",
        )

    def processes(self, label: str) -> list[dict[str, str]]:
        try:
            done = self._docker(
                "ps",
                "--filter",
                f"label=thanos.workspace={label}",
                "--format",
                "{{.ID}}\t{{.Status}}",
            )
        except (OSError, subprocess.TimeoutExpired):
            return []
        rows = []
        for line in done.stdout.splitlines():
            ident, _, status = line.partition("\t")
            rows.append({"container": ident, "status": status})
        return rows

    def kill(self, label: str) -> int:
        killed = 0
        for row in self.processes(label):
            if self._docker("kill", row["container"]).returncode == 0:
                killed += 1
        return killed


def _text(value: object) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value if isinstance(value, str) else ""


class DisabledRunner:
    """Used when the operator turns execution off. Every run is blocked."""

    name = "disabled"

    def available(self) -> tuple[bool, str]:
        return False, "sandbox_disabled"

    def run(
        self, workspace: Path, cwd: str, argv: list[str], *, timeout: float, label: str
    ) -> ExecResult:
        return ExecResult(
            argv,
            cwd,
            "blocked",
            None,
            "",
            "",
            utc_now(),
            0.0,
            "none",
            None,
            "none",
            "sandbox_disabled",
        )

    def processes(self, label: str) -> list[dict[str, str]]:
        return []

    def kill(self, label: str) -> int:
        return 0


@dataclass
class Workspace:
    workspace_id: str
    project_id: str
    path: str
    base_commit: str
    branch: str
    created_at: str
    status: str = "ready"  # ready | cleaned
    source_dirty: bool = False
    history: list[dict[str, object]] = field(default_factory=list)
    git_dir: str = ""

    def public(self) -> dict[str, object]:
        body = asdict(self)
        body["history"] = self.history[-50:]
        return body


class WorkspaceManager:
    """Per-task clones under one private base directory."""

    def __init__(
        self,
        base: Path,
        runner: Runner,
        *,
        programs: frozenset[str] = DEFAULT_PROGRAMS,
    ) -> None:
        self.base = base
        self.runner = runner
        self.programs = programs

    def _ensure_base(self) -> Path:
        self.base.mkdir(parents=True, exist_ok=True)
        os.chmod(self.base, 0o700)
        return self.base.resolve()

    def create(self, project_id: str, source: Path, *, source_dirty: bool) -> Workspace:
        base = self._ensure_base()
        workspace_id = uuid.uuid4().hex[:12]
        dest = base / f"ws-{workspace_id}"
        commit = clone_local(source, dest)
        branch = f"thanos/{workspace_id}"
        Git(dest).run("checkout", "--quiet", "-b", branch)
        git_dir = base / f"ws-{workspace_id}.git"
        shutil.move(str(dest / ".git"), str(git_dir))
        # Tool caches written inside the container never reach a checkpoint commit.
        exclude = git_dir / "info" / "exclude"
        exclude.parent.mkdir(parents=True, exist_ok=True)
        with exclude.open("a", encoding="utf-8") as handle:
            handle.write("\n".join(_CACHE_PATTERNS) + "\n")
        share_with_sandbox(dest)
        return Workspace(
            workspace_id,
            project_id,
            str(dest),
            commit,
            branch,
            utc_now(),
            source_dirty=source_dirty,
            git_dir=str(git_dir),
        )

    def git(self, workspace: Workspace) -> Git:
        """Git for a workspace, always with the git directory outside the mount."""

        root = self.root(workspace)
        git_dir = Path(workspace.git_dir).resolve() if workspace.git_dir else None
        if git_dir is None or git_dir.parent != self.base.resolve() or not git_dir.is_dir():
            raise EngineeringError("workspace_git_missing", "workspace git directory is gone", 410)
        return Git(root, git_dir=git_dir)

    def root(self, workspace: Workspace) -> Path:
        if workspace.status != "ready":
            raise EngineeringError("workspace_cleaned", "the workspace was cleaned up", 410)
        path = Path(workspace.path).resolve()
        if path.parent != self.base.resolve():
            raise EngineeringError("workspace_outside_base", "workspace path is not managed", 403)
        return path

    def execute(
        self, workspace: Workspace, argv: list[str], *, cwd: str = ".", timeout: float = 600.0
    ) -> ExecResult:
        if not argv or not all(isinstance(part, str) and part for part in argv):
            raise EngineeringError("bad_command", "a non-empty argument list is required")
        if argv[0] not in self.programs:
            raise EngineeringError(
                "program_not_allowed", f"{argv[0]} is not an allowed program", 403
            )
        root = self.root(workspace)
        if cwd not in {"", "."}:
            from ai.engineering.paths import resolve_inside

            if not resolve_inside(root, cwd).is_dir():
                raise EngineeringError("bad_cwd", "working directory does not exist", 404)
        result = self.runner.run(root, cwd, argv, timeout=timeout, label=workspace.workspace_id)
        workspace.history.append(
            {
                "argv": argv,
                "cwd": cwd,
                "status": result.status,
                "exit_code": result.exit_code,
                "isolation": result.isolation,
                "started_at": result.started_at,
                "duration_seconds": result.duration_seconds,
                "reason": result.reason,
            }
        )
        return result

    def usage(self, workspace: Workspace) -> dict[str, object]:
        if workspace.status != "ready":
            return {"bytes": 0, "processes": []}
        total = 0
        for path in Path(workspace.path).rglob("*"):
            if path.is_file() and not path.is_symlink():
                total += path.stat().st_size
        return {"bytes": total, "processes": self.runner.processes(workspace.workspace_id)}

    def cleanup(self, workspace: Workspace) -> None:
        if workspace.status != "ready":
            return
        self.runner.kill(workspace.workspace_id)
        path = self.root(workspace)
        shutil.rmtree(path)
        if workspace.git_dir:
            git_dir = Path(workspace.git_dir).resolve()
            if git_dir.parent == self.base.resolve() and git_dir.is_dir():
                shutil.rmtree(git_dir)
        workspace.status = "cleaned"
