# Adaptive routing

Not implemented as a learning system.

The router can accept a latency map from the caller. Nothing in the API writes success rate, time to first token, or cost back into a score that changes the next decision.

That is intentional. A score that is not computed from stored outcomes would be a fabricated improvement. Phase 03 keeps the baseline strategy rules in `docs/MODEL_ROUTING.md`.
