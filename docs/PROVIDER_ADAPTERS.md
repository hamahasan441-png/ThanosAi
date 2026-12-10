# Provider adapters

Infinity M12 adds native adapters for Anthropic (`ai/providers/anthropic.py`) and Gemini (`ai/providers/gemini.py`), plus Retry-After, billing mapping and model listing for the OpenAI-compatible adapter. Configuration, live-test status (none live-tested) and routing are described in `INFINITY_PROVIDER_INTELLIGENCE.md`.

One adapter, `OpenAICompatibleProvider`, speaks `/chat/completions` for:

| Provider | Base URL setting | Credential |
| --- | --- | --- |
| xAI | `THANOS_XAI_BASE_URL` (default `https://api.x.ai/v1`) | `THANOS_XAI_API_KEY` |
| OpenRouter | `THANOS_OPENROUTER_BASE_URL` | `THANOS_OPENROUTER_API_KEY` |
| OpenAI-compatible | `THANOS_OPENAI_BASE_URL` | `THANOS_OPENAI_API_KEY` |
| Ollama | `THANOS_OLLAMA_BASE_URL` (`http` only for localhost) | none |
| vLLM | `THANOS_VLLM_BASE_URL` | `THANOS_VLLM_API_KEY` optional |

A provider is configured only when its model list (`THANOS_*_MODELS`, comma-separated) is non-empty and any required key is set. Capabilities of those models are `unknown` unless the id is also listed in `THANOS_DECLARED_STREAMING_MODELS`. Unknown capabilities are not advertised as supported.

LiteLLM is not a second stack. Point `THANOS_OPENAI_BASE_URL` at a LiteLLM proxy if you run one. This repository does not vendor LiteLLM.

Non-local `http` URLs and the cloud metadata host are rejected.
