# Next actions

Phase 03 AI core is recorded. Do not start Phase 04 until the user sends the next prompt.

1. Confirm CI is green on this commit, including the new Android catalog types.
2. Do not merge Kotlin >= 2.1, AGP >= 8.11, Hilt >= 2.59, Navigation >= 2.10, serialization >= 1.8, coroutines >= 1.10, or KSP other than 2.0.21-*. AGP 8.10.1 passed CI on Gradle 8.11.1 and is the accepted bump. Red Dependabot PRs 16–19 stay closed.
3. A live xAI or OpenRouter call is still unverified. Set the env vars and record the result before saying a provider works.
4. Dukascopy history is on demand. Do not treat one successful day as an always-on feed. Do not add an MT5 order path.
5. Adaptive routing weights are intentionally absent.
