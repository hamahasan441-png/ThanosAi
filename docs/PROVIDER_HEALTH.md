# Provider health

`GET /api/v1/ai/providers` reports whether a model list and credential are configured. `live_tested` is always false in this build.

There is no circuit breaker and no background probe. A failed chat returns the normalized provider error (`authentication`, `rate_limit`, `timeout`, `unavailable`, `invalid_response`) with HTTP 502. The response body does not include the API key.
