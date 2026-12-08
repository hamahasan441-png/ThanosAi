"""Tool gateway. Agents do not receive a shell, network, or order API."""

from __future__ import annotations

from dataclasses import dataclass


class ToolError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class ToolSpec:
    tool_id: str
    description: str
    permission: str
    risk: str
    implemented: bool


TOOLS: dict[str, ToolSpec] = {
    "workspace.read": ToolSpec(
        "workspace.read",
        "Read items already stored on this run.",
        "READ_ONLY",
        "low",
        True,
    ),
    "workspace.write": ToolSpec(
        "workspace.write",
        "Append an agent note to this run. Cannot change trust to system or verified.",
        "LIMITED_WRITE",
        "low",
        True,
    ),
    "files.delete": ToolSpec(
        "files.delete",
        "Reserved delete. Not implemented. Approval does not delete a file.",
        "APPROVAL_REQUIRED",
        "high",
        False,
    ),
    "shell.exec": ToolSpec(
        "shell.exec",
        "Process execution. Denied.",
        "DENIED",
        "high",
        False,
    ),
    "browser.navigate": ToolSpec(
        "browser.navigate",
        "Playwright is not installed.",
        "DENIED",
        "high",
        False,
    ),
    "trading.live": ToolSpec(
        "trading.live",
        "Live trading is hard-disabled.",
        "DENIED",
        "high",
        False,
    ),
    "mt5.orders": ToolSpec(
        "mt5.orders",
        "Reserved MT5 order slot. Not connected. No endpoint is configured.",
        "DENIED",
        "high",
        False,
    ),
}


def invoke(tool_id: str, *, approved: bool) -> dict[str, object]:
    spec = TOOLS.get(tool_id)
    if spec is None:
        raise ToolError("unknown_tool", "tool is not registered")
    if spec.permission == "DENIED":
        raise ToolError("tool_denied", f"{tool_id} is denied")
    if spec.permission == "APPROVAL_REQUIRED" and not approved:
        raise ToolError("approval_required", f"{tool_id} requires approval")
    if not spec.implemented:
        return {
            "tool_id": tool_id,
            "ok": False,
            "error": "tool_not_implemented",
            "permission": spec.permission,
        }
    if tool_id == "workspace.read":
        return {"tool_id": tool_id, "ok": True, "error": None}
    if tool_id == "workspace.write":
        return {"tool_id": tool_id, "ok": True, "error": None}
    raise ToolError("tool_not_implemented", f"{tool_id} has no handler")
