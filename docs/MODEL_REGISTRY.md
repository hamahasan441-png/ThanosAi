# Model registry

`InMemoryModelRegistry` stores models for the process. It starts empty.

Registration happens in `build_runtime` from `THANOS_XAI_MODELS`, `THANOS_OPENROUTER_MODELS`, `THANOS_OPENAI_MODELS`, `THANOS_OLLAMA_MODELS`, and `THANOS_VLLM_MODELS`.

Each entry records `capability_source`:

- `unknown` — id was configured, flags are false, context and price are null.
- `declared` — the operator also listed the id in `THANOS_DECLARED_STREAMING_MODELS`.
- `verified` — not set by configuration. Tests may set it. No live discovery marks a model verified.

`GET /api/v1/ai/models` returns that registry. An empty list is the honest default.
