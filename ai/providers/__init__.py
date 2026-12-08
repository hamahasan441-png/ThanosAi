"""Provider adapters are not implemented in Phase 01.

No network client, API key, or synthetic completion lives in this package.
OpenRouter, xAI, OpenAI-compatible endpoints, LiteLLM, Ollama, and vLLM are
architectural targets documented in ``docs/ARCHITECTURE_DECISIONS.md``.
"""

IMPLEMENTED_PROVIDERS: tuple[str, ...] = ()
