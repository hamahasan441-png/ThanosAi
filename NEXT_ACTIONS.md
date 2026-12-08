# Next actions

Phase 05 memory is recorded on this branch. Do not start Phase 06.

1. Confirm CI, including `test_phase05.py` and Android assemble. Gradle was not run here.
2. Do not install Qdrant, Graphiti, LangGraph, or any other Phase 03.5 candidate without a pin, a startup test, and a license NOTICE.
3. Do not treat `owner_id` as a user identity. Authentication is still absent.
4. Do not generate embeddings in the API until Phase 03 has a real embedding call. Do not mix model ids in one project.
5. Do not add an MT5 order path. Live trading stays hard-disabled.
6. A live chat provider is still unverified.
