# Memory provider integration

Chat generation, when requested, uses `complete_chat` from Phase 03. No new provider was added.

Embeddings are not generated. The Phase 03 gateway has completions, not an embedding method. Stored vectors are caller-supplied and labeled with a model id. Qdrant remains `SELECTED_FOR_LATER_PHASE` and `installed=false` in `ai/ecosystem/registry.py`.

LiteLLM was not installed. A future embedding adapter must refuse to write into a collection whose model id or dimension differs.
