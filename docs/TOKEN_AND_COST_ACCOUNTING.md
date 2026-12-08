# Token and cost accounting

Provider-reported token counts are copied from the `usage` object when they are non-negative integers. Missing fields stay null.

`estimated_cost_usd` is set only when a registered model has a `price_source` and a per-million price, and a token count exists. Otherwise `cost_known` is false. A missing price is not treated as zero.

`THANOS_MAX_REQUEST_COST_USD` blocks a request before it is sent only when that estimate is above the limit. An unknown price does not trip the budget, and the response says the cost is unknown.

No daily or monthly ledger is stored yet.
