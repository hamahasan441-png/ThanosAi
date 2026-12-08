"""Git operations without hooks, external diff drivers, or pushes.

A repository's own config can name programs (hooks, fsmonitor, textconv, diff
drivers). Every call overrides those so inspecting an untrusted repository does
not run its code. Nothing here pushes, force-updates, or deletes a branch.
"""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from ai.engineering.errors import EngineeringError

_SAFE_CONFIG = (
    "-c",
    "core.hooksPath=/dev/null",
    "-c",
    "core.fsmonitor=false",
    "-c",
    "core.sshCommand=false",
    "-c",
    "protocol.ext.allow=never",
    "-c",
    "credential.helper=",
    "-c",
    "user.name=THANOS",
    "-c",
    "user.email=thanos@localhost",
    "-c",
    "commit.gpgsign=false",
)
_CREDENTIALS = re.compile(r"(?<=://)[^/@\s]+@")


def _env() -> dict[str, str]:
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": os.environ.get("HOME", "/tmp"),
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_NOSYSTEM": "1",
        "LC_ALL": "C",
    }
    return env


def strip_credentials(url: str) -> str:
    return _CREDENTIALS.sub("", url)


@dataclass(frozen=True)
class GitResult:
    code: int
    stdout: str
    stderr: str


class Git:
    def __init__(self, root: Path, *, git_dir: Path | None = None, timeout: float = 60.0) -> None:
        self.root = root
        # A workspace keeps its git directory outside the sandbox mount, so code
        # that ran in the container cannot plant git config (filters, hooks) that
        # the host would later execute.
        self.git_dir = git_dir
        self.timeout = timeout

    def run(self, *args: str, check: bool = True, stdin: str | None = None) -> GitResult:
        location = ["-C", str(self.root)]
        if self.git_dir is not None:
            location += [f"--git-dir={self.git_dir}", f"--work-tree={self.root}"]
        argv = ["git", *_SAFE_CONFIG, *location, *args]
        try:
            done = subprocess.run(
                argv,
                input=stdin,
                capture_output=True,
                text=True,
                timeout=self.timeout,
                env=_env(),
                check=False,
            )
        except FileNotFoundError as exc:
            raise EngineeringError("git_unavailable", "git is not installed", 503) from exc
        except subprocess.TimeoutExpired as exc:
            raise EngineeringError("git_timeout", f"git {args[0]} timed out", 504) from exc
        result = GitResult(done.returncode, done.stdout, done.stderr)
        if check and done.returncode != 0:
            raise EngineeringError(
                "git_failed",
                f"git {args[0]} exited {done.returncode}: {done.stderr.strip()[:300]}",
                409,
            )
        return result

    def is_repository(self) -> bool:
        result = self.run("rev-parse", "--is-inside-work-tree", check=False)
        return result.code == 0 and result.stdout.strip() == "true"

    def toplevel(self) -> Path:
        return Path(self.run("rev-parse", "--show-toplevel").stdout.strip())

    def head(self) -> str | None:
        result = self.run("rev-parse", "--verify", "HEAD", check=False)
        return result.stdout.strip() if result.code == 0 else None

    def branch(self) -> str | None:
        result = self.run("symbolic-ref", "--short", "-q", "HEAD", check=False)
        return result.stdout.strip() or None

    def remote_url(self) -> str | None:
        result = self.run("remote", "get-url", "origin", check=False)
        if result.code != 0:
            return None
        return strip_credentials(result.stdout.strip()) or None

    def status(self) -> list[dict[str, str]]:
        raw = self.run("status", "--porcelain=v1", "-z", "--untracked-files=all").stdout
        rows = []
        entries = raw.split("\0")
        index = 0
        while index < len(entries):
            entry = entries[index]
            index += 1
            if not entry:
                continue
            code, path = entry[:2], entry[3:]
            row = {"code": code, "path": path}
            if code[0] in {"R", "C"} and index < len(entries):
                row["from"] = entries[index]
                index += 1
            rows.append(row)
        return rows

    def is_clean(self) -> bool:
        return not self.status()

    def branches(self) -> list[dict[str, object]]:
        raw = self.run(
            "for-each-ref", "--format=%(refname:short)\t%(objectname:short)\t%(HEAD)", "refs/heads"
        ).stdout
        rows: list[dict[str, object]] = []
        for line in raw.splitlines():
            name, sha, current = (line.split("\t") + ["", "", ""])[:3]
            rows.append({"name": name, "commit": sha, "current": current == "*"})
        return rows

    def log(self, limit: int = 20) -> list[dict[str, str]]:
        limit = max(1, min(limit, 200))
        result = self.run("log", f"-n{limit}", "--format=%H%x1f%an%x1f%aI%x1f%s", check=False)
        rows = []
        for line in result.stdout.splitlines():
            parts = line.split("\x1f")
            if len(parts) == 4:
                rows.append(
                    {"commit": parts[0], "author": parts[1], "date": parts[2], "subject": parts[3]}
                )
        return rows

    def diff(self, base: str | None = None, *, paths: list[str] | None = None) -> str:
        args = ["diff", "--no-ext-diff", "--no-textconv", "--no-color", "--binary"]
        if base:
            args.append(base)
        if paths:
            args.extend(["--", *paths])
        return self.run(*args).stdout

    def changed_files(self, base: str) -> list[str]:
        out = self.run("diff", "--no-ext-diff", "--name-only", base).stdout
        return [line for line in out.splitlines() if line]

    def checkpoint(self, message: str, *, paths: list[str] | None = None) -> str:
        """Commit ``paths`` (or every change when None). Only staged paths are committed."""

        if paths is None:
            self.run("add", "-A")
        elif paths:
            self.run("add", "-A", "--", *paths)
        if self.run("diff", "--cached", "--quiet", check=False).code == 0:
            head = self.head()
            if head is None:
                raise EngineeringError("nothing_to_checkpoint", "no commit and no change", 409)
            return head
        self.run("commit", "--no-verify", "-q", "-m", message)
        head = self.head()
        assert head is not None
        return head

    def apply_check(self, patch: str, *, reverse: bool = False) -> GitResult:
        args = ["apply", "--check", "--whitespace=nowarn"]
        if reverse:
            args.append("-R")
        return self.run(*args, "-", stdin=patch, check=False)

    def apply(self, patch: str, *, reverse: bool = False) -> None:
        args = ["apply", "--whitespace=nowarn"]
        if reverse:
            args.append("-R")
        self.run(*args, "-", stdin=patch)


def clone_local(source: Path, dest: Path, *, commit: str | None = None) -> str:
    """Clone committed history into ``dest``. Uncommitted source edits are not copied."""

    try:
        done = subprocess.run(
            ["git", *_SAFE_CONFIG, "clone", "--quiet", "--no-hardlinks", str(source), str(dest)],
            capture_output=True,
            text=True,
            timeout=300,
            env=_env(),
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise EngineeringError("git_timeout", "git clone timed out", 504) from exc
    if done.returncode != 0:
        raise EngineeringError("clone_failed", done.stderr.strip()[:300] or "clone failed", 409)
    git = Git(dest)
    if commit:
        git.run("checkout", "--quiet", "--detach", commit)
    head = git.head()
    if head is None:
        raise EngineeringError("empty_repository", "the repository has no commit", 409)
    return head
