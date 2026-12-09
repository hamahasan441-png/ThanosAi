# Knowledge graph

Graphiti was `SELECTED_FOR_LATER_PHASE` and is not installed. A second database was not added.

Edges live in `memory_edges`. They are created only by `POST /api/v1/memory/edges`. There is no entity extractor. A cross-project edge is HTTP 403. `valid_to` stays empty until a later update. Temporal fields are stored; they are not inferred.

An edge is not evidence that a fact is validated.

The research knowledge graph of THANOS Infinity is a separate structure, built on the AMQI X knowledge store. It holds questions, hypotheses, equations, relations, replications and contradictions with epistemic statuses. See `docs/INFINITY_KNOWLEDGE_GRAPH.md`. The memory edges above are not part of it.
