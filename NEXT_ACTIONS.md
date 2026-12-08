# Next actions

Phase 04 control plane is on this branch. Do not start Phase 05 until the user sends the next prompt.

1. Confirm CI is green, including `test_phase04.py` and the Android assemble. The authoring environment did not run Gradle.
2. Do not pip-install LangGraph or any other Phase 03.5 candidate until a pin, a startup test, and a license NOTICE exist.
3. Do not add an MT5 order path. The prompt slot stays empty. Live trading stays hard-disabled.
4. A live xAI or OpenRouter call is still unverified. Do not mark a provider or an agent answer as verified without one.
5. Approvals are not authenticated. Do not treat `approver` as an identity.
6. Adaptive routing weights stay absent.
