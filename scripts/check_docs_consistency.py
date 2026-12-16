"""Fail when the recovery documents disagree with the repository.

Checks facts that can be read from the tree, so a stale claim fails CI
instead of misleading the next reader:

1. Every current-tense "head is `<rev>`" in the status documents names the
   real Alembic head (the one revision no other revision revises).
2. The newest checkpoint in CHECKPOINTS.md is named in DEVELOPMENT_STATUS.md,
   NEXT_ACTIONS.md and the execution journal.
3. The Android versionName is named in DEVELOPMENT_STATUS.md.
4. The execution journal parses and every task has the required fields, with
   a status from the fixed set.
5. The release documents exist.

Usage: python scripts/check_docs_consistency.py [--root PATH]
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

STATUS_DOCS = ("docs/DEVELOPMENT_STATUS.md", "PROJECT_MEMORY.md")
RELEASE_DOCS = (
    "docs/MASTER_AUDIT_2026.md",
    "docs/VERIFICATION_MATRIX.md",
    "docs/RELEASE_READINESS.md",
    "docs/NEXT_ACTIONS.md",
)
JOURNAL = "docs/EXECUTION_JOURNAL.json"
JOURNAL_TASK_FIELDS = ("id", "title", "status", "files", "verification")
JOURNAL_STATUSES = {"done", "in_progress", "pending", "blocked", "not_run"}

REVISION = re.compile(r'^revision: str = "([^"]+)"', re.MULTILINE)
DOWN = re.compile(r'^down_revision: str \| None = (?:"([^"]+)"|None)', re.MULTILINE)
HEAD_CLAIM = re.compile(r"[Hh]ead is `([0-9A-Za-z_]+)`")
CHECKPOINT = re.compile(r"^## (CP-(\d{3}))\b", re.MULTILINE)
VERSION_NAME = re.compile(r'versionName = "([^"]+)"')
APP_VERSION = re.compile(r'APP_VERSION = "([^"]+)"')


def alembic_head(root: Path) -> str:
    revisions: set[str] = set()
    revised: set[str] = set()
    for path in sorted((root / "backend/migrations/versions").glob("*.py")):
        text = path.read_text(encoding="utf-8")
        rev = REVISION.search(text)
        if rev is None:
            continue
        revisions.add(rev.group(1))
        down = DOWN.search(text)
        if down and down.group(1):
            revised.add(down.group(1))
    heads = sorted(revisions - revised)
    if len(heads) != 1:
        raise SystemExit(f"expected one Alembic head, found {heads}")
    return heads[0]


def latest_checkpoint(root: Path) -> str:
    found = CHECKPOINT.findall((root / "CHECKPOINTS.md").read_text(encoding="utf-8"))
    if not found:
        raise SystemExit("CHECKPOINTS.md has no '## CP-NNN' heading")
    return max(found, key=lambda m: int(m[1]))[0]


def check(root: Path) -> list[str]:
    problems: list[str] = []
    head = alembic_head(root)
    for rel in STATUS_DOCS:
        for claim in HEAD_CLAIM.findall((root / rel).read_text(encoding="utf-8")):
            if claim != head:
                problems.append(f"{rel} says the migration head is {claim}; it is {head}")

    cp = latest_checkpoint(root)
    for rel in ("docs/DEVELOPMENT_STATUS.md", "NEXT_ACTIONS.md"):
        if cp not in (root / rel).read_text(encoding="utf-8"):
            problems.append(f"{rel} does not name the newest checkpoint {cp}")

    gradle = (root / "android/app/build.gradle.kts").read_text(encoding="utf-8")
    version = VERSION_NAME.search(gradle)
    if version is None:
        problems.append("android/app/build.gradle.kts has no versionName")
    elif version.group(1) not in (root / "docs/DEVELOPMENT_STATUS.md").read_text(encoding="utf-8"):
        problems.append(
            f"docs/DEVELOPMENT_STATUS.md does not name the app version {version.group(1)}"
        )
    # Master Plan v1 D6/WP9: app version and backend APP_VERSION must match.
    version_py = root / "backend/app/core/version.py"
    if version_py.is_file():
        backend_version = APP_VERSION.search(version_py.read_text(encoding="utf-8"))
        if backend_version is None:
            problems.append("backend/app/core/version.py has no APP_VERSION")
        elif version is not None and backend_version.group(1) != version.group(1):
            problems.append(
                f"backend APP_VERSION {backend_version.group(1)} != Android versionName "
                f"{version.group(1)}"
            )

    for rel in RELEASE_DOCS:
        if not (root / rel).is_file():
            problems.append(f"missing {rel}")

    journal_path = root / JOURNAL
    if not journal_path.is_file():
        problems.append(f"missing {JOURNAL}")
        return problems
    try:
        journal = json.loads(journal_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return [*problems, f"{JOURNAL} is not JSON: {exc}"]
    if journal.get("latest_checkpoint") != cp:
        stated = journal.get("latest_checkpoint")
        problems.append(f"{JOURNAL} latest_checkpoint is {stated}; it is {cp}")
    tasks = journal.get("tasks")
    if not isinstance(tasks, list) or not tasks:
        problems.append(f"{JOURNAL} has no tasks")
        return problems
    seen: set[str] = set()
    for i, task in enumerate(tasks):
        missing = [f for f in JOURNAL_TASK_FIELDS if f not in task]
        if missing:
            problems.append(f"{JOURNAL} task {i} lacks {', '.join(missing)}")
            continue
        if task["id"] in seen:
            problems.append(f"{JOURNAL} repeats task id {task['id']}")
        seen.add(task["id"])
        if task["status"] not in JOURNAL_STATUSES:
            problems.append(f"{JOURNAL} task {task['id']} has status {task['status']!r}")
    return problems


def main(argv: list[str]) -> int:
    root = Path(__file__).resolve().parents[1]
    if len(argv) == 2 and argv[0] == "--root":
        root = Path(argv[1]).resolve()
    elif argv:
        print(__doc__.strip().splitlines()[-1], file=sys.stderr)
        return 2
    problems = check(root)
    for problem in problems:
        print(f"docs inconsistency: {problem}", file=sys.stderr)
    if problems:
        return 1
    print(f"docs consistent: head {alembic_head(root)}, "
          f"newest checkpoint {latest_checkpoint(root)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
