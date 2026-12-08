"""Failure parsing and ranked hypotheses.

Hypothesis states:

- ``unverified_hypothesis``: suggested by the error text alone.
- ``probable_cause``: the error points into a file that changed, or the index
  shows the named symbol is missing.
- ``confirmed_root_cause``: set only by the engine after a fix made the
  reproducing command pass. This module never assigns it.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass, field

from ai.engineering.code_index import RepoIndex

_PY_FRAME = re.compile(r'^\s*File "([^"]+)", line (\d+), in (\S+)', re.M)
_PY_EXC = re.compile(r"^([A-Za-z_][\w.]*(?:Error|Exception|Exit|Interrupt|Warning)):\s?(.*)$", re.M)
_PYTEST_FAILED = re.compile(r"^FAILED (\S+?)(?: - (.*))?$", re.M)
_KOTLIN = re.compile(r"^e: (?:file://)?(\S+?\.kts?):(\d+):(\d+) (.+)$", re.M)
_KOTLIN_OLD = re.compile(r"^e: (\S+?\.kts?): \((\d+), (\d+)\): (.+)$", re.M)
_GRADLE = re.compile(r"\* What went wrong:\n(.+?)(?:\n\n|\n\*)", re.S)
_RUFF = re.compile(r"^(\S+\.py):(\d+):(\d+): ([A-Z]+\d+) (.+)$", re.M)
_MYPY = re.compile(r"^(\S+\.py):(\d+): error: (.+)$", re.M)
_TSC = re.compile(r"^(\S+\.tsx?)\((\d+),(\d+)\): error (TS\d+): (.+)$", re.M)
_MISSING_MODULE = re.compile(r"No module named '([\w.]+)'")
_CANNOT_IMPORT = re.compile(r"cannot import name '(\w+)' from '([\w.]+)'")
_ATTRIBUTE = re.compile(r"'?(\w+)'? object has no attribute '(\w+)'")
_ARGS = re.compile(r"(\w+)\(\) (?:takes|got|missing)")


@dataclass
class Location:
    path: str
    line: int
    detail: str = ""


@dataclass
class Failure:
    kind: str
    error_type: str | None
    message: str
    locations: list[Location] = field(default_factory=list)
    failed_tests: list[str] = field(default_factory=list)

    @property
    def signature(self) -> str:
        top = self.locations[-1] if self.locations else None
        basis = (
            f"{self.kind}|{self.error_type}|{top.path if top else ''}|{_normalize(self.message)}"
        )
        return hashlib.sha256(basis.encode()).hexdigest()[:16]

    def as_dict(self) -> dict[str, object]:
        body = asdict(self)
        body["signature"] = self.signature
        return body


@dataclass
class Hypothesis:
    statement: str
    status: str
    score: float
    evidence: list[str]
    verification: str

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


def _normalize(message: str) -> str:
    text = re.sub(r"0x[0-9a-f]+", "0x", message.lower())
    text = re.sub(r"\d+", "n", text)
    return " ".join(text.split())[:200]


def _repo_path(raw: str, known: set[str]) -> str:
    cleaned = raw.replace("\\", "/")
    if cleaned in known:
        return cleaned
    for rel in known:
        if cleaned.endswith(f"/{rel}"):
            return rel
    return cleaned


def parse(text: str, *, known_files: set[str] | None = None) -> Failure:
    known = known_files or set()
    if _GRADLE.search(text) or _KOTLIN.search(text) or _KOTLIN_OLD.search(text):
        locations = [
            Location(_repo_path(path, known), int(line), message)
            for path, line, _col, message in _KOTLIN.findall(text) + _KOTLIN_OLD.findall(text)
        ]
        wrong = _GRADLE.search(text)
        message = (wrong.group(1).strip() if wrong else (locations[0].detail if locations else ""))[
            :500
        ]
        kind = "kotlin_compile" if locations else "gradle_build"
        return Failure(kind, None, message, locations)
    if "ResolutionImpossible" in text or "conflicting dependencies" in text or "ERESOLVE" in text:
        line = next((row for row in text.splitlines() if "conflict" in row.lower()), text[:200])
        return Failure("dependency_conflict", None, line.strip()[:500])
    tsc = _TSC.findall(text)
    if tsc:
        locations = [
            Location(_repo_path(p, known), int(n), f"{code} {msg}") for p, n, _c, code, msg in tsc
        ]
        return Failure("type_error", "TypeScript", locations[0].detail, locations)
    frames = [Location(_repo_path(p, known), int(n), fn) for p, n, fn in _PY_FRAME.findall(text)]
    exceptions = _PY_EXC.findall(text)
    failed = [item for item, _msg in _PYTEST_FAILED.findall(text)]
    if exceptions or frames:
        error_type, message = exceptions[-1] if exceptions else (None, "")
        short = (error_type or "").rsplit(".", 1)[-1]
        if short in {"ModuleNotFoundError", "ImportError"}:
            kind = "import_error"
        elif short in {"SyntaxError", "IndentationError", "TabError"}:
            kind = "syntax_error"
        elif short == "TypeError":
            kind = "type_error"
        elif short in {"OperationalError", "IntegrityError", "ProgrammingError"}:
            kind = "database_error"
        elif short in {"HTTPStatusError", "ConnectError", "ReadTimeout"}:
            kind = "api_failure"
        elif failed or short == "AssertionError":
            kind = "test_failure"
        else:
            kind = "runtime_exception"
        if kind == "syntax_error" and not frames:
            match = re.search(r'File "([^"]+)", line (\d+)', text)
            if match:
                frames = [Location(_repo_path(match.group(1), known), int(match.group(2)))]
        return Failure(kind, error_type, message.strip()[:500], frames, failed)
    lint = _RUFF.findall(text)
    if lint:
        locations = [
            Location(_repo_path(p, known), int(n), f"{code} {msg}") for p, n, _c, code, msg in lint
        ]
        return Failure("lint", "ruff", locations[0].detail, locations)
    mypy = _MYPY.findall(text)
    if mypy:
        locations = [Location(_repo_path(p, known), int(n), msg) for p, n, msg in mypy]
        return Failure("type_error", "mypy", locations[0].detail, locations)
    if failed:
        return Failure("test_failure", None, "pytest reported failures", [], failed)
    first = next((row.strip() for row in text.splitlines() if row.strip()), "")
    return Failure("unknown", None, first[:500])


def hypotheses(
    failure: Failure,
    *,
    index: RepoIndex | None = None,
    recently_changed: list[str] | None = None,
) -> list[Hypothesis]:
    changed = set(recently_changed or [])
    found: list[Hypothesis] = []
    repo_frames = [loc for loc in failure.locations if index is None or loc.path in index.files]
    deepest = (
        repo_frames[-1] if repo_frames else (failure.locations[-1] if failure.locations else None)
    )

    def add(
        statement: str, score: float, evidence: list[str], verification: str, probable: bool
    ) -> None:
        status = "probable_cause" if probable else "unverified_hypothesis"
        found.append(Hypothesis(statement, status, round(score, 2), evidence, verification))

    message = failure.message
    if failure.kind == "import_error":
        missing = _MISSING_MODULE.search(message)
        name = _CANNOT_IMPORT.search(message)
        if missing:
            module = missing.group(1)
            local = bool(index and index.resolve_module(module))
            if local:
                add(
                    f"`{module}` exists in the repository but is not on the run's import path.",
                    0.7,
                    [f"index resolves {module} to {index.resolve_module(module)}"],  # type: ignore
                    "Run the command from the package root or fix the package layout.",
                    True,
                )
            else:
                add(
                    f"`{module}` is not installed, or the dependency is undeclared.",
                    0.6,
                    [f"error text: No module named '{module}'"],
                    "Check the dependency manifest and the environment image.",
                    False,
                )
        if name:
            symbol, module = name.groups()
            defined = index.definitions(symbol) if index else []
            add(
                f"`{symbol}` was renamed, moved, or removed from `{module}`.",
                0.75 if index is not None and not defined else 0.5,
                [f"definitions of {symbol} in the index: {len(defined)}"],
                f"Search the index for `{symbol}` and update the import.",
                index is not None and not defined,
            )
    if failure.kind == "syntax_error" and deepest:
        add(
            f"Syntax error in {deepest.path} near line {deepest.line}.",
            0.9,
            [f"{failure.error_type}: {message}"],
            "Parse the file again after the edit.",
            True,
        )
    if failure.kind == "type_error":
        args = _ARGS.search(message)
        if args:
            fn = args.group(1)
            callers = index.callers(fn) if index else []
            add(
                f"A call to `{fn}` does not match its signature.",
                0.65,
                [message, f"name-resolved call sites: {len(callers)}"],
                f"Compare the definition of `{fn}` with its call sites.",
                False,
            )
    attribute = _ATTRIBUTE.search(message)
    if attribute:
        owner, attr = attribute.groups()
        add(
            f"`{owner}` has no attribute `{attr}`: wrong object type, or a rename.",
            0.55,
            [message],
            f"Find where `{attr}` is defined and what object reaches this line.",
            False,
        )
    if failure.kind == "dependency_conflict":
        add(
            "Two dependency constraints cannot be satisfied together.",
            0.7,
            [message],
            "Print the resolver tree and relax or align one pin.",
            False,
        )
    if failure.kind == "database_error":
        add(
            "The schema or connection does not match what the code expects.",
            0.5,
            [message],
            "Check migrations applied versus the model definitions.",
            False,
        )
    if failure.kind in {"kotlin_compile", "gradle_build"}:
        add(
            "The Android build failed at the reported compiler location or Gradle step.",
            0.6 if failure.locations else 0.4,
            [message],
            "Re-run the same Gradle task after the fix.",
            bool(failure.locations and failure.locations[0].path in changed),
        )
    if deepest is not None:
        in_changed = deepest.path in changed
        add(
            f"The failing code is at {deepest.path}:{deepest.line}"
            + (" in a file changed by this task." if in_changed else "."),
            0.8 if in_changed else 0.35,
            [f"deepest repository frame {deepest.path}:{deepest.line}"]
            + (["file is in the current diff"] if in_changed else []),
            "Reproduce with the single failing test, then inspect that line.",
            in_changed,
        )
    if failure.kind == "test_failure" and failure.failed_tests:
        add(
            "A behaviour change made an existing expectation fail; the test may be right.",
            0.5,
            [f"failed: {', '.join(failure.failed_tests[:5])}"],
            "Read the assertion before changing code. Do not edit the test to pass.",
            False,
        )
    if not found:
        add(
            "No rule matched this output. More evidence is needed.",
            0.1,
            [message or "empty output"],
            "Collect the full log.",
            False,
        )
    found.sort(key=lambda item: -item.score)
    return found
