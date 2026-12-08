# Model routing

`StrategyRouter` chooses only registered models.

Strategies: `quality`, `cost`, `speed`, `balanced`, `reasoning`, `coding`, `research`, `multimodal`, `user`, `automatic`.

Rules that keep the router honest:

- Cost prefers a model only when `price_per_million_output_usd` and `price_source` are set. Otherwise it falls back to a stable id and says the price was unknown.
- Quality uses `priority` only when the operator set it. It does not rank models by name recognition.
- Speed uses observed latency only when the caller passes measurements. None are stored yet.
- Reasoning and coding require the matching tag. Research requires that tag or a known context window of at least 32000.
- Streaming and vision requests reject models whose flags are false.

`automatic` maps vision requests to `multimodal`, tasks `reasoning` / `coding` / `research` to those strategies, and everything else to `balanced`.

There is no learned weight update in this phase. Operational history is not yet persisted, so adaptive scoring is documented as not implemented rather than simulated.
