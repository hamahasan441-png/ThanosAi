# THANOS Infinity: provider intelligence and multi-provider orchestration (M12)

M12 extends the existing provider layer: `ai/providers`, `ai/routing` and `backend/app/services/ai_gateway.py`. It does not add a second one. No provider SDK is a dependency; every adapter speaks HTTP through `httpx`.

## Live-test status (2026-12-10)

| Provider | Adapter | Configured here | Called for real | Status |
| --- | --- | --- | --- | --- |
| anthropic | `anthropic_native` (`ai/providers/anthropic.py`) | no key in this environment | no | `not_configured`; every test uses an httpx MockTransport |
| gemini | `gemini_native` (`ai/providers/gemini.py`) | no key | no | `not_configured`; mocked tests only |
| openai, xai, openrouter, ollama, vllm | `openai_compatible` | no key or base URL | no | `not_configured`; mocked tests only |

**Blocker:** no provider credential exists in the build environment. No live test was run, and none is claimed. CI needs no paid credential.

Once an operator sets a key and a model list, the status becomes `configured_not_live_tested`. It changes to `live_test_passed` or `live_test_failed` only after `POST /api/v1/ai/intelligence/probes` sends a real request. A probe made through a test double is recorded with `mocked: true` and shown as MOCKED in the app.

## Configuration (environment only; never in source, logs or responses)

| Variable | Meaning |
| --- | --- |
| `THANOS_ANTHROPIC_API_KEY`, `THANOS_ANTHROPIC_MODELS`, `THANOS_ANTHROPIC_BASE_URL` | the native Anthropic adapter; no model is assumed |
| `THANOS_GEMINI_API_KEY`, `THANOS_GEMINI_MODELS`, `THANOS_GEMINI_BASE_URL` | the native Gemini adapter; the key is sent in a header, never in the URL |
| `THANOS_DECLARED_MODEL_PRICES` | `model=in|out|source|YYYY-MM-DD;…`; a price without a source and a retrieval date is refused and listed under `declaration_errors` |
| `THANOS_DECLARED_MODEL_LIMITS` | `model=context|max_output;…` |
| `THANOS_DECLARED_MODEL_PRIORITIES` | `model=int;…`, used only by `best_quality` |
| `THANOS_IDEA_REVIEW_MAX_PROVIDER_CALLS`, `THANOS_IDEA_REVIEW_MAX_COST_USD` | council budget |

Keys are `SecretStr`. Responses expose `masked_credentials` at most. Tests assert that the key never appears in an API response, an error message or a request body sent to a provider.

## Adapters

- **Anthropic.**
  - Messages API: `x-api-key` and `anthropic-version` headers, `system` split from messages, SSE streaming and model listing.
  - Status mapping: 429 → `rate_limit` (with Retry-After), 529 → `overloaded`, 401 → `authentication`, 402 → `billing`.
  - A refusal stop reason → `refusal`. A malformed body → `invalid_response`.
- **Gemini.** `generateContent` and streaming, with the key in `x-goog-api-key`. A safety block → `refusal`. An invalid model id is refused before any call.
- **OpenAI-compatible.** It now reads `Retry-After`, maps 402/insufficient-quota to `billing`, and can list models.

## Registry metadata

Every capability is `verified`, `declared` (by the operator) or `unknown`. Nothing is assumed from a model's name. A price is shown only with its source and retrieval date; otherwise the cost is `unknown`, never zero. Health is observed in this API process since it started (`ai/routing/telemetry.py`): latency, failures, cooldown and circuit state.

## Discovery

`POST /ai/intelligence/discovery` lists the models a provider reports.
- A discovered model is marked `registered: false` until the operator lists it.
- Discovery never adds a model to routing.
- `not_listed_but_registered` names configured models the provider did not return.

## Routing (`ai/routing/explain.py`)

- **Strategies.** `best_quality`, `lowest_cost`, `lowest_latency`, `balanced`, `reasoning`, `research`, `coding`, `multimodal`, `user_selected` and `automatic`, with their short aliases.
- **Explanation.** `POST /ai/intelligence/route` explains a route without calling anything:
  - every candidate, eligible or not, with its reasons (unconfigured, missing capability, circuit open, cooldown, over budget);
  - the estimated cost (or `unknown`) and the fallback order.
- **Pinned models.** A pinned model is never replaced silently: if it cannot run, the route says so.

## Execution (`ai/routing/executor.py`)

- **Retries.** Bounded retries (1–6, default 3) with exponential backoff and full jitter, capped at 8 s.
- **Time limits.** A per-call timeout (default 60 s, at most 600 s) and cooperative cancellation.
- **Rate limits.** A rate limit starts a cooldown from Retry-After. A routed request moves to the next model; a pinned one waits (bounded) or fails.
- **Circuit breaker.** The circuit breaker is the Phase 14 `provider_guard`.
- **Budget.** A per-request budget skips a model whose *known* estimate exceeds it.
- **Fatal kinds.** `authentication`, `capability`, `configuration`, `billing` and `refusal` are never retried on the same model.
- **Idempotency.** A repeated key returns the first successful result.
- **Attempt record.** Every attempt is recorded, including skipped ones, so a provider that did not run is never reported as consulted.

## Multi-provider modes (`ai/routing/multi.py`)

There are six modes: `single`, `independent`, `adversarial_debate`, `blind_comparison`, `consensus_synthesis` and `user_controlled`. The record of a run includes:
- `consulted`: label, provider and model;
- `not_consulted`: with status and reason, for example `not_executed` for an unconfigured provider;
- the prompt hash, usage and parsed positions;
- an agreement summary that never treats a majority as proof.

`POST /ai/intelligence/compare` exposes the modes.

## Benchmark (`ai/benchmarks/`)

- **Dataset.** `research_v1.json` holds 17 versioned items with deterministic scorers (numeric tolerance, JSON fields, first word).
- **Runs.** `POST /ai/intelligence/benchmarks` runs it as workflow `infinity.provider_benchmark`, records each answer as `provider_evaluation`, and reports per-item results.
- **Ranking.** None is produced under three runs per model (`min_runs_for_ranking: 3`). One run is never a ranking. No benchmark score exists in this repository for a real model.

## Tests

`backend/tests/test_infinity_m12_providers.py` (adapters, prices, routes, executor, modes, scoring) and `test_infinity_m12_api.py` (the HTTP surface with a mocked Anthropic endpoint). All provider traffic in tests is mocked.
