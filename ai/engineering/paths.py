"""Path checks. Every write stays inside one workspace root and outside `.git`."""

from __future__ import annotations

from pathlib import Path, PurePosixPath

from ai.engineering.errors import EngineeringError

SKIP_DIRS = frozenset(
    {
        ".git",
        ".gradle",
        ".idea",
        ".venv",
        "venv",
        "node_modules",
        "__pycache__",
        ".pytest_cache",
        ".ruff_cache",
        ".mypy_cache",
        "build",
        "dist",
        "target",
        ".next",
    }
)


def resolve_inside(root: Path, relative: str) -> Path:
    """Return ``root/relative`` after refusing escapes, absolute paths, and `.git`."""

    if not relative or "\x00" in relative or "\\" in relative:
        raise EngineeringError("bad_path", "a relative POSIX path is required")
    pure = PurePosixPath(relative)
    if pure.is_absolute() or any(part in {"..", ""} for part in pure.parts):
        raise EngineeringError("path_outside_workspace", "the path leaves the workspace", 403)
    if ".git" in pure.parts:
        raise EngineeringError("git_internal_path", "the .git directory is not editable", 403)
    base = root.resolve()
    target = (base / pure).resolve()
    if target != base and base not in target.parents:
        raise EngineeringError("path_outside_workspace", "the path leaves the workspace", 403)
    return target


def relative_posix(root: Path, path: Path) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()


def iter_files(root: Path, *, limit: int = 20_000) -> list[Path]:
    """Repository files, skipping build output and dependency folders. Symlinks are skipped."""

    found: list[Path] = []
    stack = [root]
    while stack and len(found) < limit:
        current = stack.pop()
        try:
            entries = sorted(current.iterdir(), key=lambda item: item.name)
        except OSError:
            continue
        for entry in entries:
            if entry.is_symlink():
                continue
            if entry.is_dir():
                if entry.name not in SKIP_DIRS:
                    stack.append(entry)
            elif entry.is_file():
                found.append(entry)
                if len(found) >= limit:
                    break
    return sorted(found)
