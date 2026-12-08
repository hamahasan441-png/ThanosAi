# Memory retrieval

Profiles set a result cap: fast_chat 3, deep_research 8, coding 8, agent 5, scientific 8, quant 5, preference 5. The caller can pass a lower limit. The cap never exceeds 20.

A hit is explained with the overlapping tokens. Tokens shorter than 3 characters are ignored. Expired, deleted, archived, and superseded rows are skipped. `conflict` rows remain visible.

Vector fusion adds the cosine to the keyword score when stored vectors exist. It does not call an embedding provider. A query vector from another model or dimension is HTTP 409 `incompatible_embedding`.

Trusted retrieval skips procedural drafts and scientific rows that are not `validated`.
