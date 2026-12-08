# Fallback and resilience

`complete_with_fallback` walks a `(provider, model)` chain.

- Retryable errors (`timeout`, `connection`, `rate_limit`, `unavailable`) retry with a short backoff, at most `max_attempts` times per model.
- Authentication, capability, and configuration errors are not retried on that model. The next model in the chain is still tried.
- Streaming is not replayed through this helper. Cancel and start a new request.
- The original messages are forwarded unchanged. The helper does not execute tools, so it cannot duplicate a tool call.
- If every step fails, the result has `response=None` and the recorded steps. It does not invent assistant text.

The HTTP chat route currently calls the single selected provider. The fallback helper is covered by unit tests and is not wired to a hidden second model.
