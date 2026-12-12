# Verification matrix (CP-043)

One row per subsystem. "Automated" is pytest, JVM or Robolectric in CI. "Integration" is a test that crosses a process, database or network boundary. "Real-world" is a recorded run against the real external system, with its checkpoint. A blank real-world cell is never filled by a unit test.

Evidence commands, run in this session on Python 3.13.18 at the CP-043 commit:

- `cd backend && pytest -q` with `THANOS_TEST_POSTGRES_URL` set to a local PostgreSQL 16: `860 passed, 1 skipped in 525.05s` (the skip: Docker sandbox, no daemon)
- `cd backend && pytest -q` without PostgreSQL, at the starting commit `652ead0`: `829 passed, 13 skipped in 624.17s`
- `ruff check backend ai scripts research`: All checks passed
- `python scripts/generate_security_matrix.py --check`, `check_secrets.py`, `check_module_registry.py`, `check_docs_consistency.py`: all clean
- `bandit -q -r backend/app ai research -ll -b .bandit-baseline.json`: no new medium or high finding
- `pip-audit --skip-editable` in a venv with only `backend[dev]`: No known vulnerabilities found
- CI on `0bcc0cc`: 7/7 success, https://github.com/hamahasan441-png/ThanosAi/actions/runs/49016112179; backend `857 passed, 4 skipped` (Docker sandbox + 3 Redis tests without `redis-server` on the runner, fixed in the follow-up commit); both debug APKs passed `verify_apk.py` (SHA-256 in CHECKPOINTS CP-043)

| Subsystem | Implementation | Automated tests | Integration tests | Real-world verification | Known limitations |
| --- | --- | --- | --- | --- | --- |
| Backend platform | `backend/app/` | `test_health`, `test_config`, `test_errors`, `test_logging` | App import in the Docker image (CI `compose-config`) | Backend answered `/health` inside the release APK on an emulator (CP-042) | `APP_VERSION` 0.14.0 differs from app 0.28.0 |
| Security | `backend/app/security/` | 81 tests in `test_phase14_*` (Hypothesis fuzzing); route inventory equals policy | Append-only audit triggers on PostgreSQL 16 (`test_phase14_postgres`) | Owner creation and sign-in on an emulator (CP-042) | No external notifier; no real DR restore |
| Migrations (PostgreSQL) | `backend/migrations/` 0001–0012 | `test_migrations` (single head) | Upgrade, downgrade, clean install on PostgreSQL 16 (7 test files) | CI PostgreSQL service; local PostgreSQL 16 in this session (12 passed) | — |
| Schema parity (Remote vs Embedded) | `ai/core/schema_upgrade.py` | `test_schema_integrity` (10, new) | Alembic head on SQLite compared with all 8 ORM bases | — | Only additive nullable columns upgrade on a phone |
| AI providers | `ai/providers/`, `ai/routing/` | `test_phase03`, `test_infinity_m12_providers`, `test_model_selection`, `test_rate_limits` | Mocked HTTP transports | **None** (no credential) | Live behaviour unknown |
| Agents, memory, web, engineering | `ai/agents`, `ai/memory`, `ai/web`, `ai/engineering` | `test_phase04`–`test_phase07` | Docker sandbox test (skipped without a daemon) | Keyless search from a container (CP-038) | LangGraph, Qdrant, Playwright not installed |
| Workflows | `ai/workflows/` | `test_phase10`, `test_phase10_api` | Real Redis and PostgreSQL 16 (`test_phase10_infra`) | — | Compose worker not run |
| Quant data | `research/quant/` | `test_phase11`, `test_quant_m19*`, `test_infinity_m20`, `test_infinity_m27` | Feed resume after a real timeout (CP-032) | Dukascopy, Binance, Kraken, ECB fetched for real (CP-019, CP-032, CP-033, CP-041) | Coinbase, Bitstamp, Stooq absent; Kraken last 720 bars; USDJPY and crypto single-source |
| Discovery and chart intelligence | `research/discovery/`, `research/intelligence/` | `test_phase08`, `test_phase09` | — | Binance BTC/ETH H1 (Phase 09) | XAUUSD/FX chart run not done |
| AMQI X | `research/amqi_x/` | `test_phase12` (37) | Experiment registry on PostgreSQL | BTC/ETH H1, EURUSD M1 programmes (Phase 12) | Narration with a live model not run |
| Infinity engines | `research/infinity/` | `test_infinity*` (M9–M27) | Isolated compute jobs (M13) | Real cycles and a forward holdout on BTC/ETH H1 (CP-033–CP-039) | Findings are stylised facts; nothing tradable |
| Strategy DNA and lifecycle | `research/infinity/strategy_dna.py`, `research/trading/validation.py` | `test_infinity_m15`, `test_infinity_m24`, `test_phase13` | — | Four pre-declared rules rejected at purged CV on real BTC/ETH (Phase 13) | No real finding passes the M15 gate |
| Self-improvement | `research/infinity/improve.py` | `test_infinity_m16` (50) | Docker gate (not run: no daemon) | — | Research image not built |
| Risk | `research/trading/risk.py` | `test_phase13` | — | — | No Monte Carlo, stress or regime-dependent limits |
| Paper trading | `research/trading/paper.py`, `simulator.py`, `replay.py` | `test_phase13`, `test_infinity_m24` | Tick replay rebuilt 7,053 real EURUSD bars (CP-037) | — | No independent paper validation run |
| MT5 bridge | `research/trading/mt5.py`, `mql5/ThanosBridge.mq5` | `test_phase13` (fixtures) | — | **None**: EA not compiled, no terminal | Demo connectivity BLOCKED |
| Android Remote | `android/` remote flavour | 271 `@Test` methods (JVM, Robolectric) | `assembleRemoteDebug` + `verify_apk.py` in CI | — | Not run on a device |
| Android Embedded | `backend/app/embedded.py`, `android/embedded`, `:feature:embedded` | `test_embedded_m18`, Robolectric setup tests | `assembleEmbeddedDebug` + `verify_apk.py` in CI | Release APK on an x86_64 emulator: backend start, owner, sign-in, target, same-key update (CP-042) | Never on a real phone; no battery/memory measurement |
| Release signing | `android/app/build.gradle.kts`, CI `android-release` | — | Local signed build verified by `apksigner` (CP-042) | — | CI job needs secrets and a manual dispatch |
| Release guards | `scripts/verify_apk.py`, `scripts/check_docs_consistency.py` | `test_release_guards` (9, new) | Run in CI | Both real debug APKs accepted in CI run 49016112179 | `aapt2` checks need the SDK (CI only) |
