"""Change sets applied to a workspace. All operations validate first, then apply together.

Operations:

- ``create``  path, content         new file only
- ``replace`` path, old, new        ``old`` must occur exactly once
- ``delete``  path                  needs ``allow_delete`` (an approved request)
- ``move``    path, to              target must not exist

A full-file overwrite is not an operation: edits are targeted replacements.
"""

from __future__ import annotations

import difflib
import hashlib
from dataclasses import dataclass, field
from pathlib import Path

from ai.engineering.errors import EngineeringError
from ai.engineering.paths import resolve_inside

MAX_OPERATIONS = 50
MAX_FILE_BYTES = 1_000_000
OPERATIONS = frozenset({"create", "replace", "delete", "move"})


def _sha(text: str | None) -> str | None:
    return None if text is None else hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass
class FileChange:
    path: str
    action: str
    before: str | None
    after: str | None
    moved_from: str | None = None

    def stats(self) -> tuple[int, int]:
        before = (self.before or "").splitlines()
        after = (self.after or "").splitlines()
        added = removed = 0
        for line in difflib.ndiff(before, after):
            if line.startswith("+ "):
                added += 1
            elif line.startswith("- "):
                removed += 1
        return added, removed

    def record(self) -> dict[str, object]:
        added, removed = self.stats()
        return {
            "path": self.path,
            "action": self.action,
            "moved_from": self.moved_from,
            "before_sha256": _sha(self.before),
            "after_sha256": _sha(self.after),
            "lines_added": added,
            "lines_removed": removed,
        }


@dataclass
class ChangeSet:
    changes: list[FileChange] = field(default_factory=list)
    explanation: str = ""

    def diff(self) -> str:
        chunks: list[str] = []
        for change in self.changes:
            source = change.moved_from or change.path
            before = (change.before or "").splitlines(keepends=True)
            after = (change.after or "").splitlines(keepends=True)
            from_name = "/dev/null" if change.before is None else f"a/{source}"
            to_name = "/dev/null" if change.after is None else f"b/{change.path}"
            chunks.extend(difflib.unified_diff(before, after, from_name, to_name))
            if chunks and not chunks[-1].endswith("\n"):
                chunks[-1] += "\n\\ No newline at end of file\n"
        return "".join(chunks)

    def records(self) -> list[dict[str, object]]:
        return [change.record() for change in self.changes]

    def paths(self) -> list[str]:
        return sorted({change.path for change in self.changes})


def _read(root: Path, rel: str) -> str | None:
    target = resolve_inside(root, rel)
    if not target.exists():
        return None
    if not target.is_file():
        raise EngineeringError("not_a_file", f"{rel} is not a regular file", 409)
    raw = target.read_bytes()
    if len(raw) > MAX_FILE_BYTES:
        raise EngineeringError("file_too_large", f"{rel} is larger than the edit limit", 413)
    if b"\x00" in raw:
        raise EngineeringError("binary_file", f"{rel} looks binary and is not edited", 415)
    return raw.decode("utf-8")


def plan_changes(
    root: Path,
    operations: list[dict[str, object]],
    *,
    allow_delete: bool = False,
) -> ChangeSet:
    """Validate operations against the current tree. Nothing is written."""

    if not operations:
        raise EngineeringError("empty_change", "no operation was supplied")
    if len(operations) > MAX_OPERATIONS:
        raise EngineeringError("too_many_operations", f"at most {MAX_OPERATIONS} operations")
    virtual: dict[str, str | None] = {}
    originals: dict[str, str | None] = {}
    moves: dict[str, str] = {}

    def current(rel: str) -> str | None:
        if rel not in virtual:
            value = _read(root, rel)
            virtual[rel] = value
            originals[rel] = value
        return virtual[rel]

    for number, op in enumerate(operations, start=1):
        kind = op.get("op")
        rel = op.get("path")
        if kind not in OPERATIONS or not isinstance(rel, str):
            raise EngineeringError("bad_operation", f"operation {number} is not recognised")
        resolve_inside(root, rel)
        existing = current(rel)
        if kind == "create":
            content = op.get("content")
            if not isinstance(content, str):
                raise EngineeringError("bad_operation", f"operation {number} needs content")
            if existing is not None:
                raise EngineeringError(
                    "file_exists", f"{rel} exists; use replace for a targeted edit", 409
                )
            if len(content.encode("utf-8")) > MAX_FILE_BYTES:
                raise EngineeringError("file_too_large", f"{rel} exceeds the edit limit", 413)
            virtual[rel] = content
        elif kind == "replace":
            old, new = op.get("old"), op.get("new")
            if not isinstance(old, str) or not isinstance(new, str) or not old:
                raise EngineeringError("bad_operation", f"operation {number} needs old and new")
            if existing is None:
                raise EngineeringError("file_missing", f"{rel} does not exist", 404)
            count = existing.count(old)
            if count != 1:
                raise EngineeringError(
                    "patch_does_not_apply",
                    f"operation {number}: the old text occurs {count} times in {rel}",
                    409,
                )
            virtual[rel] = existing.replace(old, new, 1)
        elif kind == "delete":
            if not allow_delete:
                raise EngineeringError(
                    "delete_requires_approval", f"deleting {rel} needs an approved request", 403
                )
            if existing is None:
                raise EngineeringError("file_missing", f"{rel} does not exist", 404)
            virtual[rel] = None
        else:
            target = op.get("to")
            if not isinstance(target, str):
                raise EngineeringError("bad_operation", f"operation {number} needs to")
            resolve_inside(root, target)
            if existing is None:
                raise EngineeringError("file_missing", f"{rel} does not exist", 404)
            if current(target) is not None:
                raise EngineeringError("file_exists", f"{target} already exists", 409)
            virtual[target] = existing
            virtual[rel] = None
            moves[target] = rel

    changes: list[FileChange] = []
    for rel in sorted(virtual):
        before, after = originals.get(rel), virtual[rel]
        if rel in moves:
            source = moves[rel]
            changes.append(FileChange(rel, "move", originals.get(source), after, moved_from=source))
            continue
        if rel in moves.values() and after is None:
            continue
        if before == after:
            continue
        if before is None:
            action = "create"
        elif after is None:
            action = "delete"
        else:
            action = "modify"
        changes.append(FileChange(rel, action, before, after))
    if not changes:
        raise EngineeringError("no_effect", "the operations do not change any file", 409)
    return ChangeSet(changes)


def apply_changes(root: Path, change_set: ChangeSet) -> None:
    """Write a validated change set. Re-checks each file's original content first."""

    for change in change_set.changes:
        source = change.moved_from or change.path
        if _read(root, source) != change.before:
            raise EngineeringError(
                "workspace_changed", f"{source} changed after the patch was planned", 409
            )
    written: list[tuple[str, str | None]] = []
    try:
        for change in change_set.changes:
            if change.moved_from:
                resolve_inside(root, change.moved_from).unlink()
                written.append((change.moved_from, change.before))
            target = resolve_inside(root, change.path)
            previous = _read(root, change.path) if not change.moved_from else None
            if change.after is None:
                target.unlink()
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(change.after, encoding="utf-8")
            written.append((change.path, previous))
    except OSError as exc:
        for rel, content in reversed(written):
            target = resolve_inside(root, rel)
            if content is None:
                target.unlink(missing_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
        raise EngineeringError("write_failed", "the change set could not be written", 500) from exc


def revert_changes(root: Path, change_set: ChangeSet) -> None:
    """Undo an applied change set if each file still holds what the change wrote."""

    for change in change_set.changes:
        if _read(root, change.path) != change.after:
            raise EngineeringError(
                "revert_conflict", f"{change.path} changed after the patch was applied", 409
            )
    for change in reversed(change_set.changes):
        target = resolve_inside(root, change.path)
        if change.moved_from:
            target.unlink()
            origin = resolve_inside(root, change.moved_from)
            origin.parent.mkdir(parents=True, exist_ok=True)
            origin.write_text(change.before or "", encoding="utf-8")
        elif change.before is None:
            target.unlink(missing_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(change.before, encoding="utf-8")
