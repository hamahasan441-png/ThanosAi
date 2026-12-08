# Known issues

1. Android SDK and Gradle were not installed where Phase 01 was built. `:domain:test`, `:core:network:test`, and `:app:assembleDebug` were not run. CI is expected to run them. Until that run is green, Module 01 stays `SCAFFOLDED`, not `TESTED`.
2. Docker was not installed locally. `docker compose config` was not run. The `compose-config` workflow is the first render.
3. Pytest emits two dependency warnings (FastAPI OpenTelemetry import path, Starlette `httpx` versus `httpx2`). The suite still passed. They are not product defects, and they were not suppressed.
4. Development Redis in Compose has no password. It is not published on a host port. Do not reuse that service definition in production.
5. HTTP from the Android client is limited to localhost, 127.0.0.1, and the emulator alias 10.0.2.2. A physical device on a LAN address cannot use cleartext with the current factory. That is intentional until a debug policy says otherwise.
6. Dependency pins are conservative and known to exist: Android Gradle Plugin 8.7.3, Kotlin 2.0.21, Compose BOM 2024.12.01, Gradle 8.11.1 on CI. They are not a claim about the newest 2026 releases.
7. No `LICENSE` file. The repository is public. External use is not granted by default.
8. The GitHub repository description was `Trading` at audit time. This phase did not change the description through the API. The README now states the full scope.
9. Alembic revision `0001_baseline` has never been applied to PostgreSQL here.
10. Provider adapters, agents, memory, market data, and live trading are absent on purpose. `THANOS_LIVE_TRADING_ENABLED=true` fails process startup.
11. CI check names are configured as `backend-tests`, `secret-scan`, `compose-config`, `android-jvm`, and `android-assemble`. Branch rules that require them should be confirmed against the names GitHub actually reports after the first run.
