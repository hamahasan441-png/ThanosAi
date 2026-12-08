"""Engineering workflows A-J and the deterministic planner that turns one into tasks.

The planner does not call a model. It reads the code index to pick relevant
files and fills every task field. Model work happens later, stage by stage.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import asdict, dataclass, field

from ai.engineering.agents import by_id as agents_by_id
from ai.engineering.code_index import RepoIndex
from ai.engineering.errors import EngineeringError
from ai.engineering.review import PROTECTED

STAGE_KINDS: dict[str, dict[str, object]] = {
    "index": {"tools": ["repo.read"], "risk": "low", "seconds": 60, "writes": False},
    "inspect": {
        "tools": ["repo.read", "repo.search"],
        "risk": "low",
        "seconds": 30,
        "writes": False,
    },
    "recall": {"tools": ["memory.read"], "risk": "low", "seconds": 10, "writes": False},
    "dependency_inventory": {"tools": ["repo.read"], "risk": "low", "seconds": 30, "writes": False},
    "scan": {"tools": ["repo.read"], "risk": "low", "seconds": 60, "writes": False},
    "design": {"tools": ["repo.read"], "risk": "low", "seconds": 120, "writes": False},
    "explain": {"tools": ["repo.read"], "risk": "low", "seconds": 120, "writes": False},
    "baseline_test": {"tools": ["code.exec"], "risk": "medium", "seconds": 900, "writes": False},
    "approval": {"tools": [], "risk": "high", "seconds": 0, "writes": False},
    "patch": {"tools": ["code.patch"], "risk": "medium", "seconds": 300, "writes": True},
    "test": {"tools": ["code.exec"], "risk": "medium", "seconds": 900, "writes": False},
    "review": {"tools": ["repo.read"], "risk": "low", "seconds": 120, "writes": False},
    "checkpoint": {"tools": ["git.checkpoint"], "risk": "low", "seconds": 30, "writes": True},
    "report": {"tools": [], "risk": "low", "seconds": 5, "writes": False},
}


@dataclass(frozen=True)
class Stage:
    kind: str
    agent_id: str | None = None
    note: str = ""


def _s(kind: str, agent: str | None = None, note: str = "") -> Stage:
    return Stage(kind, agent, note)


_CHANGE_TAIL = (_s("test"), _s("review", "code_reviewer"), _s("checkpoint"), _s("report"))

WORKFLOWS: dict[str, dict[str, object]] = {
    "A": {
        "name": "Build a new application",
        "stages": (
            _s("index"),
            _s("design", "software_architect"),
            _s("patch", "senior_developer"),
            *_CHANGE_TAIL,
        ),
    },
    "B": {
        "name": "Add a feature",
        "stages": (
            _s("index"),
            _s("inspect"),
            _s("recall"),
            _s("patch", "senior_developer"),
            *_CHANGE_TAIL,
        ),
    },
    "C": {
        "name": "Fix a bug",
        "stages": (
            _s("index"),
            _s("inspect"),
            _s("recall"),
            _s("baseline_test", None, "reproduce"),
            _s("patch", "debugging_specialist"),
            *_CHANGE_TAIL,
        ),
    },
    "D": {
        "name": "Refactor",
        "stages": (
            _s("index"),
            _s("inspect", None, "dependency map, cycles, duplicates"),
            _s("design", "refactoring_specialist"),
            _s("patch", "refactoring_specialist"),
            *_CHANGE_TAIL,
        ),
    },
    "E": {
        "name": "Upgrade dependencies",
        "stages": (
            _s("index"),
            _s("dependency_inventory"),
            _s("design", "dependency_auditor"),
            _s("approval", None, "dependency change"),
            _s("patch", "senior_developer"),
            *_CHANGE_TAIL,
        ),
    },
    "F": {
        "name": "Security audit",
        "stages": (_s("index"), _s("dependency_inventory"), _s("scan"), _s("report")),
    },
    "G": {
        "name": "Explain a repository",
        "stages": (_s("index"), _s("inspect"), _s("explain", "repository_analyst"), _s("report")),
    },
    "H": {
        "name": "Code quality improvement",
        "stages": (
            _s("index"),
            _s("baseline_test"),
            _s("scan"),
            _s("patch", "refactoring_specialist"),
            *_CHANGE_TAIL,
        ),
    },
    "I": {
        "name": "Android development",
        "stages": (
            _s("index"),
            _s("inspect", None, "Gradle modules"),
            _s("patch", "android_engineer"),
            *_CHANGE_TAIL,
        ),
    },
    "J": {
        "name": "Backend development",
        "stages": (
            _s("index"),
            _s("inspect", None, "API routes and models"),
            _s("patch", "backend_engineer"),
            *_CHANGE_TAIL,
        ),
    },
}

_KEYWORDS = (
    ("C", r"\b(fix|bug|error|crash|fails?|failing|traceback|exception|broken)\b"),
    ("E", r"\b(upgrade|bump|dependenc(y|ies)|version)\b"),
    ("F", r"\b(security audit|vulnerab\w*|audit)\b"),
    ("D", r"\b(refactor\w*|restructure|extract|cleanup)\b"),
    ("G", r"\b(explain|describe|overview|how does)\b"),
    ("H", r"\b(quality|lint|smell)\b"),
    ("I", r"\b(android|kotlin|compose|gradle)\b"),
    ("J", r"\b(endpoint|api|route|migration|backend|fastapi)\b"),
    ("A", r"\b(new app(lication)?|scaffold|from scratch)\b"),
)


def workflow_stages(
    workflow_id: str, overrides: dict[str, list[dict[str, str]]] | None = None
) -> list[Stage]:
    if overrides and workflow_id in overrides:
        stages = [
            Stage(item["kind"], item.get("agent_id"), item.get("note", ""))
            for item in overrides[workflow_id]
        ]
    elif workflow_id in WORKFLOWS:
        stages = list(WORKFLOWS[workflow_id]["stages"])  # type: ignore[arg-type]
    else:
        raise EngineeringError("unknown_workflow", f"workflow {workflow_id} is not defined", 404)
    validate_stages(stages)
    return stages


def validate_stages(stages: list[Stage]) -> None:
    agents = agents_by_id()
    if not stages or stages[0].kind != "index":
        raise EngineeringError("bad_workflow", "a workflow starts with index")
    kinds = [stage.kind for stage in stages]
    for stage in stages:
        if stage.kind not in STAGE_KINDS:
            raise EngineeringError("bad_workflow", f"unknown stage {stage.kind}")
        if stage.agent_id is not None and stage.agent_id not in agents:
            raise EngineeringError("bad_workflow", f"unknown agent {stage.agent_id}")
    if "patch" in kinds:
        after = kinds[kinds.index("patch") :]
        # A change is always tested and reviewed before it is checkpointed.
        for required in ("test", "review", "checkpoint"):
            if required not in after:
                raise EngineeringError(
                    "bad_workflow", f"a patch stage must be followed by {required}"
                )
        if after.index("checkpoint") < max(after.index("test"), after.index("review")):
            raise EngineeringError("bad_workflow", "checkpoint must come after test and review")


def choose_workflow(request: str) -> str:
    lowered = request.lower()
    for workflow_id, pattern in _KEYWORDS:
        if re.search(pattern, lowered):
            return workflow_id
    return "B"


@dataclass
class EngineeringTask:
    task_id: str
    stage: str
    objective: str
    repository: dict[str, object]
    relevant_files: list[str]
    planned_changes: str
    depends_on: list[str]
    risk: str
    required_permissions: list[str]
    validation: str
    expected_outputs: str
    budget: dict[str, int]
    rollback: str
    agent_id: str | None = None
    status: str = "pending"
    result: dict[str, object] = field(default_factory=dict)

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


_VALIDATION = {
    "index": "index built from the workspace commit; parse errors listed",
    "inspect": "relevant files exist at the indexed commit",
    "recall": "memory hits are shown as untrusted context, never as facts",
    "dependency_inventory": "every manifest parsed or listed in notes",
    "scan": "findings name file and line",
    "design": "plan text names files that exist in the index",
    "explain": "explanation cites indexed files",
    "baseline_test": "command executed in the sandbox, or recorded as not_run",
    "approval": "an operator decision is recorded",
    "patch": "operations validate against the workspace and apply cleanly",
    "test": "targeted tests then the full suite pass in the sandbox",
    "review": "no unaccepted critical finding",
    "checkpoint": "a commit exists on the task branch in the workspace",
    "report": "report states what was and was not verified",
}
_OUTPUTS = {
    "patch": "unified diff and change records",
    "test": "test evidence records",
    "review": "review findings",
    "checkpoint": "workspace commit id",
    "report": "engineering report",
}


def plan(
    request: str,
    *,
    project: dict[str, object],
    index: RepoIndex | None,
    workflow_id: str | None = None,
    overrides: dict[str, list[dict[str, str]]] | None = None,
) -> dict[str, object]:
    text = " ".join(request.split())
    if not text:
        raise EngineeringError("empty_request", "an engineering request is required")
    if len(text) > 8000:
        raise EngineeringError("request_too_long", "request exceeds 8000 characters")
    chosen = workflow_id or choose_workflow(text)
    stages = workflow_stages(chosen, overrides)
    relevant: list[str] = []
    if index is not None:
        for hit in index.search(text, limit=20):
            path = str(hit["path"])
            if path not in relevant:
                relevant.append(path)
        relevant = relevant[:8]
    protected = [path for path in relevant if any(p.search(path) for p in PROTECTED)]
    deleting = bool(re.search(r"\b(delete|remove)\b.*\b(file|module|folder)s?\b", text.lower()))
    agents = agents_by_id()
    repository = {
        "project_id": project.get("project_id"),
        "commit": project.get("head"),
        "branch": project.get("branch"),
    }
    tasks: list[EngineeringTask] = []
    previous: str | None = None
    for number, stage in enumerate(stages, start=1):
        spec = STAGE_KINDS[stage.kind]
        risk = str(spec["risk"])
        if stage.kind == "patch" and (protected or deleting):
            risk = "high"
        tokens = agents[stage.agent_id].max_output_tokens if stage.agent_id else 0
        task = EngineeringTask(
            task_id=f"t{number}",
            stage=stage.kind,
            objective=f"{stage.kind}: {stage.note}" if stage.note else stage.kind,
            repository=repository,
            relevant_files=relevant
            if stage.kind in {"inspect", "patch", "design", "explain"}
            else [],
            planned_changes=(
                "Targeted operations inside the task workspace only; the source is untouched."
                if spec["writes"] and stage.kind == "patch"
                else (
                    "Commit on the workspace task branch." if stage.kind == "checkpoint" else "none"
                )
            ),
            depends_on=[previous] if previous else [],
            risk=risk,
            required_permissions=list(spec["tools"]),  # type: ignore[arg-type]
            validation=_VALIDATION[stage.kind],
            expected_outputs=_OUTPUTS.get(stage.kind, "stage record"),
            budget={"seconds": int(spec["seconds"]), "output_tokens": tokens},  # type: ignore[call-overload]
            rollback=(
                "Revert the change set in the workspace, or discard the workspace."
                if spec["writes"]
                else "Nothing to roll back."
            ),
            agent_id=stage.agent_id,
        )
        tasks.append(task)
        previous = task.task_id
    risks = []
    if protected:
        risks.append(f"protected paths are relevant: {', '.join(protected)}")
    if deleting:
        risks.append("the request mentions deletion; deletes need approval")
    if index is None:
        risks.append("no index; relevant files were not identified")
    return {
        "plan_id": uuid.uuid4().hex[:12],
        "request": text,
        "workflow": {"id": chosen, "name": WORKFLOWS.get(chosen, {}).get("name", "custom")},
        "tasks": [task.as_dict() for task in tasks],
        "acceptance_criteria": [
            "every change is inside the task workspace",
            "static review has no unaccepted critical finding",
            "tests executed in the sandbox pass, or the report states they were not run",
            "the report lists the diff, evidence, and rollback",
        ],
        "risks": risks,
        "budget": {
            "seconds": sum(task.budget["seconds"] for task in tasks),
            "output_tokens": sum(task.budget["output_tokens"] for task in tasks),
        },
        "model_calls": "none during planning",
    }
