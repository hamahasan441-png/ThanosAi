# Memory governance

Create does not accept `validated`. Promotion to `validated` needs evidence ids and criteria. Scientific rows are not treated as trusted retrieval until that promotion. Procedural drafts are excluded from `trusted_only` until `supported` or `validated`.

Contradiction: a second semantic row with the same `fact_key` and different text is stored as `conflict`. The older row is not overwritten and neither row becomes verified.

Sweep expires working memory only. It does not merge, summarize, or delete sources. Originals remain when chunks exist.

Coding rows carry `source_revision`. A read with a different `current_revision` sets `stale=true`. The summary is not treated as the source tree.

Cap: 200 rows per owner, HTTP 429 after that. Text cap: 8000 characters. List page size max 50.
