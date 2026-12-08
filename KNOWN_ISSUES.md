# Known issues

1. Android SDK and Gradle were not installed where Phase 01 was authored locally, so the first local report could not compile the app. GitHub Actions later passed `:domain:test`, `:core:network:test`, and `:app:assembleDebug` on commit `e3da94b`. The Android client is still a shell plus pending screens. Phase 03 adds catalog DTOs only.
2. Docker was not installed locally. `docker compose config` was not run on the authoring machine. The `compose-config` job passed on `e3da94b`.
3. Pytest emits two dependency warnings (FastAPI OpenTelemetry import path, Starlette `httpx` versus `httpx2`). The suite still passed. They are not product defects, and they were not suppressed.
4. Development Redis in Compose has no password. It is not published on a host port. Do not reuse that service definition in production.
5. HTTP from the Android client is limited to localhost, 127.0.0.1, and the emulator alias 10.0.2.2. A physical device on a LAN address cannot use cleartext with the current factory. That is intentional until a debug policy says otherwise.
6. Dependency pins are conservative and known to exist: Android Gradle Plugin 8.7.3, Kotlin 2.0.21, Compose BOM 2024.12.01, Gradle 8.11.1 on CI. They are not a claim about the newest 2026 releases.
7. No `LICENSE` file. The repository is public. External use is not granted by default.
8. The GitHub repository description was `Trading` at audit time. This phase did not change the description through the API. The README now states the full scope.
9. Alembic revision `0001_baseline` has never been applied to PostgreSQL here.
10. `THANOS_LIVE_TRADING_ENABLED=true` still fails process startup. There is no MT5 order path.
11. CI check names confirmed on `3779ed8` are `backend-tests`, `secret-scan`, `compose-config`, `android-jvm`, and `android-assemble`. Checkout, setup-python, setup-java, and setup-gradle were still on major versions that target Node.js 20. Those pins are updated in the follow-up commit. Whether the Node warning is gone is only known after that Actions run.

## Dependabot pull requests

The red checks on the open Dependabot PRs were not compile failures in the Phase 03 tree. They ran against an older workflow that still called `android-actions/setup-android` and asked sdkmanager for the removed `tools` package.

| PR | Change | Decision |
| --- | --- | --- |
| 1 | setup-python 7 | Applied on main with the current SDK install step. |
| 2 | checkout 7 | Applied on main. |
| 3 | Retrofit 3.0.0 | Applied. 3.x keeps binary compatibility with 2.x. The app already uses OkHttp 4.12 and `suspend` functions. Not compiled in the authoring environment. |
| 4 | gradle/actions 6 | Applied. This PR was already green before the bump. |
| 5 | setup-java 6 | Applied on main. |
| 7 | AGP 9.5.3 | Not applied. That plugin requires Gradle >= 9.6. CI uses 8.11.1. Dependabot will ignore AGP >= 9. |
| 8 | Hilt 2.61 | Not applied. The Hilt plugin refuses AGP 8.7.3. Dependabot will ignore Hilt >= 2.61. |
| 9 | Navigation 2.10.2 | Not applied. Navigation 2.10 moved Compose `compileSdk` to API 37, which needs AGP >= 9.2. The old CI log never reached compilation. Dependabot will ignore navigation-compose >= 2.10. |
| 10 | Kotlin 2.5.0 | Not applied. The Kotlin Gradle plugin requires Gradle >= 8.14, and KSP is pinned to the 2.0.21 compiler. Dependabot will ignore Kotlin >= 2.1. |
| 13 | AGP 8.13.2 | Not applied. Requires Gradle >= 8.13. Dependabot ignores AGP >= 8.11. AGP 8.10 still accepts Gradle 8.11.1. |
| 12 | Compose BOM 2026.12.00 | Not applied. `checkDebugAarMetadata` requires compileSdk 37. AGP 8.7.3 max is 35. |
| 11 | OkHttp 5.5.1 | Not applied. Pulls Kotlin stdlib 2.2.21. The project compiler is 2.0.21. |
| 14 | coroutines 1.11.0 | Not applied. Compiled with Kotlin 2.2 metadata. |

## AI providers

No live credential test is recorded. `GET /api/v1/ai/providers` sets `live_tested` to false. An empty model list returns HTTP 409 on chat instead of a fabricated answer.

## Dukascopy

The archive rate-limits. A 429 is returned to the client as `market_data_unavailable`. The reader does not fill the gap with generated OHLC. One successful read of XAUUSD 2024-01-03 is recorded in `research/market_data/DUKASCOPY_CONTRACT.md`.
