"""Process-local run store, with an optional JSON file for restart tests."""

from __future__ import annotations

import json
import os
import threading
from dataclasses import asdict
from pathlib import Path

from ai.agents.protocol import Approval, Run, Task, WorkspaceItem


class RunStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path
        self._lock = threading.Lock()
        self.runs: dict[str, Run] = {}
        self.approvals: dict[str, Approval] = {}
        self.idempotency: dict[str, str] = {}
        if path is not None and path.is_file():
            self._load(path.read_text(encoding="utf-8"))

    def save(self) -> None:
        if self.path is None:
            return
        payload = {
            "runs": {key: _run_dict(run) for key, run in self.runs.items()},
            "approvals": {key: asdict(item) for key, item in self.approvals.items()},
            "idempotency": self.idempotency,
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Write then rename so a crash mid-write does not leave a truncated file.
        scratch = self.path.with_name(f"{self.path.name}.{os.getpid()}.tmp")
        scratch.write_text(json.dumps(payload), encoding="utf-8")
        os.replace(scratch, self.path)

    def _load(self, raw: str) -> None:
        data = json.loads(raw)
        self.idempotency = dict(data.get("idempotency", {}))
        self.approvals = {
            key: Approval(**value) for key, value in data.get("approvals", {}).items()
        }
        self.runs = {key: _run_from(value) for key, value in data.get("runs", {}).items()}


def _run_dict(run: Run) -> dict[str, object]:
    body = asdict(run)
    return body


def _run_from(data: dict[str, object]) -> Run:
    tasks = [
        Task(
            **{
                **item,
                "capabilities": tuple(item["capabilities"]),
                "depends_on": tuple(item["depends_on"]),
            }
        )
        for item in data["tasks"]  # type: ignore[index]
    ]
    workspace = [WorkspaceItem(**item) for item in data["workspace"]]  # type: ignore[arg-type]
    fields = dict(data)
    fields["tasks"] = tasks
    fields["workspace"] = workspace
    return Run(**fields)  # type: ignore[arg-type]
