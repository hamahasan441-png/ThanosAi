Phase 09 adds chart intelligence and market learning. Local pytest: 231 passed. Local Gradle JVM tests and `:app:assembleDebug` passed with Market Intelligence. One real-data run: BTCUSDT/ETHUSDT H1 from Binance's public archive; XAUUSD/FX NOT RUN (Dukascopy HTTP 429). Postgres not contacted. Phase 10 was not started.
Phase 08 adds the offline discovery and intelligence engine. Local pytest: 197 passed. Local Gradle JVM tests and `:app:assembleDebug` passed with Quant Lab. Real-market data NOT RUN (Dukascopy HTTP 429). Postgres not contacted. Phase 09 was not started.
Phase 07 adds the software engineering engine. Code runs only in Docker with no network. Local pytest: 156 passed, including a real Docker isolation test. Local Gradle: JVM tests and `:app:assembleDebug` passed. No live model call. Phase 08 was not started.
Review after Phase 06 fixed the defects listed in CHANGELOG 0.6.1. Local pytest: 113 passed. Docker and Gradle were not run locally. Phase 07 was not started.
Phase 06 reads public pages and refuses unconfigured search. Playwright is not installed. Local pytest: 89 passed. Gradle was not run for this phase. Phase 07 was not started.
Phase 05 adds a SQL memory store, keyword retrieval, and caller-supplied vectors. Qdrant is not installed. Local pytest: 78 passed. Postgres upgrade and Gradle were not run. Phase 06 was not started.
Phase 04 adds the in-process agent control plane. LangGraph is not installed. Model steps fail closed without a provider. Local backend pytest: 64 passed. Gradle was not run. Phase 05 was not started.
Phase 03.5 records open-source decisions only. No candidate was installed. No module is VERIFIED.
Dependabot: AGP 8.10.1 CI is green. Hilt 2.60.1, hilt-navigation-compose 1.4.0, and serialization 1.13.0 failed compile and stay off main. Phase 04 was not started.
Follow-up after Phase 03: GitHub Action majors and Retrofit 3.0.0 are pinned. Kotlin 2.5, AGP 9.5, Hilt 2.61, and Navigation 2.10 are not. Gradle was not run for this follow-up.
Phase 03 adds the AI gateway and a historical Dukascopy reader. Live provider calls are not verified. Gradle was not run in the authoring environment for this commit.
Phase 02 Android foundation added. Gradle was not run in the authoring environment. CI on the previous commit remains the last green assemble.

# Development status

Current line: Phase 09 chart intelligence and market learning (0.9.0). One real-data run (crypto, one public source); no FX or XAUUSD run. No module is VERIFIED.

| Area | Status | Evidence |
| --- | --- | --- |
| Backend tests | 231 passed, 1 skipped on Python 3.13.18 after Phase 09 | `cd backend && pytest -q` |
| AI gateway | Implemented, not live-tested | `POST /api/v1/ai/chat` returns 409 without a provider |
| Agents | Control plane tested. LangGraph is not installed | `backend/tests/test_phase04.py` |
| Memory | SQL store tested. Qdrant is not installed | `backend/tests/test_phase05.py` |
| Web research | HTTP read and blocked search tested. No live provider call | `backend/tests/test_phase06.py` |
| Engineering | Engine, API, and Docker sandbox tested. Model steps scripted; no live provider | `backend/tests/test_phase07.py` |
| Discovery | Engine, loop, store and API tested on planted and random-walk synthetic data. Real-market run NOT RUN (HTTP 429) | `backend/tests/test_phase08.py` |
| Chart intelligence | Detectors, ladder, hypotheses, orchestrator, API tested on synthetic data; one real run on BTCUSDT/ETHUSDT H1 (Binance public klines). XAUUSD/FX NOT RUN | `backend/tests/test_phase09.py`, `docs/CHART_INTELLIGENCE.md` |
| Sandbox | Real Docker run: uid 65534, no network, read-only root | `test_docker_sandbox_isolation_for_real` (skips without Docker) |
| Android | Local `:app:assembleDebug` and JVM tests (`:domain`, `:data`, `:core:network`) passed with Quant Lab and Market Intelligence (Gradle 8.14.3, JDK 17). CI on the Phase 08 commit passed; Phase 09 CI not yet run | Not a device test. |
| Migrations | Head is `0004_intelligence`. Upgrade and downgrade run on SQLite only; not applied to Postgres | `backend/tests/test_migrations.py` |
| Auth | Absent | `owner_id` is only a partition |
| MT5 | Denied | `mt5.orders` |

Phase 01 local result, kept as history: `29 passed, 2 warnings in 0.72s` on Python 3.10.22. Do not quote that count as the current suite.

Do not copy `SCAFFOLDED` or `DESIGNED` into a release note as a shipped feature.
