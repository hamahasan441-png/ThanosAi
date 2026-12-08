# Known issues

1. Android SDK and Gradle were not installed where Phase 01 was authored locally, so the first local report could not compile the app. GitHub Actions later passed `:domain:test`, `:core:network:test`, and `:app:assembleDebug` on commit `e3da94b`. Module 01 stays `SCAFFOLDED` because the client is still a dashboard shell.
2. Docker was not installed locally. `docker compose config` was not run on the authoring machine. The `compose-config` job passed on `e3da94b`.
3. Pytest emits two dependency warnings (FastAPI OpenTelemetry import path, Starlette `httpx` versus `httpx2`). The suite still passed. They are not product defects, and they were not suppressed.
4. Development Redis in Compose has no password. It is not published on a host port. Do not reuse that service definition in production.
5. HTTP from the Android client is limited to localhost, 127.0.0.1, and the emulator alias 10.0.2.2. A physical device on a LAN address cannot use cleartext with the current factory. That is intentional until a debug policy says otherwise.
6. Dependency pins are conservative and known to exist: Android Gradle Plugin 8.7.3, Kotlin 2.0.21, Compose BOM 2024.12.01, Gradle 8.11.1 on CI. They are not a claim about the newest 2026 releases.
7. No `LICENSE` file. The repository is public. External use is not granted by default.
8. The GitHub repository description was `Trading` at audit time. This phase did not change the description through the API. The README now states the full scope.
9. Alembic revision `0001_baseline` has never been applied to PostgreSQL here.
10. Provider adapters, agents, memory, market data, and live trading are absent on purpose. `THANOS_LIVE_TRADING_ENABLED=true` fails process startup.
11. CI check names confirmed on `e3da94b` are `backend-tests`, `secret-scan`, `compose-config`, `android-jvm`, and `android-assemble`. Actions still warn that checkout, setup-python, setup-java, and setup-gradle target Node.js 20. That warning did not fail the run. `actions/setup-java@v4` also warns that v4 is deprecated. Dependabot opened upgrade pull requests; they were not merged in Phase 01, including the major Android Gradle Plugin bump.
