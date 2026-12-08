# Changelog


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
