# Next actions

Phase 03.5 recorded ecosystem decisions on `phase-03.5-ecosystem`. Do not start Phase 04 until that branch is merged and the user sends the next prompt.

1. Merge the audit only after CI is green, including `test_ecosystem_phase035.py`.
2. Do not pip-install LangGraph, LiteLLM, Qdrant, Playwright, Langfuse, Docling, or Optuna until a pin, a startup test, and a license NOTICE check exist.
3. Do not import VectorBT, NautilusTrader, or Phoenix. Their licenses block a normal product embed.
4. A live xAI or OpenRouter call is still unverified.
5. Do not add an MT5 order path. Live trading stays hard-disabled.
6. Adaptive routing weights stay absent. Semantic Router was rejected as a second router.
