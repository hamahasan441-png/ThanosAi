"""Provider adapters.

``openai_compatible`` is a real HTTP client for OpenAI-style chat completions.
It is not a live integration until an operator configures a base URL and a
test against that endpoint is recorded. No adapter returns a synthetic answer.
"""

IMPLEMENTED_PROVIDERS: tuple[str, ...] = ("openai_compatible",)
