# Next actions

Phase 03 AI core is recorded. Do not start Phase 04 until the user sends the next prompt.

1. Confirm CI is green on this commit, including the new Android catalog types.
2. Do not merge Dependabot PRs that fail CI. Kotlin 2.5 needs Gradle >= 8.14. AGP 9.5 needs Gradle >= 9.6. Those upgrades are not applied on main.
3. A live xAI or OpenRouter call is still unverified. Set the env vars and record the result before saying a provider works.
4. Dukascopy history is on demand. Do not treat one successful day as an always-on feed. Do not add an MT5 order path.
5. Adaptive routing weights are intentionally absent.
