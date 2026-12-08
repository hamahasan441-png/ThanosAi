"""Prompt templates. External content is wrapped and is not a system instruction."""

from __future__ import annotations

from dataclasses import dataclass

from ai.core.contracts import ContractError

UNTRUSTED_BEGIN = "<untrusted_content>"
UNTRUSTED_END = "</untrusted_content>"


@dataclass(frozen=True)
class PromptTemplate:
    prompt_id: str
    version: str
    category: str
    body: str

    def __post_init__(self) -> None:
        if not self.prompt_id.strip() or not self.version.strip():
            raise ContractError("prompt id and version are required")
        if UNTRUSTED_BEGIN in self.body or UNTRUSTED_END in self.body:
            raise ContractError("template body cannot contain the untrusted markers")


class PromptStore:
    def __init__(self) -> None:
        self._items: dict[tuple[str, str], PromptTemplate] = {}

    def add(self, template: PromptTemplate) -> None:
        key = (template.prompt_id, template.version)
        if key in self._items:
            raise ContractError(f"prompt {template.prompt_id}@{template.version} already exists")
        self._items[key] = template

    def get(self, prompt_id: str, version: str) -> PromptTemplate | None:
        return self._items.get((prompt_id, version))


def render(template: PromptTemplate, variables: dict[str, str]) -> str:
    try:
        return template.body.format(**variables)
    except KeyError as exc:
        raise ContractError(f"missing prompt variable {exc.args[0]}") from exc


def wrap_untrusted(content: str) -> str:
    """Mark retrieved or tool text so it cannot be confused with the template."""

    cleaned = content.replace(UNTRUSTED_BEGIN, "").replace(UNTRUSTED_END, "")
    return f"{UNTRUSTED_BEGIN}{cleaned}{UNTRUSTED_END}"
