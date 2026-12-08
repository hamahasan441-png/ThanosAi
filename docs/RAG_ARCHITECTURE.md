# RAG

`prepare_rag` searches one owner, keeps hits inside a character budget, and wraps each hit in `<untrusted_content>`. The system message tells the model that those blocks are data. If nothing matches, `gap` is `no_matching_memory` and no model is called.

`POST /api/v1/memory/rag` with `generate=true` calls the Phase 03 gateway. With no provider, `answer` is null and `generation` is `provider_not_configured`. Sources are still returned. The route does not fill in an answer.

Query rewriting, a learned reranker, and a web corpus are not implemented.
