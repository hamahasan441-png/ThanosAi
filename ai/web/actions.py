"""Browser action classes. Approval does not start Playwright."""

from __future__ import annotations

from ai.web.errors import WebError

DENIED = frozenset(
    {
        "captcha.bypass",
        "paywall.bypass",
        "auth.bypass",
        "credential.read",
        "browser.navigate",
    }
)
APPROVAL = frozenset(
    {
        "form.submit",
        "message.send",
        "content.publish",
        "file.upload",
        "order.place",
        "account.update",
    }
)
READ = frozenset({"page.fetch", "page.extract", "page.screenshot"})


def classify(action: str) -> str:
    if action in DENIED or action.startswith("captcha."):
        return "DENIED"
    if action in APPROVAL:
        return "APPROVAL_REQUIRED"
    if action in READ or action == "page.click" or action == "page.type":
        return "READ_ONLY" if action in READ else "LIMITED_WRITE"
    raise WebError("unknown_action", "browser action is not registered", 400)


def gate(action: str, *, approved: bool) -> str:
    level = classify(action)
    if level == "DENIED":
        raise WebError("action_denied", f"{action} is denied", 403)
    if level == "APPROVAL_REQUIRED" and not approved:
        raise WebError("approval_required", f"{action} requires approval", 403)
    if action in {"page.click", "page.type", "page.screenshot"} or level == "APPROVAL_REQUIRED":
        raise WebError(
            "playwright_not_installed",
            "Playwright is not installed. The action was not executed.",
        )
    return level
