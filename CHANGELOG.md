# Changelog

## 0.6.0 — 2026-12-08

Phase 06 web read path. Playwright is not installed. Search without a provider returns no hits.

## 0.5.1 — 2026-12-08

Android compile fix. No Phase 06 browser. No new dependency.

- `RetrofitHealthApiFactory`, `RetrofitAgentsApiFactory`, and `RetrofitMemoryApiFactory` build `OkHttpClient` inside `create()`. The app module does not depend on OkHttp.
- Actions run 48116350607 on `5bf797c` failed `:app:compileDebugKotlin` for that visibility gap. This note does not claim the follow-up assemble.

## 0.5.0 — 2026-12-08

Phase 05 memory. No Qdrant. No generated embeddings. No Phase 06 browser.

- SQL store behind `THANOS_MEMORY_URL`. Unset means not configured.
- Keyword search, evidence-gated validation, and untrusted RAG context.
- Alembic `0002_memory` authored and not applied here.
- Android Memory Center calls the health and list routes. Gradle was not run.

## 0.4.0 — 2026-12-08

Phase 04 agent control plane. No LangGraph install. No MT5 orders. No live provider call.

- Deterministic planner, tool gateway, approvals, and run store.
- `POST /api/v1/agents/runs` fails closed when no model is configured.
- Android Agent Center calls the agent API. Gradle was not run for this commit.

## 0.3.2 — 2026-12-08

Dependabot ignores now match the failures that actually compiled, or failed to.

- Hilt ignores start at 2.59, the release that requires AGP 9. 2.60.1 was not merged.
- KSP ignores start at 2.0.22 so only the 2.0.21 line that matches the Kotlin pin can update.
- Serialization ignores start at 1.8.0. Coroutines ignores start at 1.10.0. Both lines moved to Kotlin 2.1.
- hilt-navigation-compose 1.3.0 and newer stay ignored. The app still calls the 1.2.0 `hiltViewModel()` import, and 1.4.0 requires AGP 9.1.
- Retrofit 3.x patches are allowed again. The pin is already 3.0.0.
- AGP 8.10.1 passed CI and is the only Dependabot Android bump merged in this pass.

## 0.3.1 — 2026-12-08

CI pins and one library bump. No app-version change. Phase 04 was not started.

- GitHub Actions: checkout v7, setup-python v7, setup-java v6, gradle/actions v6.
- Retrofit 3.0.0. Gradle was not run where this was written.
- Kotlin 2.5, AGP 9.5, Hilt 2.61, and Navigation 2.10 stay off main. They need a newer Gradle or AGP than the pins that already assemble.

## 0.3.0 — 2026-12-08

Phase 03 AI core and Dukascopy history.

- OpenAI-compatible adapter, strategy router, fallback helper, chat and stream routes.
- Models stay empty until configured. Costs stay unknown without a price source.
- Historical Dukascopy `.bi5` reader. No MT5 orders.
- Dependabot upgrade PRs that fail CI are documented and not merged.
## 0.1.0 — 2026-12-08

Phase 01 foundation.

- Replaced the 19-byte stub README with an accurate overview. The stub remains in git history.
- Added the FastAPI application, settings validation, JSON logs, health and readiness routes, Alembic baseline, and pytest suite.
- Added provider-independent AI contracts, an in-memory registry, and a non-network router.
- Added the Android Gradle project skeleton. It was not compiled in this phase.
- CI on `e3da94b` passed backend tests, secret scan, Compose config, Android JVM tests, and debug assemble. `main` requires those checks.
- Live trading cannot be enabled. No provider, agent, or broker integration was added.

## 0.2.0 — 2026-12-08

Phase 02 Android foundation.

- Command screens for chat, agents, research, quant, and secondary destinations.
- Bottom navigation. Pending states only.
- Dukascopy/MT5 data contract with no loaded series.
- Android docs under `docs/android/`.
