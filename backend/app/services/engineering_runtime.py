"""Engineering engine wiring. No roots configured means no project can be registered."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from ai.engineering.engine import EngineeringEngine
from ai.engineering.sandbox import DisabledRunner, DockerRunner, Limits, WorkspaceManager
from app.config.settings import Settings
from app.services.agent_runtime import GatewayCaller


def _roots(raw: str) -> list[Path]:
    out = []
    for part in raw.split(os.pathsep):
        part = part.strip()
        if part and Path(part).is_absolute():
            out.append(Path(part))
    return out


def build_engineering(settings: Settings, memory: object | None) -> EngineeringEngine:
    if settings.sandbox_runtime == "docker":
        limits = Limits(
            cpus=f"{settings.sandbox_cpus:g}",
            memory=f"{settings.sandbox_memory_mb}m",
            pids=settings.sandbox_pids,
            timeout_seconds=settings.sandbox_timeout_seconds,
        )
        runner: DockerRunner | DisabledRunner = DockerRunner(settings.sandbox_image, limits)
    else:
        runner = DisabledRunner()
    base = settings.engineering_workspace_root or str(
        Path(tempfile.gettempdir()) / "thanos-engineering"
    )
    state = settings.engineering_state_path
    return EngineeringEngine(
        roots=_roots(settings.engineering_roots),
        workspaces=WorkspaceManager(Path(base), runner),
        caller=GatewayCaller(settings),
        memory=memory,
        state_path=Path(state) if state else None,
    )
