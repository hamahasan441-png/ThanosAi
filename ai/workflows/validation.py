"""Static validation of a workflow definition.

Checks run before a version is stored and again before it executes. A
definition that fails any of them cannot run.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from ai.workflows.context import PayloadError, check_payload, parse_ref, refs_in, sensitive_keys
from ai.workflows.contracts import MAX_STEPS, StepDef, WorkflowSpec, check_fields
from ai.workflows.registry import TaskRegistry

SIGNAL_EVENT = re.compile(r"^workflow\.signal\.[a-z0-9_]+(\.[a-z0-9_]+){0,3}$")
_DEFINITION_LIMIT = 256 * 1024
MAX_CALL_DEPTH = 3

# Fields that only make sense for one step type: set on another type they are
# a mistake, so they are refused instead of silently ignored.
_TYPE_FIELDS: dict[str, tuple[str, ...]] = {
    "task": ("task", "inputs", "retry", "timeout_s", "requires_approval"),
    "condition": ("condition", "if_true", "if_false"),
    "parallel": ("branches",),
    "delay": ("delay_s",),
    "emit_event": ("event_type", "payload"),
    "workflow_call": ("workflow_id", "workflow_version", "inputs", "timeout_s"),
    "approval": (),
    "join": (),
}
_DEFAULTS = StepDef(id="x", type="join")


@dataclass
class Issue:
    code: str
    message: str
    step: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "step": self.step}


@dataclass
class Report:
    errors: list[Issue] = field(default_factory=list)
    warnings: list[Issue] = field(default_factory=list)
    order: list[str] = field(default_factory=list)

    @property
    def valid(self) -> bool:
        return not self.errors

    def err(self, code: str, message: str, step: str | None = None) -> None:
        self.errors.append(Issue(code, message, step))

    def warn(self, code: str, message: str, step: str | None = None) -> None:
        self.warnings.append(Issue(code, message, step))

    def as_dict(self) -> dict[str, Any]:
        return {
            "valid": self.valid,
            "errors": [i.as_dict() for i in self.errors],
            "warnings": [i.as_dict() for i in self.warnings],
            "order": self.order,
        }


# Resolves a (workflow id, version or None) to a stored spec, for workflow_call.
Resolver = Callable[[str, int | None], WorkflowSpec | None]


def parse_spec(raw: Any) -> tuple[WorkflowSpec | None, Report]:
    report = Report()
    try:
        check_payload(raw, limit=_DEFINITION_LIMIT, what="definition")
    except PayloadError as exc:
        report.err("definition_too_large", str(exc))
        return None, report
    try:
        return WorkflowSpec.model_validate(raw), report
    except ValidationError as exc:
        for e in exc.errors()[:50]:
            loc = ".".join(str(p) for p in e["loc"])
            report.err("schema", f"{loc}: {e['msg']}")
        return None, report


def topo_order(steps: list[StepDef]) -> tuple[list[str], set[str]]:
    """Kahn order and the set of step ids left on a cycle."""
    ids = {s.id for s in steps}
    indeg = {s.id: 0 for s in steps}
    children: dict[str, list[str]] = {s.id: [] for s in steps}
    for s in steps:
        for d in s.depends_on:
            if d in ids:
                indeg[s.id] += 1
                children[d].append(s.id)
    queue = [s.id for s in steps if indeg[s.id] == 0]
    order: list[str] = []
    while queue:
        n = queue.pop(0)
        order.append(n)
        for c in children[n]:
            indeg[c] -= 1
            if indeg[c] == 0:
                queue.append(c)
    return order, ids - set(order)


def ancestors(steps: list[StepDef]) -> dict[str, set[str]]:
    by_id = {s.id: s for s in steps}
    memo: dict[str, set[str]] = {}

    def walk(sid: str, seen: frozenset[str]) -> set[str]:
        if sid in memo:
            return memo[sid]
        out: set[str] = set()
        for d in by_id[sid].depends_on:
            if d in by_id and d not in seen:
                out.add(d)
                out |= walk(d, seen | {d})
        memo[sid] = out
        return out

    return {s.id: walk(s.id, frozenset({s.id})) for s in steps}


def validate(
    raw: Any,
    registry: TaskRegistry,
    resolver: Resolver | None = None,
) -> tuple[WorkflowSpec | None, Report]:
    spec, report = parse_spec(raw)
    if spec is None:
        return None, report
    _check_spec(spec, registry, resolver, report)
    return (spec if report.valid else None), report


def _check_spec(
    spec: WorkflowSpec,
    registry: TaskRegistry,
    resolver: Resolver | None,
    report: Report,
) -> None:
    steps = spec.steps
    if len(steps) > MAX_STEPS:
        report.err("too_many_steps", f"at most {MAX_STEPS} steps")
    seen: set[str] = set()
    for s in steps:
        if s.id in seen:
            report.err("duplicate_step", f"step id {s.id} is used twice", s.id)
        seen.add(s.id)
    if report.errors:
        return
    by_id = {s.id: s for s in steps}

    for s in steps:
        if len(set(s.depends_on)) != len(s.depends_on):
            report.err("duplicate_dependency", "a dependency is listed twice", s.id)
        for d in s.depends_on:
            if d == s.id:
                report.err("self_dependency", "a step cannot depend on itself", s.id)
            elif d not in by_id:
                report.err("missing_dependency", f"depends on unknown step {d}", s.id)
        _check_type_fields(s, report)
    order, cyclic = topo_order(steps)
    if cyclic:
        report.err("cycle", f"dependency cycle through {sorted(cyclic)}")
        return
    report.order = order
    anc = ancestors(steps)

    groups: dict[str, str] = {}
    for s in steps:
        _check_step(s, spec, by_id, anc, registry, resolver, report)
        if s.type == "parallel":
            for b in s.branches:
                if b in groups:
                    report.err(
                        "branch_in_two_groups",
                        f"{b} belongs to parallel groups {groups[b]} and {s.id}",
                        s.id,
                    )
                groups[b] = s.id
    _check_reachability(spec, by_id, report)
    _check_refs(spec, anc, report)
    for key in sensitive_keys([s.inputs for s in steps] + [s.payload for s in steps]):
        report.err("secret_in_definition", f"credential-like key {key} in a definition")


def _check_type_fields(s: StepDef, report: Report) -> None:
    own = set(_TYPE_FIELDS[s.type])
    for name in {f for fields in _TYPE_FIELDS.values() for f in fields} - own:
        if getattr(s, name) != getattr(_DEFAULTS, name):
            report.err("field_not_allowed", f"{name} is not used by a {s.type} step", s.id)
    if s.type not in ("task", "approval") and s.approval is not None:
        report.err("field_not_allowed", f"approval is not used by a {s.type} step", s.id)


def _check_step(
    s: StepDef,
    spec: WorkflowSpec,
    by_id: dict[str, StepDef],
    anc: dict[str, set[str]],
    registry: TaskRegistry,
    resolver: Resolver | None,
    report: Report,
) -> None:
    if s.type == "task":
        if not s.task:
            report.err("task_required", "a task step must name a task", s.id)
            return
        task = registry.get(s.task)
        if task is None:
            report.err("unknown_task", f"task {s.task} is not registered", s.id)
            return
        unknown = sorted(set(s.inputs) - set(task.input_schema))
        if unknown:
            report.err("unknown_input", f"{s.task} has no input(s) {unknown}", s.id)
        for name, fs in task.input_schema.items():
            if fs.required and fs.default is None and name not in s.inputs:
                report.err("missing_input", f"{s.task} requires input {name}", s.id)
        for name, value in s.inputs.items():
            fs = task.input_schema.get(name)
            try:
                is_ref = parse_ref(value) is not None
            except PayloadError:
                continue  # reported by _check_refs
            if fs is None or is_ref:
                continue
            if isinstance(value, str) and value.startswith("$$"):
                value = value[1:]
            try:
                check_fields({name: fs}, {name: value}, s.task)
            except ValueError as exc:
                report.err("bad_input", str(exc), s.id)
        if not task.retryable and s.retry is not None and s.retry.max_attempts > 1:
            report.err("retry_not_allowed", f"{s.task} must not be retried", s.id)
        if (task.approval_required or s.requires_approval) and s.approval is None:
            report.warn(
                "default_approval",
                "approval text will be generated from the task description",
                s.id,
            )
        if not registry.configured(s.task):
            report.warn(
                "task_not_configured",
                f"{s.task} needs {task.capability}, which is not configured here",
                s.id,
            )
    elif s.type == "condition":
        if s.condition is None:
            report.err("condition_required", "a condition step needs a condition", s.id)
        if not s.if_true and not s.if_false:
            report.err("branch_required", "a condition needs if_true or if_false", s.id)
        both = set(s.if_true) & set(s.if_false)
        if both:
            report.err("branch_conflict", f"{sorted(both)} on both branches", s.id)
        _check_targets(s, s.if_true + s.if_false, by_id, report)
    elif s.type == "parallel":
        if len(s.branches) < 1:
            report.err("branch_required", "a parallel step needs branches", s.id)
        if len(set(s.branches)) != len(s.branches):
            report.err("duplicate_branch", "a branch is listed twice", s.id)
        _check_targets(s, s.branches, by_id, report)
        for b in s.branches:
            for other in s.branches:
                if other != b and other in anc.get(b, set()):
                    report.err("dependent_branches", f"branch {b} depends on {other}", s.id)
    elif s.type == "join":
        if len(s.depends_on) < 2:
            report.err("join_inputs", "a join needs at least two dependencies", s.id)
    elif s.type == "delay":
        if s.delay_s is None:
            report.err("delay_required", "a delay step needs delay_s", s.id)
    elif s.type == "approval":
        if s.approval is None:
            report.err("approval_required", "an approval step needs an approval spec", s.id)
    elif s.type == "emit_event":
        if not s.event_type or not SIGNAL_EVENT.match(s.event_type):
            report.err(
                "event_type",
                "a definition may only emit workflow.signal.<name> events",
                s.id,
            )
        try:
            check_payload(s.payload, limit=16 * 1024, what="event payload")
        except PayloadError as exc:
            report.err("event_payload", str(exc), s.id)
    elif s.type == "workflow_call":
        if not s.workflow_id:
            report.err("workflow_required", "a workflow_call needs workflow_id", s.id)
        elif s.workflow_id == spec.id:
            report.err("self_call", "a workflow cannot call itself", s.id)
        elif resolver is not None:
            child = resolver(s.workflow_id, s.workflow_version)
            if child is None:
                report.err("unknown_workflow", f"workflow {s.workflow_id} is not stored", s.id)
            else:
                _check_call_chain(spec.id, child, resolver, report, s.id, 1)


def _check_call_chain(
    root: str,
    spec: WorkflowSpec,
    resolver: Resolver,
    report: Report,
    step: str,
    depth: int,
) -> None:
    if depth >= MAX_CALL_DEPTH:
        report.err("call_depth", f"workflow_call nesting exceeds {MAX_CALL_DEPTH}", step)
        return
    for s in spec.steps:
        if s.type != "workflow_call" or not s.workflow_id:
            continue
        if s.workflow_id == root:
            report.err("call_cycle", f"{spec.id} calls back into {root}", step)
            return
        child = resolver(s.workflow_id, s.workflow_version)
        if child is not None:
            _check_call_chain(root, child, resolver, report, step, depth + 1)


def _check_targets(
    s: StepDef, targets: list[str], by_id: dict[str, StepDef], report: Report
) -> None:
    for t in targets:
        if t not in by_id:
            report.err("missing_branch", f"branch target {t} does not exist", s.id)
        elif s.id not in by_id[t].depends_on:
            report.err("branch_dependency", f"branch target {t} must depend on {s.id}", s.id)


def _check_reachability(spec: WorkflowSpec, by_id: dict[str, StepDef], report: Report) -> None:
    """A step that needs both outcomes of the same condition can never run."""
    order, _ = topo_order(spec.steps)
    needs: dict[str, set[tuple[str, bool]]] = {}
    branch_of: dict[str, set[tuple[str, bool]]] = {}
    for s in spec.steps:
        if s.type == "condition":
            for t in s.if_true:
                branch_of.setdefault(t, set()).add((s.id, True))
            for t in s.if_false:
                branch_of.setdefault(t, set()).add((s.id, False))
    for sid in order:
        s = by_id[sid]
        dep_needs = [needs.get(d, set()) for d in s.depends_on]
        if s.type == "join" and s.join_mode == "any":
            mine = set.intersection(*dep_needs) if dep_needs else set()
        else:
            mine = set().union(*dep_needs) if dep_needs else set()
        mine |= branch_of.get(sid, set())
        needs[sid] = mine
        conds = {c for c, _ in mine}
        for c in conds:
            if (c, True) in mine and (c, False) in mine:
                report.err(
                    "unreachable",
                    f"needs both outcomes of condition {c}; use a join with join_mode any",
                    sid,
                )
                break


def _check_refs(spec: WorkflowSpec, anc: dict[str, set[str]], report: Report) -> None:
    by_id = {s.id: s for s in spec.steps}

    def check(value: Any, sid: str | None, where: str) -> None:
        try:
            refs = refs_in(value)
        except PayloadError as exc:
            report.err("bad_reference", f"{where}: {exc}", sid)
            return
        for ref in refs:
            if ref.root == "input":
                if ref.name not in spec.input_schema:
                    report.err("unknown_input_ref", f"{where}: no workflow input {ref.name}", sid)
            elif ref.name not in by_id:
                report.err("unknown_step_ref", f"{where}: no step {ref.name}", sid)
            elif sid is not None and ref.name not in anc[sid]:
                report.err(
                    "ref_not_dependency",
                    f"{where}: {ref.name} is not an upstream dependency",
                    sid,
                )

    for s in spec.steps:
        check(s.inputs, s.id, "inputs")
        check(s.payload, s.id, "payload")
        if s.condition is not None:
            check([s.condition.left, s.condition.right], s.id, "condition")
    check(spec.outputs, None, "outputs")
