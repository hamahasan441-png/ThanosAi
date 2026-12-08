"""Deterministic planner. It does not call a model and does not invent evidence."""

from __future__ import annotations

from ai.agents.protocol import ProtocolError, Task

_ORDER_WORDS = ("buy", "sell", "order", "close position", "place trade")
_QUANT_WORDS = ("xauusd", "eurusd", "backtest", "liquidity", "amqi", "ohlc", "candle")
_SCIENCE_WORDS = ("hypothesis", "experiment")
_MULTI_WORDS = ("independent", "debate", "critique", "compare analyses")
_RESEARCH_WORDS = ("research", "cite", "sources")
_CODE_WORDS = ("implement", "refactor", "bug", "unit test", "patch")
_BROWSE_WORDS = ("browse", "open the page", "playwright")


def _task(
    task_id: str,
    agent_id: str,
    objective: str,
    description: str,
    *,
    kind: str,
    depends_on: tuple[str, ...] = (),
    risk: str = "low",
    approval_required: bool = False,
    status: str = "pending",
    blocked_reason: str | None = None,
    capabilities: tuple[str, ...] = (),
) -> Task:
    return Task(
        task_id=task_id,
        parent_task_id=None,
        objective=objective,
        description=description,
        agent_id=agent_id,
        capabilities=capabilities,
        depends_on=depends_on,
        priority=len(depends_on),
        timeout_seconds=60,
        output_format="text",
        verification="model output is untrusted until a later phase records evidence",
        risk=risk,
        approval_required=approval_required,
        kind=kind,
        status=status,
        blocked_reason=blocked_reason,
        error=blocked_reason,
    )


def build_plan(objective: str, *, max_tasks: int) -> tuple[str, str, list[Task]]:
    text = objective.strip()
    if not text:
        raise ProtocolError("empty_objective", "objective is required")
    if len(text) > 8000:
        raise ProtocolError("objective_too_long", "objective exceeds 8000 characters")
    lowered = text.lower()
    mode, reason, tasks = _choose(text, lowered)
    if len(tasks) > max_tasks:
        raise ProtocolError("task_limit", f"plan has {len(tasks)} tasks; limit is {max_tasks}")
    if len(tasks) > 12:
        raise ProtocolError("task_limit", "plan exceeded the hard task cap")
    return mode, reason, tasks


def _choose(text: str, lowered: str) -> tuple[str, str, list[Task]]:
    if "mt5" in lowered and any(word in lowered for word in _ORDER_WORDS):
        return (
            "mt5_refused",
            "MT5 order language was refused. The reserved tool stays denied. No order was sent.",
            [
                _task(
                    "t1",
                    "trading_risk",
                    text,
                    "Refuse the order. The MT5 slot is empty.",
                    kind="blocked",
                    status="blocked",
                    blocked_reason="mt5_orders_denied",
                    risk="high",
                    capabilities=("risk",),
                )
            ],
        )
    if any(word in lowered for word in _BROWSE_WORDS):
        return (
            "research",
            "Browser work was requested. Playwright is not installed, so the task is blocked.",
            [
                _task(
                    "t1",
                    "browser",
                    text,
                    "Browser tool is unavailable.",
                    kind="blocked",
                    status="blocked",
                    blocked_reason="playwright_not_installed",
                    capabilities=("browse",),
                )
            ],
        )
    if any(word in lowered for word in _QUANT_WORDS):
        return (
            "quant",
            "Quant language was detected. No dataset reference was accepted by this planner, "
            "and Dukascopy is not called from the orchestrator. No price is loaded.",
            [
                _task(
                    "t1",
                    "quant_research",
                    text,
                    "Blocked until a sourced dataset is supplied by a later phase.",
                    kind="blocked",
                    status="blocked",
                    blocked_reason="dataset_required",
                    capabilities=("quant",),
                ),
                _task(
                    "t2",
                    "trading_risk",
                    text,
                    "Risk numbers are not computed without a dataset.",
                    kind="blocked",
                    status="blocked",
                    blocked_reason="dataset_required",
                    depends_on=("t1",),
                    capabilities=("risk",),
                ),
            ],
        )
    if any(word in lowered for word in _SCIENCE_WORDS):
        return (
            "scientific",
            "A hypothesis can be drafted by the model. The experiment task is blocked. "
            "Optuna is not installed. Nothing is recorded as a discovery.",
            [
                _task(
                    "t1",
                    "hypothesis",
                    text,
                    "Draft an untested hypothesis.",
                    kind="model",
                    capabilities=("hypothesize",),
                ),
                _task(
                    "t2",
                    "experiment",
                    text,
                    "No experiment runner is installed.",
                    kind="blocked",
                    status="blocked",
                    blocked_reason="experiment_runner_not_installed",
                    depends_on=("t1",),
                    capabilities=("experiment",),
                ),
            ],
        )
    if "delete" in lowered and "file" in lowered:
        return (
            "approval",
            "File deletion is approval-gated and the tool is not implemented.",
            [
                _task(
                    "t1",
                    "security_analyst",
                    text,
                    "Request approval for a delete that this phase cannot perform.",
                    kind="approval",
                    risk="high",
                    approval_required=True,
                    capabilities=("security",),
                )
            ],
        )
    if any(word in lowered for word in _CODE_WORDS):
        return (
            "coding",
            "Coding proposal, then review. Tests are not executed because shell.exec is denied.",
            [
                _task(
                    "t1",
                    "coding",
                    text,
                    "Propose a change without applying it.",
                    kind="model",
                    capabilities=("code",),
                ),
                _task(
                    "t2",
                    "reviewer",
                    text,
                    "Review the proposal.",
                    kind="model",
                    depends_on=("t1",),
                    capabilities=("review",),
                ),
                _task(
                    "t3",
                    "testing",
                    text,
                    "Test execution is denied.",
                    kind="blocked",
                    status="blocked",
                    blocked_reason="shell_exec_denied",
                    depends_on=("t2",),
                    capabilities=("test",),
                ),
            ],
        )
    if any(word in lowered for word in _MULTI_WORDS) or len(text) > 240:
        return (
            "multi",
            "Two independent model calls, then verification. The planner is code, not a vote. "
            "Matching text is still not treated as consensus.",
            [
                _task(
                    "t1",
                    "analyst",
                    text,
                    "Independent analysis.",
                    kind="model",
                    capabilities=("analyze",),
                ),
                _task(
                    "t2",
                    "research",
                    text,
                    "Independent pass. No web fetch.",
                    kind="model",
                    capabilities=("research",),
                ),
                _task(
                    "t3",
                    "verification",
                    text,
                    "Check the two outputs. Do not declare agreement.",
                    kind="model",
                    depends_on=("t1", "t2"),
                    capabilities=("verify",),
                ),
            ],
        )
    if any(word in lowered for word in _RESEARCH_WORDS):
        return (
            "research",
            "Research then verification. No web provider is called.",
            [
                _task(
                    "t1",
                    "research",
                    text,
                    "Research from the objective only.",
                    kind="model",
                    capabilities=("research",),
                ),
                _task(
                    "t2",
                    "verification",
                    text,
                    "Check claims against the objective.",
                    kind="model",
                    depends_on=("t1",),
                    capabilities=("verify",),
                ),
            ],
        )
    return (
        "direct",
        "Short objective. One supervisor call. Extra agents are not started.",
        [
            _task(
                "t1",
                "supervisor",
                text,
                "Direct answer.",
                kind="model",
                capabilities=("coordinate",),
            )
        ],
    )
