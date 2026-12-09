"""Typed workflow definitions.

A definition is data: steps, dependencies, mappings and policies. It cannot
carry code. Task steps name a task registered in ``registry.TaskRegistry``;
nothing is imported from a string in a definition.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

STEP_TYPES = (
    "task",
    "condition",
    "parallel",
    "join",
    "delay",
    "approval",
    "emit_event",
    "workflow_call",
)
FIELD_TYPES = ("string", "integer", "number", "boolean", "object", "array")
CONDITION_OPS = ("eq", "ne", "gt", "ge", "lt", "le", "in", "exists", "truthy")
RISKS = ("low", "medium", "high")
# Categories a retry policy may name. Everything else is never retried.
TRANSIENT = (
    "connection",
    "timeout",
    "unavailable",
    "rate_limit",
    "queue",
    "database",
    "worker_lost",
)
MAX_STEPS = 100
MAX_DELAY_S = 7 * 86_400

_STEP_ID = r"^[a-z][a-z0-9_]{0,47}$"
_WORKFLOW_ID = r"^[a-z][a-z0-9_.-]{0,63}$"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FieldSpec(Strict):
    type: Literal["string", "integer", "number", "boolean", "object", "array"]
    required: bool = True
    default: Any = None
    max_length: int | None = Field(default=None, ge=1, le=100_000)
    enum: list[Any] | None = Field(default=None, max_length=100)
    description: str = Field(default="", max_length=300)


class RetryPolicy(Strict):
    max_attempts: int = Field(default=3, ge=1, le=10)
    initial_delay_s: float = Field(default=2.0, ge=0, le=3600)
    multiplier: float = Field(default=2.0, ge=1, le=10)
    max_delay_s: float = Field(default=300.0, ge=0, le=86_400)
    jitter: bool = True
    retry_on: list[str] = Field(default_factory=lambda: list(TRANSIENT))

    @model_validator(mode="after")
    def only_transient(self) -> RetryPolicy:
        bad = [c for c in self.retry_on if c not in TRANSIENT]
        if bad:
            raise ValueError(f"retry_on may only name transient categories {TRANSIENT}; got {bad}")
        return self


class Condition(Strict):
    left: Any
    op: Literal["eq", "ne", "gt", "ge", "lt", "le", "in", "exists", "truthy"]
    right: Any = None


class ApprovalSpec(Strict):
    action: str = Field(min_length=1, max_length=200)
    reason: str = Field(min_length=1, max_length=2000)
    risk: Literal["low", "medium", "high"] = "medium"
    expires_in_s: int = Field(default=86_400, ge=60, le=MAX_DELAY_S)


class StepDef(Strict):
    id: str = Field(pattern=_STEP_ID)
    type: Literal[
        "task", "condition", "parallel", "join", "delay", "approval", "emit_event", "workflow_call"
    ]
    description: str = Field(default="", max_length=500)
    depends_on: list[str] = Field(default_factory=list, max_length=50)
    # An optional step may fail without failing the workflow; dependents then
    # run with its output as null.
    optional: bool = False
    # task
    task: str | None = Field(default=None, max_length=80)
    inputs: dict[str, Any] = Field(default_factory=dict)
    retry: RetryPolicy | None = None
    timeout_s: float | None = Field(default=None, gt=0, le=86_400)
    requires_approval: bool = False
    approval: ApprovalSpec | None = None
    # condition
    condition: Condition | None = None
    if_true: list[str] = Field(default_factory=list)
    if_false: list[str] = Field(default_factory=list)
    # parallel
    branches: list[str] = Field(default_factory=list)
    max_concurrency: int = Field(default=2, ge=1, le=16)
    # join
    join_mode: Literal["all", "any"] = "all"
    # delay
    delay_s: float | None = Field(default=None, gt=0, le=MAX_DELAY_S)
    # emit_event
    event_type: str | None = Field(default=None, max_length=96)
    payload: dict[str, Any] = Field(default_factory=dict)
    # workflow_call
    workflow_id: str | None = Field(default=None, pattern=_WORKFLOW_ID)
    workflow_version: int | None = Field(default=None, ge=1)


class Limits(Strict):
    max_concurrent_steps: int = Field(default=4, ge=1, le=32)
    deadline_s: int | None = Field(default=None, ge=1, le=30 * 86_400)


class WorkflowSpec(Strict):
    """The versioned content of a workflow. Identity and enablement live on
    the workflow record; this is what a version hash covers."""

    id: str = Field(pattern=_WORKFLOW_ID)
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    input_schema: dict[str, FieldSpec] = Field(default_factory=dict, max_length=50)
    steps: list[StepDef] = Field(min_length=1, max_length=MAX_STEPS)
    outputs: dict[str, str] = Field(default_factory=dict, max_length=50)
    retry: RetryPolicy = Field(default_factory=RetryPolicy)
    timeout_s: float = Field(default=300.0, gt=0, le=86_400)
    limits: Limits = Field(default_factory=Limits)


def canonical(data: Any) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), default=str)


def content_hash(spec: WorkflowSpec) -> str:
    return hashlib.sha256(canonical(spec.model_dump(mode="json")).encode()).hexdigest()


_PY_TYPES: dict[str, tuple[type, ...]] = {
    "string": (str,),
    "integer": (int,),
    "number": (int, float),
    "boolean": (bool,),
    "object": (dict,),
    "array": (list,),
}


def check_fields(schema: dict[str, FieldSpec], data: dict[str, Any], what: str) -> dict[str, Any]:
    """Apply defaults and check types against a field schema. Unknown keys are refused."""
    if not isinstance(data, dict):
        raise ValueError(f"{what} must be an object")
    unknown = sorted(set(data) - set(schema))
    if unknown:
        raise ValueError(f"{what}: unknown field(s) {unknown}")
    out: dict[str, Any] = {}
    for name, spec in schema.items():
        if name not in data or data[name] is None:
            if spec.default is not None:
                out[name] = spec.default
            elif spec.required:
                raise ValueError(f"{what}: {name} is required")
            continue
        value = data[name]
        types = _PY_TYPES[spec.type]
        # bool is an int subclass; a flag is not a number.
        if isinstance(value, bool) and spec.type != "boolean" or not isinstance(value, types):
            raise ValueError(f"{what}: {name} must be {spec.type}")
        if spec.max_length is not None and isinstance(value, (str, list, dict)):
            if len(value) > spec.max_length:
                raise ValueError(f"{what}: {name} is longer than {spec.max_length}")
        if spec.enum is not None and value not in spec.enum:
            raise ValueError(f"{what}: {name} must be one of {spec.enum}")
        out[name] = value
    return out
