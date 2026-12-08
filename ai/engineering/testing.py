"""Test discovery, selection, and evidence. An unexecuted test is never reported as passed."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ai.engineering.code_index import RepoIndex, is_test_path
from ai.engineering.paths import iter_files, relative_posix
from ai.engineering.sandbox import ExecResult

_PYTEST_COUNTS = re.compile(r"(\d+) (passed|failed|errors?|skipped|xfailed|xpassed|deselected)")
_TAIL = 6000
_PYTEST_FAILED = re.compile(r"^(?:FAILED|ERROR) (\S+)", re.M)


@dataclass
class Suite:
    suite_id: str
    framework: str
    cwd: str
    argv: list[str]
    kind: str  # unit | lint | build | type_check
    evidence: str

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass
class TestEvidence:
    command: list[str]
    cwd: str
    environment: dict[str, object]
    timestamp: str
    status: str  # passed | failed | not_run | timeout | error
    exit_code: int | None
    output_summary: str
    counts: dict[str, int] = field(default_factory=dict)
    failures: list[str] = field(default_factory=list)
    coverage: str = "not_measured"
    scope: str = "full"
    reason: str | None = None
    output_tail: str = ""

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


def _pytest_root(root: Path, rel_test: str) -> str:
    """Nearest ancestor with pytest configuration, else the test's top directory."""

    current = (root / rel_test).parent
    while True:
        for name in ("pytest.ini", "pyproject.toml", "setup.cfg", "tox.ini"):
            candidate = current / name
            if candidate.is_file():
                text = candidate.read_text(encoding="utf-8", errors="replace")
                if name == "pytest.ini" or "pytest" in text:
                    return relative_posix(root, current) if current != root else "."
        if current.resolve() == root.resolve():
            return "."
        current = current.parent


def discover(root: Path) -> list[Suite]:
    files = [relative_posix(root, path) for path in iter_files(root)]
    suites: list[Suite] = []
    pytest_roots: dict[str, str] = {}
    for rel in files:
        if rel.endswith(".py") and is_test_path(rel) and rel.rsplit("/", 1)[-1].startswith("test_"):
            pytest_roots.setdefault(_pytest_root(root, rel), rel)
    for cwd, example in sorted(pytest_roots.items()):
        suites.append(
            Suite(f"pytest:{cwd}", "pytest", cwd, ["python", "-m", "pytest", "-q"], "unit", example)
        )
    ruff_cfg = [rel for rel in files if rel.rsplit("/", 1)[-1] in {"ruff.toml", ".ruff.toml"}]
    for rel in ruff_cfg:
        cwd = rel.rpartition("/")[0] or "."
        suites.append(Suite(f"ruff:{cwd}", "ruff", cwd, ["ruff", "check", "."], "lint", rel))
    for rel in files:
        if rel.rsplit("/", 1)[-1] != "package.json":
            continue
        try:
            scripts = json.loads((root / rel).read_text(encoding="utf-8")).get("scripts", {})
        except (json.JSONDecodeError, OSError, AttributeError):
            continue
        cwd = rel.rpartition("/")[0] or "."
        if isinstance(scripts, dict) and "test" in scripts:
            suites.append(
                Suite(f"npm:{cwd}", "npm test", cwd, ["npm", "test", "--silent"], "unit", rel)
            )
    settings = [rel for rel in files if re.search(r"(^|/)settings\.gradle(\.kts)?$", rel)]
    for rel in settings:
        cwd = rel.rpartition("/")[0] or "."
        wrapper = f"{cwd}/gradlew" if cwd != "." else "gradlew"
        program = "./gradlew" if wrapper in files else "gradle"
        suites.append(
            Suite(f"gradle:{cwd}", "gradle", cwd, [program, "test", "--offline"], "unit", rel)
        )
    for rel in files:
        name = rel.rsplit("/", 1)[-1]
        cwd = rel.rpartition("/")[0] or "."
        if name == "go.mod":
            suites.append(Suite(f"go:{cwd}", "go test", cwd, ["go", "test", "./..."], "unit", rel))
        elif name == "Cargo.toml" and "[package]" in (root / rel).read_text(errors="replace"):
            suites.append(
                Suite(
                    f"cargo:{cwd}", "cargo test", cwd, ["cargo", "test", "--offline"], "unit", rel
                )
            )
    return suites


def select_python_tests(index: RepoIndex, changed: list[str], suite: Suite) -> list[str]:
    """Test files under ``suite.cwd`` that import a changed module, plus changed tests."""

    selected: set[str] = set()
    for rel in changed:
        if not rel.endswith(".py"):
            continue
        if is_test_path(rel):
            selected.add(rel)
        elif rel in index.files:
            selected.update(index.tests_for(rel))
    prefix = "" if suite.cwd == "." else f"{suite.cwd}/"
    return sorted(
        rel[len(prefix) :]
        for rel in selected
        if rel.startswith(prefix) and Path(rel).name.startswith("test_")
    )


def evidence_from(result: ExecResult, suite: Suite, *, scope: str) -> TestEvidence:
    environment = {"isolation": result.isolation, "image": result.image, "network": result.network}
    if result.status == "blocked":
        return TestEvidence(
            result.argv,
            result.cwd,
            environment,
            result.started_at,
            "not_run",
            None,
            "Not executed: no isolated runner was available.",
            scope=scope,
            reason=result.reason,
        )
    if result.status == "timeout":
        return TestEvidence(
            result.argv,
            result.cwd,
            environment,
            result.started_at,
            "timeout",
            None,
            "Stopped at the time limit.",
            scope=scope,
            reason=result.reason,
        )
    if result.status != "completed":
        return TestEvidence(
            result.argv,
            result.cwd,
            environment,
            result.started_at,
            "error",
            None,
            "The runner failed before the command finished.",
            scope=scope,
            reason=result.reason,
        )
    output = f"{result.stdout}\n{result.stderr}"
    counts: dict[str, int] = {}
    failures: list[str] = []
    if suite.framework == "pytest":
        tail = output.strip().splitlines()[-1:] or [""]
        for number, label in _PYTEST_COUNTS.findall(tail[0]):
            key = "errors" if label.startswith("error") else label
            counts[key] = int(number)
        failures = _PYTEST_FAILED.findall(output)[:50]
    summary = output.strip().splitlines()[-1][:300] if output.strip() else ""
    status = "passed" if result.exit_code == 0 else "failed"
    if suite.framework == "pytest" and result.exit_code == 5:
        status, summary = "failed", "pytest collected no tests (exit 5)"
    return TestEvidence(
        result.argv,
        result.cwd,
        environment,
        result.started_at,
        status,
        result.exit_code,
        summary,
        counts,
        failures,
        scope=scope,
        output_tail=output.strip()[-_TAIL:],
    )
