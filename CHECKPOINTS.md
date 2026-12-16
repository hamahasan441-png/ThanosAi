# Checkpoints

## CP-000 — repository before Phase 01

- Remote: `hamahasan441-png/ThanosAi`
- Commit: `42b6e3b90358fa5ddc4bf8f846b8f967d80e1a84`
- Tree: `README.md` only
- Content: `# ThanosAi` and `Trading`
- Recovery: that blob remains in git history. Do not reset `main` to it; the foundation commit is the parent of later work. Use `git show 42b6e3b90358fa5ddc4bf8f846b8f967d80e1a84:README.md` to read the stub.

## CP-001 — Phase 01 foundation

- Date: 2026-12-08
- Scope: backend foundation, AI contracts, Android source skeleton, Compose file, CI workflows, architecture and recovery documents.
- Backend tests executed: yes.
- Exact local result: `29 passed, 2 warnings in 0.72s`
- Ruff: `All checks passed!`
- Health endpoint executed through FastAPI `TestClient`: HTTP 200, body `{"status":"ok","service":"thanos-ai","version":"0.1.0","environment":null}`
- Readiness without `THANOS_DATABASE_URL`: HTTP 200, database check `not_configured`
- Android build: not executed. Android SDK and Gradle were not installed.
- Docker Compose config: not executed. Docker was not installed.
- Database migration: not applied. No database was configured. `alembic upgrade` was not run. The revision id `0001_baseline` was loaded by Alembic's script directory in a unit test.
- Secrets committed: none found by `scripts/check_secrets.py` during pytest.
- Recovery: revert the Phase 01 commit. There is no database volume to restore from this checkpoint. Do not force-push.
- Not verified on the first push (`c2e1b31`): `android-assemble` failed because `android-actions/setup-android@v3` tried to install the removed SDK package `tools`. `backend-tests`, `secret-scan`, `compose-config`, and `android-jvm` passed on that run: https://github.com/hamahasan441-png/ThanosAi/actions/runs/48091539193
- Verified on `e3da94b` after the SDK install fix. Run https://github.com/hamahasan441-png/ThanosAi/actions/runs/48092009391 concluded success:
  - `backend-tests` success
  - `secret-scan` success
  - `compose-config` success
  - `android-jvm` success (domain and network unit tests)
  - `android-assemble` success (`:app:assembleDebug`)
- These CI passes do not move any module to `VERIFIED`. The Android result is a debug assemble and JVM tests of the skeleton, not a finished client.

Phase 01 stops here.

## CP-003 — before Phase 04

- Date: 2026-12-08
- Commit: `14a9e766ab7bc3b4e1c2e4c545ae3a94c9c457ec`
- Content: Phase 03.5 audit merged. No open-source candidate installed. Hilt ignore is `>= 2.53`.
- Recovery: this commit remains on `main`. Do not reset it.

## CP-004 — Phase 04 control plane

- Date: 2026-12-08
- Scope: `ai/agents/`, `/api/v1/agents`, Android Agent Center client, docs.
- Backend tests: `cd backend && pytest -q` → `64 passed, 2 warnings in 0.96s` on Python 3.10.
- Ruff: clean for the agent package, backend app, and `test_phase04.py`.
- Live provider: not called.
- Gradle and Android SDK: not installed in the authoring environment. Agent Center is not assembled here.
- LangGraph: not imported.
- MT5: tool denied. No order path.
- Recovery: revert the Phase 04 commit. If `THANOS_AGENT_STATE_PATH` was used only in tests, there is no durable volume to restore.


## CP-002 — before Phase 03.5

- Date: 2026-12-08
- Commit: `bd307f04bf42a38c14a97df7abb0678f0c820be7`
- Branch created from it: `phase-03.5-ecosystem`
- Recovery: this commit is the parent of the ecosystem audit. No database volume was created.

## CP-003 — Phase 03.5 decisions, not installations

- Scope: license audit, compatibility matrix, integration boundaries, security review, and `ai/ecosystem/registry.py`.
- Installed candidates: none.
- External processes started: none.
- Local test of the registry only: `4 passed`.
- Full backend pytest and Android assemble: not re-run for this phase.
- Live trading: still hard-disabled. No order path.
- Recovery: revert the Phase 03.5 commits. There is no service volume to delete.

## CP-005 — before Phase 05

- Date: 2026-12-08
- Commit: `f68f740`
- Branch: `phase-04-agents`
- Content: Phase 04 agent control plane. LangGraph not installed. Not merged to `main` at the time this note was written.
- Recovery: that commit remains on `phase-04-agents`.

## CP-006 — Phase 05 memory

- Date: 2026-12-08
- Scope: `ai/memory/`, Alembic `0002_memory`, `/api/v1/memory`, Android Memory Center.
- Backend tests: `cd backend && pytest -q` → `78 passed, 2 warnings in 1.65s` on Python 3.10.
- Postgres upgrade: not run.
- Qdrant and Graphiti: not installed.
- Gradle: not run.
- Recovery: revert the Phase 05 commit. Delete the SQLite file only if one was created outside the repository.

## CP-007 — pre-Phase-06 audit, assemble red

- Date: 2026-12-08
- Commit: `5bf797c`
- Actions: https://github.com/hamahasan441-png/ThanosAi/actions/runs/48116350607
- Passed: `backend-tests`, `secret-scan`, `compose-config`, `android-jvm`
- Failed: `android-assemble`. `:app` could not access `okhttp3.OkHttpClient`.
- Web research: `ai/web/boundary.py` still refuses search and browse. Phase 06 was not started.
- Recovery: `5bf797c` stays in history. The factory fix is a later commit and must not be described as a green assemble until its own run says so.

## CP-008 — assemble green, Phase 06 not started

- Date: 2026-12-08
- Commit: `f9e5ad0`
- Actions: https://github.com/hamahasan441-png/ThanosAi/actions/runs/48117730565
- Result: `backend-tests`, `secret-scan`, `compose-config`, `android-jvm`, and `android-assemble` passed.
- Not claimed: a device run, a live model call, Postgres `alembic upgrade`, or any installed Phase 03.5 candidate.
- Phase 06: not started. `ai/web/boundary.py` still refuses search and browse.

## CP-009 — Phase 06 HTTP read, browser not installed

- Date: 2026-12-08
- Parent: `7d8e0d7`
- Playwright, Browser Use, Crawl4AI: not installed.
- Backend tests: `cd backend && pytest -q` → `89 passed, 2 warnings in 1.92s` on Python 3.10.
- Live Brave call: not made.
- Gradle: not run. The Research screen is not in the `f9e5ad0` APK.
- Phase 07: not started.

## CP-010 — review fixes after Phase 06

- Date: 2026-12-08
- Parent: `5da0d1d`
- Scope: bug fixes in the backend, `ai/`, `research/`, the Dockerfile, CI, and one Android DTO. No new phase work. No dependency added.
- Ruff: `All checks passed!`
- Backend tests: `cd backend && pytest -q` → `113 passed, 1 warning in 2.27s` on Python 3.13.18 (local). Not run on 3.10 here; that interpreter is not installed.
- Live check: one `fetch_page("https://example.com/")` through the pinned connection returned `Example Domain`.
- Docker build: not run locally (Docker is not installed). The new CI step builds the image and imports `app.main`.
- Gradle: not run locally. `ResearchApiTest` is new and runs in `android-jvm`.
- Postgres: not contacted. No migration was added.
- Recovery: revert the review commit. There is no data migration to undo.

## CP-011 — Phase 07 software engineering engine

- Date: 2026-12-08
- Parent: `2abb123` (squash merge of PR #23; same tree as `73f2045`)
- Scope: `ai/engineering/`, `/api/v1/engineering`, engineering settings, sandbox Dockerfile, Phase 04 tool registry entries, `lookup_repo.pushed_at`, Android Engineering Center, docs. No new Python or Android dependency.
- Ruff: `ruff check backend ai scripts research` → `All checks passed!`
- Repository checks: `secret scan clean`, `module registry ok: 15 modules`, `android structure present (12 paths)`.
- Backend tests: `cd backend && pytest -q` → `156 passed, 1 warning in 8.62s` on Python 3.13.18 (local). Python 3.10 is not installed here; the dependency inventory test skips without `tomllib`.
- Real Docker: `pytest -q tests/test_phase07.py -k docker` → `2 passed, 41 deselected, 1 warning in 2.64s`, using a local image `thanos-sandbox-python:0.7` made with `docker commit` from `python:3.12-slim` plus `pytest==9.2.0` and `ruff==0.17.6`. The Dockerfile itself was not built here (PyPI unreachable from `docker build` through the session proxy).
- End-to-end with real Docker and a scripted model caller: wrong patch failed in the sandbox, one repair, targeted and full tests passed, checkpoint committed, approved apply wrote the source without a commit, approved rollback reversed it, state reloaded.
- Gradle 8.14.3, JDK 17, local: `gradle :domain:test :core:network:test` → BUILD SUCCESSFUL (8 tests, including 2 in `EngineeringApiTest`). `gradle :app:assembleDebug` → BUILD SUCCESSFUL. Both needed retries for Maven Central HTTP 429; `hilt-core-2.52.jar` came from `~/.m2` (SHA-1 checked) through an init script outside the repository. Not a device test. CI not yet run.
- Live model provider: not called.
- Postgres: not contacted. No migration was added.
- Recovery: revert the Phase 07 commit. Engineering state is an optional JSON file (`THANOS_ENGINEERING_STATE_PATH`) and workspaces live under `THANOS_ENGINEERING_WORKSPACE_ROOT`; delete them if a rollback leaves them behind. No database migration to undo.

## CP-012 — Phase 08 discovery and intelligence engine

- Date: 2026-12-08
- Parent: `ad3cd25` (squash merge of PR #24)
- Scope:
  - `research/discovery/`, `/api/v1/discovery` and research settings;
  - Alembic `0003_research`;
  - CI lint now covers `research/`;
  - Android Quant Lab and `DiscoveryApi`;
  - docs.
- New dependency: `numpy>=2.0,<3` (backend). No Android dependency.
- Ruff: `ruff check backend ai scripts research` → `All checks passed!`
- Repository checks: `secret scan clean`, `module registry ok: 15 modules`, `android structure present (12 paths)`.
- Backend tests: `cd backend && pytest -q` → `197 passed, 1 warning in 26.77s` on Python 3.13.18 (local). Phase 08 alone: `pytest -q tests/test_phase08.py` → `41 passed, 1 warning in 19.71s`.
- What the tests show:
  - A planted three-down-bars rule is discovered, validated and survives adversarial testing.
  - Random walks produce no confident pattern, no validated strategy and no survivor.
  - Corrupt data is rejected.
  - Chart markers equal the trade records.
  - Records refuse update and delete.
  - Live promotion is refused.
  - A failed cycle resumes from its checkpoint, and cancellation stops a cycle.
- Alembic on SQLite: `upgrade head` to `0003_research` and `downgrade 0002_memory` both succeeded. Postgres: not contacted.
- Gradle 8.14.3, JDK 17, local and offline:

  | Command | Result |
  | --- | --- |
  | `gradle :core:network:test :app:assembleDebug` | BUILD SUCCESSFUL; `DiscoveryApiTest` 4 tests, 0 failures; debug APK 11,105,363 bytes |
  | `gradle :domain:test :data:test :core:network:test` | BUILD SUCCESSFUL |
  | `gradle testDebugUnitTest` | not completed: AARs missing from the offline cache, an environment gap |

  Not a device test. CI not yet run.
- Real market data: NOT RUN. `datafeed.dukascopy.com` returned HTTP 429 to both probes, so no real-market discovery result is recorded.
- Live model provider: not used. The engine needs none.
- Recovery: revert the Phase 08 commit.
  - If `0003_research` was applied somewhere, run `alembic downgrade 0002_memory` first. It drops only the `research_*` tables.
  - Datasets and the default SQLite store live under `THANOS_RESEARCH_DATA_PATH`; delete that directory if it is no longer wanted.

## CP-013 — Phase 09 chart intelligence and market learning

- Date: 2026-12-09
- Parent: `5812ef5` (squash merge of PR #25). The Phase 09 commits were rebased onto it from `60c137b`, with identical trees.
- Scope:
  - `research/intelligence/` (24 modules);
  - `/api/v1/intelligence` (32 routes) and three research job settings;
  - Alembic `0004_intelligence`;
  - Android Market Intelligence and `IntelligenceApi`;
  - docs, including `docs/CHART_INTELLIGENCE.md`.
- New dependency: none.
- Ruff: `ruff check backend ai scripts research` → `All checks passed!`
- Repository checks: `secret scan clean`, `module registry ok: 15 modules`, `android structure present (12 paths)`.
- Backend tests: `cd backend && pytest -q` → `231 passed, 1 skipped, 1 warning in 46.99s` on Python 3.13.18 (local). Phase 09 alone: `pytest -q tests/test_phase09.py` → `35 passed, 1 warning in 30.20s`.
- What the tests show:
  - Truncated re-detection finds no lookahead in structure, liquidity, S/R or candles.
  - Random walks yield no validated pattern and no accepted hypothesis, and their adversarial verdict is `broken`.
  - Random walks are labelled mostly `neutral` by the environment rule.
  - A planted motif is validated, a planted lead-lag is found, and the HMM separates planted volatility regimes.
  - Records refuse update and delete. Lineage refuses a strategy→pattern link below `out_of_sample_validated`.
  - `consume(mode="live")` raises.
  - Jobs pause, resume, cancel and recover, and limits and schedules are enforced.
  - The API returns 503 without configuration and runs end to end.
- Alembic on SQLite: `upgrade head` to `0004_intelligence` and `downgrade 0003_research` both succeeded. Postgres: NOT RUN.
- Gradle 8.14.3, JDK 17, local and offline:

  | Command | Result |
  | --- | --- |
  | `gradle :domain:test :core:network:test :app:assembleDebug` | BUILD SUCCESSFUL; `:core:network` 13 tests, 0 failures (`IntelligenceApiTest` 3); debug APK 11,277,156 bytes |

  Not a device test. CI had not run on the Phase 09 commits at the time of writing.
- Real data: one run, recorded in `docs/CHART_INTELLIGENCE.md`.
  - Source: Binance public klines (`data-api.binance.vision`), BTCUSDT and ETHUSDT 1h, 2024-12-01 to 2025-12-01, 8761 bars each. Raw responses were hashed.
  - Jobs: standard and deep BTCUSDT jobs, an autonomous scan, and two quick child jobs, all `completed`.
  - Not committed: data and store live in the session scratchpad.
  - XAUUSD/FX: NOT RUN. Dukascopy HTTP 429 and dropped tunnels.
- Live model provider: not used. MT5 EA, ONNX and Telegram: not present in this repository.
- Recovery: revert the Phase 09 commits.
  - If `0004_intelligence` was applied somewhere, run `alembic downgrade 0003_research` first. It drops only the Phase 09 tables.
  - Research data stays under `THANOS_RESEARCH_DATA_PATH`.

## CP-014 — Phase 10 workflow and automation engine

- Date: 2026-12-09
- Parent: `f9a2606` (squash merge of PR #26).
- Scope:
  - `ai/workflows/` (13 modules);
  - `backend/app/services/workflow_runtime.py`, `backend/app/api/v1/workflows.py` (29 routes) and `backend/app/workers/`;
  - three workflow settings;
  - Alembic `0005_workflows` (17 tables);
  - the Compose `worker` service and Redis AOF;
  - Android `WorkflowApi` and the Workflows screen;
  - docs, including `docs/WORKFLOW_ENGINE.md` and the roadmap reconciliation.
- New dependency: `redis>=5.2,<7` (Python client). No new Android dependency.
- Ruff: `ruff check backend ai scripts research` → `All checks passed!`
- Repository checks: `secret scan clean`, `module registry ok: 15 modules`, `android structure present (12 paths)`.
- Backend tests (local, Python 3.13):

  | Command | Result |
  | --- | --- |
  | `THANOS_TEST_POSTGRES_URL=postgresql+psycopg://thanos@127.0.0.1:55432/wftest pytest -q` (in `backend/`) | `276 passed, 1 skipped, 1 warning in 73.18s` |
  | Phase 10 and migration tests alone (`tests/test_phase10.py`, `tests/test_phase10_api.py`, `tests/test_phase10_infra.py`, `tests/test_migrations.py`) | `46 passed, 1 warning in 19.86s` |

  The skip is the Phase 07 Docker sandbox test (`docker daemon or sandbox image unavailable`).
- Real services: Redis 7.0.15 started by the tests, and a local PostgreSQL 16.15. On PostgreSQL:
  - `upgrade head` and `downgrade base`;
  - `0004_intelligence` ↔ `0005_workflows`;
  - concurrent step claims.

  The Redis tests cover:
  - consumer-group workers;
  - reclaim and dead letter after five deliveries;
  - an outage with fallback to the database;
  - recovery of messages lost when the stream was deleted.
- What the tests show:
  - Validation refuses cycles, bad references, forbidden permissions and code-like definitions.
  - Versions are immutable.
  - Idempotency keys return the same run.
  - Retryable failures back off, and non-retryable failures do not retry.
  - An expired lease on a non-idempotent task leads to `recovery_required`, not a silent retry.
  - Two workers cannot both claim a step.
  - A stale approval hash is refused.
  - Pause, resume and cancel follow the transition table.
  - Deadlines time runs out.
  - Child workflows are depth-limited.
  - Cron handles the DST gap and overlap.
  - Schedules never fire twice for one due time.
  - Event loops are refused.
  - Unconfigured capabilities fail as `not_configured`.
  - Live trading stays refused.
  - Real Phase 08 discovery and Phase 09 research jobs complete through the adapters.
- Process smoke: `python -m app.workers.main` against PostgreSQL and Redis.
  - A two-step run completed.
  - A `web.fetch` of 127.0.0.1 failed with `ssrf_blocked`, as designed.
  - SIGTERM exited 0, and the worker row became `stopped`.
- Gradle 8.14.3, JDK 17, local and offline:

  | Command | Result |
  | --- | --- |
  | `gradle :domain:test :core:network:test` | BUILD SUCCESSFUL; `:core:network` 18 tests, 0 failures (`WorkflowApiTest` 5) |
  | `gradle :app:assembleDebug` | BUILD SUCCESSFUL; debug APK 11,345,729 bytes |

  Not a device test.
- NOT RUN:
  - `docker compose` (no Docker daemon);
  - CI, which had not run on these commits at the time of writing;
  - a live model provider.
- Recovery: revert the Phase 10 commit.
  - If `0005_workflows` was applied, run `alembic downgrade 0004_intelligence` first. It drops only the `wf_*` tables.
  - Redis stream `thanos:wf:tasks` can be deleted. PostgreSQL is authoritative.

## CP-015 — Phase 11 quantitative research lab

- Date: 2026-12-09
- Parent: `df3c287` (squash merge of PR #27).
- Scope:
  - `research/quant/` (10 modules);
  - `backend/app/api/v1/quant.py` (29 routes) and `backend/app/services/quant_runtime.py`;
  - three workflow tasks and two typed events (`ai/workflows/adapters.py`, `ai/workflows/events.py`);
  - six `THANOS_QUANT_*` settings;
  - Alembic `0006_quant` (12 tables);
  - Android `QuantApi` and the Quant Lab sections;
  - docs, including `docs/QUANT_LAB.md`.
- No new Python or Android dependency.
- Ruff: `ruff check backend ai scripts research` → `All checks passed!`
- Repository checks: `secret scan clean`, `module registry ok: 15 modules`, `android structure present (12 paths)`.
- Backend tests (local, Python 3.13):

  | Command | Result |
  | --- | --- |
  | `THANOS_TEST_POSTGRES_URL=postgresql+psycopg://thanos@127.0.0.1:55432/wftest pytest -q` (in `backend/`) | `296 passed, 1 skipped, 1 warning in 88.58s (0:01:28)` |
  | `tests/test_phase11.py tests/test_migrations.py` with the same URL | `21 passed, 1 warning in 21.27s` |

  The skip is the Phase 07 Docker sandbox test (`docker daemon or sandbox image unavailable`).
- What the tests show:
  - Acquisitions complete, are idempotent, and record immutable provenance.
  - A tampered raw file fails as `raw_corrupt`.
  - Gaps and duplicates are reported, not removed.
  - A rate limit stops the run as `partial`, nothing is registered, and resume completes it.
  - Cancel works, and validation codes are returned.
  - MT5 fixture import keeps observed spreads.
  - Synthetic data is never eligible.
  - The gate refuses ineligible datasets, and the config hash covers every input.
  - Repeats are flagged, and reproducibility is checked.
  - Incompatible comparisons are flagged.
  - Evidence labels never assess tradability.
  - Multi-market conversion is explicit.
  - Tasks declare permissions.
  - A full API flow runs through a Phase 10 worker, with trusted-network refusal and stored events.
  - On PostgreSQL 16, `0006_quant` runs upgrade and downgrade.
- Real-data run (2026-12-09), through the API and a Phase 10 worker against the real hosts:

  | Acquisition | Result |
  | --- | --- |
  | Binance BTCUSDT H1, 2024-01-01 to 2024-07-01 | 4368 bars, `accepted_with_warnings` 98.57 |
  | Binance ETHUSDT H1, same range | 4368 bars, `accepted_with_warnings` 97.14 |
  | Dukascopy EURUSD M1, 2024-03-04 to 2024-03-06 | 2880 bars, `accepted_with_warnings` 94.29 |

  - Both providers then reported `available` with `live_tested: true`.
  - Experiments `single`, `multi_instrument`, `walk_forward` and `out_of_sample` completed. All units were `exploratory`, with tradability `not_assessed`.
  - Multi-market H4 BTC/ETH correlation was 0.83.

  The run found the unregistered event types, which are now fixed and tested.
- Gradle 8.14.3, JDK 17, local and offline:

  | Command | Result |
  | --- | --- |
  | `gradle :domain:test :core:network:test :app:assembleDebug` | BUILD SUCCESSFUL; `:core:network` 27 tests, 0 failures (`QuantApiTest` 9); debug APK 11,469,662 bytes |

  Not a device test.
- NOT RUN:
  - `docker compose` (no Docker daemon);
  - CI, which had not run on this commit at the time of writing;
  - a real MT5 export;
  - bid/ask or tick data, because no provider in this build serves it.
- Recovery: revert the Phase 11 commit.
  - If `0006_quant` was applied, run `alembic downgrade 0005_workflows` first. It drops only the `quant_*` tables.
  - Raw and dataset files under `THANOS_RESEARCH_DATA_PATH/quant` can be deleted. Datasets registered by Phase 11 stay in the Phase 08 store as ordinary versions.

## CP-016 — Phase 12 AMQI X

- Date: 2026-12-09
- Parent: `a2f46e8` (squash merge of PR #28).
- Scope:
  - `research/amqi_x/` (16 modules);
  - `backend/app/api/v1/amqi.py` (21 routes) and `backend/app/services/amqi_runtime.py`;
  - the workflow task `amqi.research.run`, the built-in workflow `amqi.program` and the typed event `amqi.program.finished`;
  - six `THANOS_AMQI_*` settings;
  - Alembic `0007_amqi` (7 tables);
  - Android `AmqiApi` and Quant Lab section F, which the `amqi` route opens;
  - docs, including `docs/AMQI_X.md`;
  - a guard in the Phase 08 backtester: no trade when the stop distance is zero.
- No new Python or Android dependency.
- The prompt text ends at the heading "15.1 Negative Knowledge Engine". Sections 0–15 were built from what was received. Negative knowledge reuses the Phase 08 table, and nothing after that heading was built.
- Ruff: `ruff check backend ai scripts research` → `All checks passed!`
- Repository checks: `secret scan clean`, `module registry ok: 15 modules`, `android structure present (12 paths)`.
- Backend tests (local, Python 3.13):

  | Command | Result |
  | --- | --- |
  | `THANOS_TEST_POSTGRES_URL=postgresql+psycopg://thanos@127.0.0.1:55432/wftest pytest -q` (in `backend/`) | `327 passed, 1 skipped, 1 warning in 136.71s (0:02:16)` |
  | `tests/test_phase12.py tests/test_migrations.py` with the same URL | `32 passed, 1 warning in 44.84s` |

  The skip is the Phase 07 Docker sandbox test (`docker daemon or sandbox image unavailable`).
- What the tests show:
  - **Provider independence:** no provider or gateway import in `research/amqi_x/` (AST check). Every mode leaves research independent of a provider. `local_ai` refuses non-local providers.
  - **Narration:** refused in `full_offline`, and refused when the registry would route to a different provider. The verifier flags invented numbers.
  - **Knowledge store:** records are idempotent, immutable and hash-verified. Synthetic records are capped at `experimental`.
  - **Bookkeeping:** lifecycle transitions are checked and recorded. The trial ledger counts repeats and near-duplicates. The holdout register counts configurations.
  - **Statistics:** BH with the ledger family; PBO; event thinning; the matrix profile matches brute force.
  - **Engines:** every engine runs offline on a random walk with no result at `out_of_sample_validated` or above.
  - **Studies:** the causal ladder and market studies run. Evolution is multi-objective and never promotes.
  - **Adversarial:** every test is recorded, and duplicate candles are detected.
  - **Time machine and synthetic data:** the time machine is leak-free, and synthetic series are labelled.
  - **Calibration:** the null runs find nothing, and the positive control is found.
  - **Director:** it never scores by profit and deduplicates programs. Programs run, pause and resume.
  - **API:** a full flow through a Phase 10 worker, a 503 without workflows, and the registry and event type are checked. `0007_amqi` runs upgrade and downgrade on PostgreSQL 16.
  - **Regressions from the real-data run:**
    - flat zero-volume bars do not explode the outcomes;
    - the backtester skips a zero stop distance;
    - motifs profile a long series;
    - grammar and motif findings are challenged before they are stored.
- Real-data run (2026-12-09), through the API and a Phase 10 worker against the real hosts:

  | Data | Result |
  | --- | --- |
  | Binance BTCUSDT H1, 2023-01-01 to 2024-07-01 | 13,127 bars, completed |
  | Binance ETHUSDT H1, same range | 13,127 bars, completed |
  | Dukascopy EURUSD M1, 2024-03-04 to 2024-03-16 | `partial` on the first try: day 2024-03-04 failed `ConnectTimeout` four times, so nothing was registered. `resume` completed it with 17,280 bars, `accepted_with_warnings` 91.43 |

  **First program, before the fixes below.**

  - On BTC/ETH: 18 of 18 studies in 56 s. The best grade was `preliminary`.
  - On EURUSD M1 it exposed four defects:
    1. `motifs` and `anomalies` failed with "8801 windows exceeds the 8000 limit".
    2. A signed outcome had a validation edge of −5.96e88 ATR. Wilder's ATR decays to about 1e-90 over flat weekend candles.
    3. The Phase 08 backtester divided by a zero stop distance for the same reason.
    4. Grammar sequences reached `walk_forward_validated` (3) and `out_of_sample_validated` (1) on the absolute-move outcome. Those grades came without an adversarial challenge, because only the hypothesis lab challenged findings.

  **Fixes.**

  - Matrix profiles cover the most recent 8000 windows.
  - Inactive bars (no range, no volume) are never events and are excluded from the magnitude baseline.
  - Signed outcomes are undefined below an ATR floor.
  - The magnitude baseline is per volatility state and UTC hour for intraday data.
  - The backtester skips a zero stop distance.
  - Grammar and motif findings whose signed outcome reaches `statistically_supported` are challenged before they are stored.

  **Attribution.** This was measured on the stored EURUSD data, with only the grammar engine re-run. The inactive-bar exclusion alone removes the high grades. Without it: 6 `walk_forward_validated`, 1 `out_of_sample_validated`, 3 `preliminary`. With it: none above `preliminary`. The hour cell moves `preliminary` from 10 to 6. These were artefacts of 3,062 flat weekend bars (17.7% of the series), not market structure.

  **Second program, after the fixes, on the same three datasets with an empty knowledge store.**

  - 26 of 26 studies in 69 s. Both workflow executions ended `completed`, with 2 `amqi.program.finished` events.
  - The policy was `full_offline`, with `core_requires_provider: false`. No provider was configured.
  - Library:

    | Kind | Grades |
    | --- | --- |
    | hypothesis | 162 inconclusive, 17 requires_more_data, 6 preliminary |
    | grammar_sequence | 110 inconclusive, 10 preliminary |
    | motif | 23 inconclusive, 9 requires_more_data, 4 preliminary |
    | anomaly | 2 preliminary, 1 inconclusive |
    | strategy_candidate | 9 inconclusive |
    | finding | 8 requires_more_data, 6 inconclusive |

    It also holds descriptive records: 3 genome, 3 regime, 3 causal and 2 cross_market.
  - **No record on real data reached `statistically_supported` or above, so no adversarial challenge was triggered.**
  - The trial ledger holds 705 distinct trials, 439 of them effective.
  - The null calibration with the same code passed: 992 tests, 0 false out-of-sample findings, supported share 0.000, positive control detected in 18 of 60 hypotheses.
  - The time machine at BTCUSDT bar 9000 was leak-free.
- Gradle 8.14.3, JDK 17, local and offline:

  | Command | Result |
  | --- | --- |
  | `gradle :domain:test :core:network:test :app:assembleDebug` | BUILD SUCCESSFUL; `:domain` 2 tests, `:core:network` 33 tests, 0 failures (`AmqiApiTest` 6); debug APK 11,531,184 bytes |

  Not a device test.
- NOT RUN:
  - `docker compose` (no Docker daemon);
  - CI, which had not run on this commit at the time of writing;
  - narration through a real provider, because no provider key or local model exists here. Only refusals and route checks are tested;
  - the prompt sections after 15.1, because they were not received.
- Recovery: revert the Phase 12 commit.
  - If `0007_amqi` was applied, run `alembic downgrade 0006_quant` first. It drops only the `amqi_*` tables.
  - Rejections that AMQI X mirrored into the Phase 08 negative-knowledge table carry the tag `amqi_x`. They stay after a downgrade, as ordinary negative records.

## CP-017 — AMQI X validation gates and experiment registry (0.12.1)

- Date: 2026-12-09
- Parent: `b2b76c9` (CP-016, same branch, PR #29).
- Scope:
  - `research/amqi_x/study.py`: purged k-fold of the selection procedure, embargoed frozen-rule walk-forward, holdout budget refusal and confirmation gate;
  - `research/amqi_x/hypothesis_lab.py`: per-fold threshold refit;
  - `research/amqi_x/genome.py`: novelty reads only the research region;
  - `research/amqi_x/knowledge.py`: `holdout_seen`, `snapshot`;
  - `research/amqi_x/director.py`: registers every study run, failed ones included, and adds `reproduce`;
  - `research/discovery/store.py`: `ResearchStore.experiment`;
  - three routes in `backend/app/api/v1/amqi.py`;
  - six tests in `backend/tests/test_phase12.py`;
  - docs.
- No migration: the registry is the Phase 08 `research_experiments` table. No new dependency. Android was not changed.
- Ruff: `ruff check backend ai scripts research` → `All checks passed!`
- Repository checks: `secret scan clean`, `module registry ok: 15 modules`, `android structure present (12 paths)`.
- Backend tests (local, Python 3.13):

  | Command | Result |
  | --- | --- |
  | `THANOS_TEST_POSTGRES_URL=postgresql+psycopg://thanos@127.0.0.1:55432/wftest pytest -q` (in `backend/`) | `333 passed, 1 skipped, 1 warning in 128.85s (0:02:08)` |
  | `tests/test_phase12.py tests/test_migrations.py` with the same URL | `38 passed, 1 warning in 44.25s` |

  The skip is the Phase 07 Docker sandbox test.
- What the new tests show:
  - **Purged CV:** a planted edge passes, and noise fails. The refit callback runs once per fold, and its training mask never contains the fold or the embargo on either side.
  - **Walk-forward:** a planted edge passes. The windows are separated by exactly the embargo, and each counts only events whose outcome ends inside it. The wrong sign fails, noise fails, and a short region is `not_applicable`.
  - **Holdout:** past 25 configurations, a new configuration gets `budget_exhausted` and is neither read nor counted. A configuration that already read it may read it again without adding to the count.
  - `evaluate` reports both gates, and a random walk stays below `out_of_sample_validated`.
  - **Registry:** a program with one planted failing study registers both runs: `done` and `failed`, with the error and the bar digest, both rows hash-verified.
  - **Reproduction:** `reproduce` returns `reproduced` for the done run and for the failure. The original store gains no records. A different dataset gives `data_changed`, and a different code version gives `code_changed`. All 5 reproductions are registered.
  - **API:** list, detail (integrity and reproductions), 403 from an untrusted client, 200 `reproduced` locally, 404 and 409 for an unknown id.
- **Positive control after the gates** (measured while building them; the synthetic test is unchanged): a planted 0.3 ATR edge on a 4000-bar walk gives 9 `walk_forward_validated` and 7 `out_of_sample_validated`; on 12000 bars, 21 `walk_forward_validated`.
- **Real-data re-run** (2026-12-09): the same three stored datasets as CP-016 (BTCUSDT and ETHUSDT H1, EURUSD M1), an empty knowledge store, through the API and a Phase 10 worker.
  - 26 of 26 studies in 63 s. The grade counts are identical to the CP-016 second program; the best is `preliminary`.
  - No record reached `statistically_supported`, so the new gates had nothing to act on in this data.
  - The calibration program passed: 992 tests, 0 false out-of-sample findings, positive control detected (18 of 60).
  - `GET /amqi/experiments`: 48 study runs registered (26 from the program, 22 from the calibration program), all `done`. No study failed in this run, so failed-run registration on real data was not exercised; it is covered by the test above.
  - `POST /experiments/{id}/reproduce` on 6 of them (hypotheses, grammar and evolution across the three datasets): 6 `reproduced`, 1.5–4.7 s each.
  - The code version recorded was `b2b76c999245` with uncommitted changes on top. `reproduce` compares commits, not working trees (`KNOWN_ISSUES.md`).
- NOT RUN:
  - Gradle, because Android was not changed;
  - `docker compose`, because there is no Docker daemon;
  - CI, which had not run on this commit at the time of writing.
- Recovery: revert this commit. There is no migration. Rows it wrote to `research_experiments` (kinds `amqi_x.study` and `amqi_x.reproduction`) stay as ordinary experiment rows.

## CP-018 — Phase 13 trading, MT5 bridge and paper trading (0.13.0)

- Date: 2026-12-09
- Parent: `0735e55` (CP-017). Branch `ccr-f4dff11e-himdw7`. PR #29 was squash-merged as `87090a6` before CP-017 was pushed, so CP-017 and CP-018 reach main together in the next PR.
- Scope:
  - `research/trading/` (11 modules) and the MQL5 EA;
  - `backend/app/services/{trading,mt5,risk}_runtime.py` and `backend/app/api/v1/trading.py` (46 routes);
  - settings, `main.py`, `router.py`, `workflow_runtime.py`;
  - `ai/workflows` (permission `paper_trading`, task `trading.paper.run`, event `trading.paper.finished`);
  - migration `0008_trading` (12 tables);
  - `backend/tests/test_phase13.py` (27 tests);
  - Android `TradingApi.kt`, `TradingApiTest.kt` (11 tests), `TradingCenterScreen.kt`, `TradingCenterViewModel.kt`, the `trading` route and the Quant Lab button;
  - docs `TRADING.md` and `MT5_BRIDGE_PROTOCOL.md`.
- Ruff: `ruff check backend ai scripts research` → `All checks passed!`
- Repository checks: `secret scan clean: .`, `module registry ok: 15 modules`, `android structure present (12 paths)`.
- Backend tests (local, Python 3.13, PostgreSQL 16):

  | Command | Result |
  | --- | --- |
  | `THANOS_TEST_POSTGRES_URL=postgresql+psycopg://thanos@127.0.0.1:55432/wftest pytest -q` (in `backend/`) | `360 passed, 1 skipped, 1 warning in 184.33s (0:03:04)` |
  | `tests/test_phase13.py tests/test_migrations.py` with the same URL | `28 passed, 1 warning in 33.58s` |

  The skip is the Phase 07 Docker sandbox test (`docker daemon or sandbox image unavailable`).
- Android (local, Gradle offline, JDK 17): `:domain:test :core:network:test :app:assembleDebug` exit 0. JVM tests: 44 in `:core:network` (11 new in `TradingApiTest`) and 2 in `:domain`, 0 failures. The debug APK was built. This is not a device test.
- What the new tests show:
  - **Settings:** live trading still refuses to start; a short bridge secret is refused; a blank one is unset; the secret never appears in `repr` or a dump.
  - **Contracts:** a package carrying code, a URL, missing limits, missing limitations or unsupported capabilities is refused, and the version is the body hash.
  - **Risk:** a missing profile, a missing limit or stale data rejects, and every check is reported. Unknown correlations count as full.
  - **Simulator:** the stop wins when both levels are in one candle, and a gap fills at the open.
  - **Records:** append-only rows refuse UPDATE and DELETE, and journal tampering is detected.
  - **Bridge:** it refuses without a secret, with a bad signature, or before pairing. Duplicates, reorders, gaps (7) and stale messages are counted, and the time basis is recorded. The EA source has no `OrderSend` or `CTrade`.
  - **Positive control:** a planted hour edge reaches `paper_eligible` and replays as `reproduced`. Noise fails at purged CV and its holdout is never read. A regime break (`edge_until=5000`) gives `holdout_failed`, and a retuned version is then refused on that holdout.
  - **Provenance:** synthetic or mismatched provenance is rejected.
  - **Paper:**
    - the trades hash is identical across batch sizes;
    - crash recovery gives the same trades;
    - pause, stop, halt and the kill switch flatten the account;
    - the look-ahead guard halts a non-causal rule;
    - review refuses to promote replayed bars.
  - **Workflow:** the task needs `paper_trading`, and `trading` and `order_execution` stay forbidden.
  - **API:** `not_configured` without a data path; 403 from an untrusted client. End to end: bridge, strategy, evaluate, paper run through a worker, aggregate routes, simulate, kill switch and journal, with no secret in any response.
  - **Migrations:** `0008_trading` upgrades and downgrades on PostgreSQL 16 (test). On SQLite, `alembic upgrade head`, `downgrade 0007_amqi`, `upgrade head` and `downgrade base` were run by hand and succeeded; no SQLite test covers it.
- **Real data** (2026-12-09, scratch copy of the CP-016 store): four rules declared before any result was seen, on Binance BTCUSDT and ETHUSDT H1 (13,127 bars each). Discovery used the first 60 %; the reserved holdout is the tail. Specs were operator-declared; costs were about 1 bp spread plus 0.1 % commission per side.

  | Rule | Symbol | Pooled CV mean R | p (one-sided) | State |
  | --- | --- | --- | --- | --- |
  | RSI(14) < 30 | BTCUSDT | −0.420 | 0.9999 | rejected at purged CV |
  | close > EMA200 and z20 < −1.5 | BTCUSDT | +0.056 | 0.33 | rejected at purged CV |
  | RSI(14) < 30 | ETHUSDT | −0.120 | 0.86 | rejected at purged CV |
  | close > EMA200 and z20 < −1.5 | ETHUSDT | −0.196 | 0.94 | rejected at purged CV |

  - All four reproduced, with identical result hashes.
  - Both holdout reservations are `untouched`.
  - No strategy was paper-eligible, so no real-data paper account was run.
  - EURUSD M1 was not evaluated.
- NOT RUN:
  - MQL5 compile (no MetaEditor here);
  - a real MT5 terminal: the bridge was exercised only by a Python test terminal that speaks the protocol;
  - `docker compose` (no Docker daemon);
  - a device test;
  - `0008_trading` on a deployment database;
  - CI, which had not run on this commit at the time of writing.
- Recovery: revert this commit. If `0008_trading` was applied somewhere, run `alembic downgrade 0007_amqi` there first, which drops the 12 `trading_*` tables. Experiment rows of kind `trading.validation` in `research_experiments`, and `mt5.*` dataset versions, stay as ordinary rows and files.


## CP-019 — Phase 14 security, governance and self-healing (0.14.0)

- Date: 2026-12-09
- Parent: `main` at `60252d5` (Phase 13 merged as PR #30). Branch `ccr-f4dff11e-himdw7`.
- **Scope:**
  - `backend/app/security/` (15 modules) and `research/trading/governance.py`;
  - the governor hook `ai/core/governance.py`, with checks in the agent and workflow engines;
  - `backend/app/api/v1/security.py` (51 routes under `/security`, `/identity`, `/governance`, `/incidents`, `/recovery`, `/audit`);
  - enforcement wired into `main.py` and the worker;
  - migration `0009_security` (18 tables, plus append-only triggers on PostgreSQL);
  - MQL5 EA signature v2;
  - workflow, discovery and intelligence decisions recorded under the authenticated identity;
  - tests `backend/tests/test_phase14_{security,api,governance,recovery,adversarial,postgres}.py` (81 tests);
  - Android `SecureHttp.kt`, `SecurityApi.kt`, `SecurityApiTest.kt` (7 tests), `KeystoreTokenStore.kt`, `SecurityCenterViewModel.kt`, `SecurityCenterScreen.kt`, network security configs and data extraction rules;
  - Compose, the Dockerfile, CI, `.env.example` and `.bandit-baseline.json`;
  - the eight `docs/PHASE14_*.md` files plus the plan.
- **Ruff:** `ruff check backend ai scripts research` → `All checks passed!`
- **Repository checks:** `secret scan clean`, `module registry ok: 15 modules`.
- **Backend tests** (local, Python 3.13, PostgreSQL 16):

  | Command | Result |
  | --- | --- |
  | `THANOS_TEST_POSTGRES_URL=postgresql+psycopg://thanos@127.0.0.1:55432/wftest pytest -q` (in `backend/`) | `441 passed, 1 skipped, 1 warning in 249.94s (0:04:09)` |

  The skip is the Phase 07 Docker sandbox test (`docker daemon or sandbox image unavailable`).
- **Scans:**
  - bandit 1.9.4 at medium and above over `backend/app ai research`: 5 findings, all pre-existing Phase 07 sandbox code, recorded in `.bandit-baseline.json`. Run with the baseline: exit 0. Phase 14 code: 0 findings at medium or above.
  - `pip-audit --skip-editable`: no known vulnerabilities.
- **Compose:** `docker compose --env-file .env.example -f infrastructure/docker/compose.yaml config` → exit 0.
- **Android** (local, Gradle offline, JDK 17): `:domain:test :core:network:test :app:assembleDebug` → exit 0. 53 JVM tests (51 in `:core:network`, 7 of them new in `SecurityApiTest`; 2 in `:domain`), 0 failures. The debug APK was built.
- **What the new tests show:** see `docs/PHASE14_VERIFICATION_REPORT.md`. In brief:
  - every route has a policy;
  - every authenticated route answers 401 without credentials;
  - more than 200 role denials hold;
  - idempotency, size limits, CORS and headers work;
  - the bridge v2 checks hold: replay, stale, revoked, terminal mismatch, v1 refused;
  - agents are governed at every model call and claim, and a tampered policy fails closed;
  - trading governance detects database tampering;
  - live trading cannot be enabled by configuration, roles, routes, agents, workflows or the bridge, and the source has no order code;
  - recovery actions are bounded and audited;
  - backups are encrypted, verified, restore-tested and pruned safely;
  - fuzzing never yields a 500;
  - no secret reaches the logs;
  - `0009` upgrades from `0008` with data, downgrades and re-upgrades on PostgreSQL.
- **Migration:** `0009_security` was applied on local PostgreSQL 16 three ways: from `0008` with seeded data, downgraded and upgraded again, and on a clean install. It was not applied to a deployment.
- **NOT RUN:**
  - `:app:assembleRelease` (the offline cache lacks `androidx.core:core:1.13.1`);
  - a device or emulator;
  - a Docker image build or stack start (no Docker daemon);
  - an MQL5 compile and a real MT5 terminal;
  - a real disaster-recovery restore into PostgreSQL;
  - an external incident notifier;
  - multi-replica rate limiting;
  - CI, which had not run on these commits at the time of writing.
- **Recovery:** revert the Phase 14 commits. If `0009_security` was applied somewhere, first run `alembic downgrade 0008_trading` there. That drops the 18 `sec_*` tables, the audit chain and incidents included, so take an encrypted backup first if you need to keep them.
  - Reverting restores the Phase 13 behaviour, in which the API is unauthenticated. Keep it on a trusted network until the revert is itself replaced.
  - Android: revert the same commits. A stored session token simply becomes unused.

## CP-020 — THANOS Infinity M1–M8 (unreleased)

- Date: 2026-12-09
- Parent: `bacfbd8` (Phase 14). Branch `ccr-f4dff11e-himdw7`.
- **Scope:**
  - `research/infinity/` (`information.py`, `mathlab.py`, `hypothesis.py`, `novelty.py`, `graph.py`, `meta.py`, `engine.py`);
  - `research/amqi_x/knowledge.py` (six record kinds, five lineage relations);
  - `backend/app/services/infinity_runtime.py`, `backend/app/api/v1/infinity.py` (11 routes), route policies and the security matrix rows, settings, the `infinity.cycle` workflow, task and event;
  - `backend/tests/test_infinity.py` (19 tests);
  - the 15 `docs/INFINITY_*.md` files and the recovery set.
- **Ruff:** `ruff check backend ai scripts research` → `All checks passed!`
- **Repository checks:** `module registry ok: 15 modules`.
- **Backend tests** (local, Python 3.13, PostgreSQL 16):

  | Command | Result |
  | --- | --- |
  | `THANOS_TEST_POSTGRES_URL=postgresql+psycopg://thanos@127.0.0.1:55432/wftest pytest -q` (in `backend/`) | `460 passed, 1 skipped, 1 warning in 273.32s (0:04:33)` |

  The skip is the Phase 07 Docker sandbox test.
- **Real-data run** (stored datasets: Binance BTCUSDT and ETHUSDT H1, 13,127 rows each; Dukascopy EURUSD M1, 17,280 rows):
  - BTC cycle: 8 questions, 103 candidates; 60 statistically interesting, 32 rejected, 11 inconclusive; 0 of 12 negative controls passed.
  - ETH cycle: 8 questions, 103 candidates; 58 statistically interesting, 33 rejected, 12 inconclusive; 0 of 12 negative controls passed.
  - `next_range ≈ 0.0026 + 0.494·(absret + rv20)`: test R² 0.313 on BTC, replicated on ETH (0.307) and EURUSD (0.358). Volatility clustering, a known effect.
  - Every `next_ret` equation was rejected. Nothing is tradable.
  - Details: `docs/INFINITY_EXECUTION_STATUS.md`.
- **NOT RUN:**
  - Android Gradle (no Android change);
  - Compose (no Docker daemon);
  - Infinity records written to PostgreSQL;
  - evidence levels above 2 (directive text truncated in §12);
  - CI, which had not run on this commit at the time of writing.
- **Recovery:** revert the Infinity commit. There is no migration. Infinity records already written to a knowledge store stay there as ordinary append-only records; the reverted code no longer reads them.

## CP-021 — THANOS Infinity M9: scientific validation and adversarial verification (unreleased)

- Date: 2026-12-09
- Parent: `462377e` (Infinity M1–M8, merged as PR #32). Branch `claude/infinity-m9-1796858330`.
- **History note.** CP-020 above names branch `ccr-f4dff11e-himdw7` and draft PR #31. PR #31 merged Phase 14 first, so M1–M8 went in through PR #32. CP-020 is kept as written.
- **Scope:**
  - new `research/infinity/` modules: `finding.py`, `sign.py`, `temporal.py`, `sensitivity.py`, `reliability.py`, `holdout.py`, `controls.py`, `calibration.py`, `verification.py`;
  - `research/infinity/engine.py` (holdout cut, `window`, lookback metadata) and `meta.py` (verification survival);
  - `research/amqi_x/knowledge.py` (seven record kinds);
  - backend: workflows `infinity.verify` and `infinity.calibrate`, 9 routes, route policies and security matrix rows, setting `THANOS_INFINITY_VERIFY_STAGE_SECONDS`, two events;
  - tests: `test_infinity_m9_science.py` (25), `test_infinity_m9_verification.py` (14), `test_infinity_m9_api.py` (4);
  - Infinity docs and the recovery set.
- **No migration. No new dependency.** No Android file changed.
- **Ruff:** `ruff check backend ai scripts research` → `All checks passed!`
- **Repository checks:** `module registry ok: 15 modules`; `secret scan clean`.
- **Backend tests** (local, Python 3.13, PostgreSQL 16):

  | Command | Result |
  | --- | --- |
  | `THANOS_TEST_POSTGRES_URL=postgresql+psycopg://thanos@127.0.0.1:55432/wftest pytest -q` (in `backend/`) | `503 passed, 1 skipped, 1 warning in 242.17s (0:04:02)` |

  The skip is the Phase 07 Docker sandbox test. The PostgreSQL M9 test ran (it writes verification records and the holdout register into its own schema).
- **Real-data verification** (Binance BTCUSDT and ETHUSDT H1, 17,543 rows each; holdout from 2024-07-01, 4,416 rows each, budget 12):
  - robust_under_stress: `next_range` equation, `rv20 → next_range`, `absret → next_absret` on both; `dlog_range` on BTC. All are magnitude findings with no direction.
  - supported_not_robust: the negative `logret` direction on both (bid–ask bounce flag; lag-1 sign-reversal t ≈ −8.7); `dlog_range` on ETH (purged CV failed).
  - inconclusive: TE `logret → next_ret` on both. Rejected: TE `logret → next_up` on both.
  - Reproduce of the BTC `dlog_range` verification: `reproduced` (identical `result_hash`).
  - Details: `docs/INFINITY_EXECUTION_STATUS.md`.
- **Calibration** (14 scenarios × 10 seeds): failed at 3,000 rows (power 0.7 on positively autocorrelated noise; 4 of 80 directional false alarms); met at 6,000 (no false alarm) and 10,000 rows (1 of 80 directional, 2 of 20 magnitude false alarms).
- **NOT RUN:**
  - Android Gradle (no Android change);
  - Compose (no Docker daemon);
  - a full Infinity discovery cycle on PostgreSQL;
  - evidence levels above 2 (directive text truncated in §12);
  - CI, which had not finished on this commit at the time of writing.
- **Recovery:** revert the M9 commit. There is no migration. Verification, holdout and calibration records already written stay as ordinary append-only records; the reverted code no longer reads them. With the revert, `run_cycle` no longer cuts at registered holdouts, so do not run cycles on a store whose holdouts must stay untouched.

## CP-022 — THANOS Infinity M10: cross-asset, regime and anomaly question kinds (unreleased)

- Date: 2026-12-10
- Parent: `3466995` (Infinity M9, merged as PR #33). Branch `claude/infinity-m10-1796880103`, draft PR #34.
- **Scope:**
  - new `research/infinity/features.py`: cross-asset features (shared open times, no forward fill, coarser partner refused, overlap ≥ 300), rule-based and HMM regimes, anomaly z-scores and a causally refitted isolation forest; JSON feature specs; `Builder`; `clock_check`, `beyond_own`, `heterogeneity`. It reuses `research/intelligence/crossmarket.py`, `regimes.py` and `research/amqi_x/anomalies.py` without changing them;
  - `engine.py` and `hypothesis.py`: question kinds `cross_asset`, `regime` and `anomaly` (off by default), placebos in the cycle-wide BH family, `run_cycle(cross=…)`;
  - `finding.py` (`feature_spec`, `condition`), `verification.py` (partner loading, clock check, gates `cross_asset_beyond_own` and `regime_specific`, joint holdout), `holdout.py` (`evaluate_joint`), `sensitivity.py` and `temporal.py` (`build=`), `controls.py` and `calibration.py` (8 M10 scenarios);
  - backend: `CycleIn.kinds` and `cross_sources`, workflow inputs and task schema; no new route, no new policy (342 policies);
  - tests: `backend/tests/test_infinity_m10.py` (15);
  - Infinity docs and the recovery set.
- **No migration. No new dependency.** No Android file changed. Candidates are `information_relation` records; old records load unchanged, and an M9 holdout query hashes as before.
- **Ruff:** `ruff check backend ai scripts research` → `All checks passed!`
- **Repository checks:** `module registry ok: 15 modules`; `secret scan clean`.
- **Backend tests** (local, Python 3.13, PostgreSQL 16):

  | Command | Result |
  | --- | --- |
  | `THANOS_TEST_POSTGRES_URL=postgresql+psycopg://thanos@127.0.0.1:55432/wftest pytest -q` (in `backend/`) | `518 passed, 1 skipped, 1 warning in 346.43s (0:05:46)` |

  The skip is the Phase 07 Docker sandbox test. An earlier full run in this session failed one test (`test_api_cycle_runs_in_the_worker_and_is_readable`: the new workflow inputs were required); fixed before this run.
- **Real data** (Binance BTCUSDT and ETHUSDT H1, the CP-021 versions; discovery cut at the 2024-07-01 holdouts, 13,127 research rows each):
  - Cycles: BTC home with ETH as cross source, 12 questions, 252 candidates, 49 statistically interesting, 60 controls, none passed wrongly (83 s). ETH home with BTC, 8 questions (its 4 cross questions were wrongly skipped as "already tested": defect fixed, then rerun: 4 questions, 48 candidates, 12 controls, none passed wrongly).
  - Cross-asset: same-bar correlation 0.84, clock check not flagged. **No cross-asset candidate passed** in either direction: every one failed `beyond_own` (no information beyond the home instrument's own variable) or was rejected.
  - Pre-declared before any holdout read (`declaration.json`, sha256 `0e6be9b3…a8304`): per instrument, the smallest-p cycle-passing cross-asset candidate (none) and regime/anomaly candidate. Both picks were MI `absret → next_absret | regime.vol = high`.
  - Verification: both `supported_not_robust`. Holdout supported (p ≤ 1e-6; excess 0.023 nats BTC, 0.013 ETH), `regime_specific` passed (p 0.01 and 0.02), sensitivity stable (0.83, 0.94), purged CV passed; reliability failed on sample adequacy (about 920 and 1,060 effective rows inside the regime against 1,220 and 1,400 required). Magnitude only; no direction.
  - Holdouts after M10: 3 configurations left on each. Reproduce of the BTC verification: `reproduced`.
- **Calibration** (8 M10 scenarios × 10 seeds): met at 6,000 rows (`regime_planted` power 8 of 10, at the floor; no false positive anywhere; planted lead 10 of 10 with no wrong sign; timestamp leak flagged 10 of 10). At 3,000 rows `regime_planted` (7 of 10) and `anomaly_planted` magnitude (7 of 10) fall below the 0.8 floor; false positives stay 0.
- **NOT RUN:**
  - Android Gradle (no Android change);
  - Compose (no Docker daemon);
  - a full real-data cycle on PostgreSQL (a synthetic cross-asset cycle and verification ran on PostgreSQL 16 in the test);
  - CI, which had not finished on this commit at the time of writing.
- **Recovery:** revert the M10 commits. There is no migration. Records written by M10 cycles stay as append-only `information_relation` records with `relation.feature_spec`; after the revert the verifier ignores those fields and would re-test such a record without its derived feature, and the reverted verifier cannot rebuild their derived features (it reports them as not computable).

## CP-023 — THANOS Infinity M11: Android scientific research command center (unreleased)

- Date: 2026-12-10
- Parent: `2c7c548` (Infinity M10, merged as PR #34). Branch `claude/infinity-m11-1796882839`.
- **Scope.** The Android Infinity command center over the real API: six sections, plus finding (16 sections) and verification pages. Details in `docs/android/INFINITY_ANDROID.md`.
  - `:core:network`: `InfinityApi` and its DTOs; error parsing; `WorkflowApi.run`, `runs(workflow_id)`, `startedAt` and `updatedAt`.
  - `:domain`: models, vocabulary, forms and `InfinityController`.
  - `:data`: mapping, finding sections and `InfinityRemoteRepository`.
  - `:core:design`: Infinity tokens, components and Canvas charts.
  - New `:feature:infinity`: the screens.
  - `:app`: `InfinityViewModel`, the nested `infinity` graph with lifecycle-aware polling, and a Hilt binding. The bottom-bar "chat" slot now opens Infinity, and the chat route is kept. `enableEdgeToEdge()`.
- **Backend fixes.**
  - Verification `controls` now point to `/api/v1/workflow-runs/{id}/{action}`. The M9 path was served by no router. The test now drives pause and resume through those links.
  - Regime-conditional hypotheses include `condition` in their specification, so the levels no longer share an id. A regression test fails without the fix (`KeyError: 'condition'`).
- **Android fix (pre-existing).** 67 Retrofit paths in six APIs had a doubled `api/v1/` prefix. A reflection test now guards every interface.
- **Dependencies.** No runtime dependency. Test-only: Robolectric 4.14.1 and Compose `ui-test-junit4`, plus `ui-test-manifest` as `debugImplementation`.
- **CI.** `android-jvm` adds `:data:test`. `android-assemble` adds `:feature:infinity:testDebugUnitTest`.
- **No migration.** No route or route policy was added or changed.
- **Ruff:** `ruff check backend ai scripts research` gave `All checks passed!`
- **Repository checks:** `module registry ok: 15 modules`; `secret scan clean`. No Infinity or Android file imports or calls trading code.
- **Backend tests** (local, Python 3.13, PostgreSQL 16):

  | Command | Result |
  | --- | --- |
  | `THANOS_TEST_POSTGRES_URL=postgresql+psycopg://thanos@127.0.0.1:55432/wftest pytest -q` (in `backend/`) | `518 passed, 1 skipped, 1 warning in 358.97s (0:05:58)` |

- **Android** (local; Gradle 8.14.3; SDK platform 35, build-tools 35.0.0). The command `gradle :domain:test :core:network:test :data:test :feature:infinity:testDebugUnitTest :app:assembleDebug` gave `BUILD SUCCESSFUL in 1m 28s`, and produced `app-debug.apk`:

  | Module | Tests | Failures |
  | --- | --- | --- |
  | `:domain` | 16 | 0 |
  | `:core:network` | 61 | 0 |
  | `:data` | 6 | 0 |
  | `:feature:infinity` | 15 (Compose UI, Robolectric) | 0 |

  In this sandbox Maven Central returned HTTP 429 for Robolectric artifacts, so dependencies were resolved through Google's Maven Central mirror by an uncommitted init script. The first UI run had 3 failures, fixed before the run above:
  1. two taps landed outside Robolectric's small default viewport;
  2. one text check matched the word "Registered".
- **Fixtures.** Captured from a scratch copy of the M10 store with the FastAPI test client (auth disabled in that script only). No backend code changed for the capture.
- **NOT RUN:**
  - instrumented tests or a walkthrough on a device or emulator;
  - the app against a live backend;
  - Android lint;
  - Docker Compose (no Docker daemon);
  - CI, which had not finished on this commit at the time of writing.
- **Recovery:** revert the M11 commit. There is no migration.
  - The reverted `_controls` returns the old, unserved path again.
  - Hypothesis records written after M11 for regime-conditional relations carry `specification.condition`. The reverted engine ignores it, and the reverted engine computes those ids differently, so a rerun would write new hypothesis records rather than reuse them.

## CP-024 — THANOS Infinity M12: Idea Lab, governed council, provider intelligence (unreleased)

- **Date:** 2026-12-10. **Parent:** `439bb1d` (M11 merge). **Branch:** `claude/infinity-m12-1796887285`.
- **Scope.**
  - Idea Lab (`research/infinity/ideas.py`, `ideabuilder.py`): ideas with versions, interpretation, candidate hypotheses with adversarial review, formalization, and research proposals. A proposal starts `infinity.cycle` only after a human approves it; results still go through the unchanged M9 verifier. An idea is never evidence.
  - Governed council (`research/infinity/agents.py`): 22 roles. Every operation is checked against Phase 14 agent governance before it runs, and each debate is stored as a record. New prohibited operations: `holdout.read`, `approval.override`, `risk.modify`, `code.modify`, `orders.place`, `strategy.promote`, `evidence.upgrade`.
  - Providers: native Anthropic and Gemini adapters beside the OpenAI-compatible one. Model metadata is marked verified, declared or unknown; prices are used only when declared with a source. Discovery, explained routing, a governed executor with cost and call limits (`idea_review_max_provider_calls=12`), six routing modes, and a research benchmark (`ai/benchmarks/research_v1.json`).
  - API: 25 routes (17 under `/api/v1/infinity`, 8 under `/api/v1/ai/intelligence`), every one authenticated and listed in the route policy. `docs/PHASE14_API_SECURITY_MATRIX.md` now totals 367 entries (366 served; 360 authenticated, 6 public, 1 bridge).
  - Android: Idea Lab (ideas, Hypothesis Studio, council debate, proposal with a confirmation before approval) and Providers screens inside the Infinity navigation.
- **No migration.** Records use the existing knowledge store (11 record kinds added to `research/amqi_x/knowledge.py`). **No new dependency.** Providers are called over the existing HTTP client; keys come from settings and environment variables only and are never logged or returned.
- **Ruff:** `ruff check backend ai scripts research` gave `All checks passed!`
- **Repository checks:** `module registry ok: 15 modules`; `secret scan clean`; `present (12 paths)` for the Android structure. The CI bandit command (`bandit -q -r backend/app ai research -ll -b .bandit-baseline.json`) exited 0. Nothing new imports `research.trading`.
- **Backend tests** (local, Python 3.13, PostgreSQL 16):

  | Command | Result |
  | --- | --- |
  | `THANOS_TEST_POSTGRES_URL=postgresql+psycopg://thanos@127.0.0.1:55432/wftest pytest -q` (in `backend/`) | `549 passed, 1 skipped, 1 warning in 364.59s (0:06:04)` |

  The skip is `tests/test_phase07.py:483: docker daemon or sandbox image unavailable`. The new tests are `test_infinity_m12_lab.py` (14), `test_infinity_m12_providers.py` (11) and `test_infinity_m12_api.py` (6).
- **Android** (local; Gradle 8.14.3; SDK platform 35). The command `gradle --offline --rerun-tasks :domain:test :core:network:test :data:test :feature:infinity:testDebugUnitTest :app:assembleDebug` gave `BUILD SUCCESSFUL in 1m 5s`, and produced `app-debug.apk`:

  | Module | Tests | Failures |
  | --- | --- | --- |
  | `:domain` | 32 | 0 |
  | `:core:network` | 70 | 0 |
  | `:data` | 12 | 0 |
  | `:feature:infinity` | 27 (Compose UI, Robolectric) | 0 |

  Dependencies came from Google's Maven Central mirror through an uncommitted init script, as in CP-023.
- **Fixtures.** `android/core/network/src/test/resources/infinity/idealab/*.json` are 19 unedited backend responses. A scratch test drove the M12 API chain with a mocked Anthropic transport and wrote them; it was removed afterwards. They were checked for paths and keys.
- **Providers.** Configured: none. Called live: none. Mocked in tests: Anthropic, Gemini and OpenAI-compatible. No live provider outcome is claimed. The blocker is that no credential is available in this environment.
- **Defects found during the work and fixed before the runs above:**
  - Kotlin DTO redeclarations between `IdeaLabApi.kt` and `InfinityApi.kt`, reported only as an internal compiler error. The duplicates were removed and the rest renamed (`Lab*Dto`).
  - Four fixture assertions assumed data the backend does not produce (candidate count, idea status, an ineligible route candidate, path count). They now match the captured responses.
  - Ambiguous Compose matchers and duplicate dialog labels; confirm buttons now carry distinct text.
  - `test_infinity_m10.py` counted every Infinity route; it now excludes the M12 routes so the M10 assertion keeps its meaning.
- **NOT RUN:**
  - any live provider call (no credential);
  - the app on a device or emulator, or against a live backend;
  - Android lint;
  - Docker Compose (no Docker daemon);
  - CI, which had not finished on this commit at the time of writing.
- **Recovery:** revert the M12 commits. There is no migration. Idea Lab, council and provider records written after M12 stay in the knowledge store as rows of kinds the reverted code does not read; they do not affect earlier record kinds.

## CP-025 — THANOS Infinity M13: compute universe (unreleased)

- **Date:** 2026-12-10. **Parent:** `6d8c5f1` (M12 merge, PR #36). **Branch:** `claude/infinity-m13-1796901849` (draft PR #37).
- **Directive.** The user asked to "start m13". The text of directive §8 was not received, so M13 implements the master plan's definition: "parallel jobs, quotas, isolation".
- **Scope.**
  - `ai/compute`:
    - `isolation.py` and `child.py`: registered `research.*` functions run in `python -I` child processes with `RLIMIT_AS`, `RLIMIT_CPU`, no core files, file-size and open-file caps, a wall limit, a stripped environment, their own session (killed as a group), refused Python sockets, an output cap and an allowlisted result loader;
    - `pool.py`: a parallel pool with a slot and memory budget and deadlines;
    - `quota.py`: per-principal admission for active cycles and CPU seconds in 24 h;
    - `resources.py`: resource requests (GPU refused) and measured host capacity.
  - Infinity: `CycleCompute` and the pure `experiment` step in `research/infinity/engine.py`, and job `infinity.experiment` in `compute_jobs.py`. Isolated cycles merge in question order and write the same findings as serial ones. Failed jobs are listed, the cycle is marked incomplete, and their questions stay open.
  - API:
    - `parallelism` and `isolation` on `POST /infinity/cycles`; 429 `compute_quota_active` or `compute_quota_cpu`; 503 `isolation_unavailable`;
    - Idea Lab approval is admitted by the same quotas;
    - `GET /infinity/compute` (authenticated, `research:read`). `docs/PHASE14_API_SECURITY_MATRIX.md` totals 368 entries (367 served; 361 authenticated, 6 public, 1 bridge), checked against the policy table.
  - Settings: six `THANOS_INFINITY_*` compute variables, commented in `.env.example`.
  - Android: an execution choice and a compute panel in Discovery.
- **No migration.** The quota ledger is the cycle executions' inputs (`principal`, `charge_cpu_s`, `admission`). **No new dependency.** Nothing new imports `research.trading`.
- **Ruff:** `ruff check backend ai scripts research` gave `All checks passed!`
- **Repository checks:**
  - `module registry ok: 15 modules`;
  - `secret scan clean`;
  - `present (12 paths)` for the Android structure;
  - the CI bandit command (`bandit -q -r backend/app ai research -ll -b .bandit-baseline.json`) exited 0. It first flagged `pickle.loads` in `ai/compute/child.py` (B301), where the child loads the job its parent wrote over its own stdin. That line is annotated `# nosec B301` with the reason; it was not added to the baseline. The parent loads child results only through the allowlist.
- **Backend tests** (local, Python 3.13, PostgreSQL 16):

  | Command | Result |
  | --- | --- |
  | `THANOS_TEST_POSTGRES_URL=postgresql+psycopg://thanos@127.0.0.1:55432/wftest pytest -q` (in `backend/`) | `566 passed, 1 skipped, 1 warning in 291.70s (0:04:51)` |

  - The skip is `tests/test_phase07.py:483: docker daemon or sandbox image unavailable`. The warning is Starlette's deprecation notice for its test client.
  - The new file is `test_infinity_m13.py` (17 tests).
  - An earlier full run had 3 failures, all PostgreSQL tests: the local PostgreSQL server had stopped when the session's worker restarted. After a restart the run above passed.
- **Android** (local; Gradle 8.14.3; SDK platform 35). `gradle --offline --rerun-tasks :domain:test :core:network:test :data:test :feature:infinity:testDebugUnitTest :app:assembleDebug` gave `BUILD SUCCESSFUL in 46s` and produced `app-debug.apk`:

  | Module | Tests | Failures |
  | --- | --- | --- |
  | `:domain` | 34 | 0 |
  | `:core:network` | 71 | 0 |
  | `:data` | 13 | 0 |
  | `:feature:infinity` | 28 (Compose UI, Robolectric) | 0 |

  The fixture `core/network/src/test/resources/infinity/compute.json` is an unedited `GET /infinity/compute` response captured from a local backend (auth disabled) after one isolated cycle. It was checked for paths and keys.
- **Isolation probes** (in the tests). Each of these was stopped or refused:
  - memory over the limit, CPU over the limit, wall time over the limit;
  - reading `THANOS_*` from the environment, opening a socket;
  - leaving a grandchild running;
  - a hostile pickle (`os.system`), output over the cap, a crash.
- **Real data.**
  - BTCUSDT H1 `6c553938382664886415` home with ETHUSDT H1 `d7ed9c6d23c83405187d` replication (CP-021 versions).
  - Each run used a fresh SQLite store in which the M9 holdout (start 1719792000, 2024-07-01) was registered first, and both datasets were cut there.
  - Kinds information, dynamics and equation; `max_questions` 4; seed 13. The cycle selected three information questions and one dynamics question.
  - Serial: 25.93 s. Isolated, 4 parallel jobs: 16.01 s (experiment phase 13.58 s, bounded by the sparse-regression job).
  - Results were identical: 73 candidates; 41 statistically interesting, 35 reproduced on ETHUSDT, 25 rejected, 7 inconclusive.
  - Usage: 19.4 CPU s reported, peak RSS 90.6 MB, no failed job.
  - These are descriptive relations; nothing is tradable.
  - A first attempt ran on empty stores created in the working directory, without the holdout; it was discarded and its files deleted.
- **NOT RUN:**
  - kernel-level isolation (namespaces, cgroups, seccomp), which is not built;
  - GPU jobs, which are not supported;
  - the Compose worker (no Docker daemon);
  - the app on a device or emulator, or against a live backend;
  - Android lint.
  - CI on `6772a12`: at the time of writing, `security-scan`, `secret-scan`, `compose-config`, `android-jvm` and `android-assemble` had succeeded, and `backend-tests` was still running.
- **Recovery:** revert the M13 commits. There is no migration. Cycle executions written with the new input fields keep them, and the reverted code ignores them.

## CP-026 — THANOS Infinity M14: cross-disciplinary model templates (unreleased)

- **Date:** 2026-12-10. **Parent:** `74d3dc8` (M13 merge, PR #37). **Branch:** `claude/infinity-m14-1796917361`.
- **Directive.** The user asked to "start m14" in the M13 session, after being told that `AGENTS.md` says a later phase should not start in the session of the one before. The text of directive §9 was not received, so M14 implements the master plan's definition: "physics, control and game-theory models as hypothesis templates".
- **Scope.**
  - `research/infinity/templates.py` (`infinity-templates-1`), nine templates:
    - OU volatility, anomalous diffusion, Omori aftershocks and power-law tails;
    - P and PI feedback;
    - Schelling focal points, Glosten–Milgrom and Kyle lambda.

    Each states its mapping, prediction, baseline, falsification, placebo, required data and limitations. Kyle lambda (signed flow) and Glosten–Milgrom (spreads) are refused on stored bars with the reason.
  - Cycle (`engine.py`, `hypothesis.py`, `meta.py`):
    - the `template` question kind, off by default;
    - placebos as negative controls in the cycle-wide BH family;
    - replication on the other datasets;
    - a `templates` summary of what was offered and refused;
    - meta-research method `template_test`.
  - M9 bridge:
    - `mathlab._design` builds `template` specs;
    - `temporal` purges by the template's lookback;
    - OU volatility and P feedback are `equation` records;
    - PI feedback and the non-linear templates are `model_test` records (a new knowledge kind; no migration), which `finding.from_record` refuses with a stated reason.
  - Calibration: ten `tpl_*` scenarios in `controls.M14_SCENARIOS`, part of `ALL_SCENARIOS`.
  - API:
    - `GET /infinity/templates` (authenticated, `research:read`);
    - `templates` on `POST /infinity/cycles` (at most 9, each once; 422 for an unknown id; 400 without the template kind);
    - the workflow input and task adapter pass it through.

    `docs/PHASE14_API_SECURITY_MATRIX.md` totals 369 entries (368 served; 362 authenticated, 6 public, 1 bridge), checked against the policy table.
  - Android: template kind and picker, a Model templates research tab, template facts on the finding page.
- **No migration. No new dependency.** Nothing new imports `research.trading`.
- **Corrections made during development** (see `DEVELOPMENT_JOURNAL.md`):
  - the OU template's first form passed on iid ranges;
  - the tail test's first form had no power;
  - M9 on the PI equation verified the P term rather than the PI claim. PI is now a `model_test`.
- **Calibration** (10 seeds × 6,000 rows, 99 nulls):

  | Scenario | Result |
  | --- | --- |
  | random walk | 0 false positives for every template |
  | OU volatility | 9/10 |
  | fGn H = 0.7 | 10/10 |
  | Hawkes | 8/10 |
  | P feedback | 10/10 |
  | PI feedback | 10/10 |
  | round levels | 10/10 |
  | Gaussian tails | 0 false positives |
  | Student t(3) | 10/10 |
  | spread | 10/10 |

  A GARCH null fooled none of diffusion, P, PI or focal points, and the placebos passed on no planted series.
- **Ruff:** `ruff check backend ai scripts research` gave `All checks passed!`
- **Repository checks:**
  - `module registry ok: 15 modules`;
  - `secret scan clean`;
  - `android structure present (12 paths)`;
  - the CI bandit command (`bandit -q -r backend/app ai research -ll -b .bandit-baseline.json`) exited 0.
- **Backend tests** (local, Python 3.13, PostgreSQL 16):

  | Command | Result |
  | --- | --- |
  | `THANOS_TEST_POSTGRES_URL=postgresql+psycopg://thanos@127.0.0.1:55432/wftest pytest -q` (in `backend/`) | `589 passed, 1 skipped, 1 warning in 295.04s (0:04:55)` |

  - The skip is the Docker sandbox test (`tests/test_phase07.py`: no daemon). The warning is Starlette's deprecation notice for its test client.

  - The new file is `test_infinity_m14.py` (23 tests). It covers:
    - the registry and its refusals;
    - each planted scenario and its placebo;
    - random-walk and Gaussian nulls;
    - the linear spec round trip and replication;
    - M9 `robust_under_stress` with an evaluated holdout on a P-feedback template equation;
    - `model_test` refused by M9;
    - the cycle's BH family, placebos and refusals;
    - default kinds unchanged;
    - parallel equal to serial;
    - the route's authentication and the policy entry;
    - 422 and 400 refusals;
    - a worker-run template cycle.
- **Android** (local; Gradle 8.14.3; SDK platform 35). `gradle --offline --rerun-tasks :domain:test :core:network:test :data:test :feature:infinity:testDebugUnitTest :app:assembleDebug` gave `BUILD SUCCESSFUL in 36s` and produced `app-debug.apk`:

  | Module | Tests | Failures |
  | --- | --- | --- |
  | `:domain` | 36 | 0 |
  | `:core:network` | 72 | 0 |
  | `:data` | 15 | 0 |
  | `:feature:infinity` | 30 (Compose UI, Robolectric) | 0 |

  Three new fixtures are unedited responses from a local backend, read with an observer token: `templates.json`, `record_model_test.json` and `hypotheses_template.json`.
- **Real data.** Each run used a fresh SQLite store with the holdout registered first. Kind `template`, `max_questions` 12, seed 0, 99 nulls.
  - **BTCUSDT H1 `6c553938382664886415` with ETHUSDT H1 `d7ed9c6d23c83405187d`,** cut at 1719792000 (13,127 rows each). Took 0.98 s wall and 0.87 CPU s.
    - 7 questions and 14 candidates. No placebo passed.
    - OU volatility (φ = 0.49), Omori aftershocks and power-law tails (α ≈ 2.0) were statistically interesting and reproduced on ETHUSDT.
    - Rejected:
      - P feedback (the fitted sign contradicts negative feedback);
      - PI feedback;
      - anomalous diffusion (H = 0.53, then 0.49);
      - focal points (training p = 0.06).
  - **EURUSD M1 `e2a59b6d24136254879b`,** with a holdout on its last 20% (first 13,824 rows used). Took 0.79 s.
    - OU volatility, Omori, power-law tails and P feedback (Kp = 0.017) were statistically interesting. Nothing could be replicated, because there is no second EURUSD dataset.
    - PI, diffusion and focal points were rejected.
  - Reading:
    - the three physics passes are known stylised facts (positive controls);
    - P feedback on one-minute bars is probably bid-ask bounce;
    - nothing is tradable;
    - no holdout was read, and no M9 verification was run on these findings.
- **NOT RUN:**
  - Kyle lambda, and Glosten–Milgrom on real data (no signed flow or spreads);
  - M9 on the real-data template findings;
  - the Compose worker (no Docker daemon);
  - the app on a device or emulator, or against a live backend;
  - Android lint.
- **Recovery:** revert the M14 commits. There is no migration. Any `model_test` records already written stay in the knowledge store; the reverted code's `KINDS` check would refuse only new writes of that kind.

## CP-027 — THANOS Infinity M15: strategy invention with Strategy DNA (unreleased)

- **Date:** 2026-12-10. **Parent:** `e563804` (M14 merge, PR #38). **Branch:** `claude/infinity-m15-1796920689`.
- **Directive.** The user sent "M15" in the M14 session, after being told that `AGENTS.md` says a later phase should not start in the session of the one before, and approved the plan ("bale"). The text of directive §10 was not received, so M15 implements the master plan's definition: "Strategy invention with Strategy DNA, routed through the Phase 11–13 ladders".
- **Scope.**
  - `research/infinity/signal.py` and `research/discovery/strategy.py`: a `finding` condition in the Phase 08 spec, which is a `next_ret` equation evaluated causally with frozen coefficients, centred and without its intercept. It is imported lazily. Existing fingerprints are unchanged: the Phase 13 test rule still fingerprints to `f14d46b7655cf1676c5251ec`, computed on the pre-M15 code.
  - `research/infinity/strategy_dna.py`:
    - the M9 gate (`equation`, `next_ret`, latest verdict `robust_under_stress`), with refusals saved and their reasons;
    - a pre-declared grid of at most 36 trials on the research region only;
    - the trial ledger and the negative-knowledge check;
    - Phase 08 `backtested → validated | rejected → adversarial_survived | adversarial_broken`, with BH over the trials and the effective trial count;
    - the `strategy_dna` knowledge kind (no migration);
    - `package()` builds a Phase 13 package for a survivor and returns it. The backend runtime passes in the contract module, because `research/infinity` must not import `research/trading` (an existing test enforces this).
  - Calibration: four `dna_*` scenarios in `controls.M15_SCENARIOS`, run by `run_m15_scenario`.
  - API and workflow:
    - `POST /infinity/strategies` (research:write, compute, heavy, audited; 404, or 400 `invention_refused` with reasons and the stored refusal);
    - `GET /infinity/strategies`, `GET /infinity/strategies/{dna_id}` and `GET /infinity/strategies/{dna_id}/package` (research:read);
    - workflow `infinity.strategy`, task `infinity.strategy.invent` and event `infinity.strategy.finished`;
    - `build_infinity` receives the discovery runtime's `ResearchStore`.

    `docs/PHASE14_API_SECURITY_MATRIX.md` totals 373 entries (372 served; 366 authenticated, 6 public, 1 bridge; 209 read, 30 compute, 86 write, 48 admin), checked against the policy table.
  - Android: an Invent panel on equation findings and a Strategy DNA research tab.
- **No migration. No new dependency.** Live trading stays hard-disabled. Nothing is promoted, registered for Phase 13, evaluated or traded automatically.
- **Corrections made during development:**
  - a refusal stored before M9 blocked invention afterwards, so idempotency now includes the report and the gate's reasons;
  - a synthetic refusal was labelled `historical`;
  - the first `package()` imported `research.trading.contracts` inside `research/infinity`, which the existing boundary test `test_research_infinity_never_imports_trading` caught in the full suite. The module is now injected; the test was not changed.
- **Calibration** (10 seeds, `seed = 11 + 1000·s`, 8,000 synthetic bars, holdout at 80%, M9 with 49 permutations):

  | Scenario | Required | Result |
  | --- | --- | --- |
  | `dna_planted_edge` (5 bp) | survivor | 10/10; M9 `robust_under_stress` 10/10 |
  | `dna_costly_edge` (50 bp) | no_survivor | 10/10; M9 robust 10/10 |
  | `dna_random_walk` | refused | 10/10; M9 `rejected` 10/10 |
  | `dna_magnitude` (OU volatility) | refused | 10/10; M9 robust 8, `supported_not_robust` 2 |

- **Ruff:** `ruff check backend ai scripts research` gave `All checks passed!`
- **Repository checks:**
  - `module registry ok: 15 modules`;
  - `secret scan clean`;
  - `android structure present (12 paths)`;
  - the CI bandit command (`bandit -q -r backend/app ai research -ll -b .bandit-baseline.json`) exited 0.
- **Backend tests** (local, Python 3.13, PostgreSQL 16):

  | Command | Result |
  | --- | --- |
  | `THANOS_TEST_POSTGRES_URL=postgresql+psycopg://thanos@127.0.0.1:55432/wftest pytest -q` (in `backend/`) | `599 passed, 1 skipped, 1 warning in 316.54s (0:05:16)` |

  - The skip is the Docker sandbox test (`tests/test_phase07.py`: no daemon). The warning is Starlette's deprecation notice for its test client.
  - An earlier full run had 4 failures. One was the import boundary above, fixed. Three were PostgreSQL tests that failed because the local server had stopped (`Connection refused`). They passed after a restart, and the run above includes them.
  - The new file is `test_infinity_m15.py` (10 tests). It covers:
    - the frozen, causal condition (unchanged under truncation) and the Phase 13 rule structure shared by its variants;
    - existing specs unchanged;
    - signal refusals;
    - the gate for every refused kind;
    - the four controls;
    - the Phase 08 ladder stopping at `adversarial_survived`, live promotion refused, lineage, the trial ledger, no holdout read and idempotency;
    - survivor causality in the paper engine;
    - the package returned and Phase 13 `data_rejected` on synthetic data;
    - route authentication and the 373-entry policy;
    - the API refusal (400 with the stored refusal) and a worker-run invention.
- **Android** (local; Gradle 8.14.3; SDK platform 35). `gradle --offline --rerun-tasks :domain:test :core:network:test :data:test :feature:infinity:testDebugUnitTest :app:assembleDebug` gave `BUILD SUCCESSFUL in 1m 22s` and produced `app-debug.apk`:

  | Module | Tests | Failures |
  | --- | --- | --- |
  | `:domain` | 38 | 0 |
  | `:core:network` | 73 | 0 |
  | `:data` | 16 | 0 |
  | `:feature:infinity` | 33 (Compose UI, Robolectric) | 0 |

  Three new fixtures are unedited responses from a local backend: `strategy_refused.json` (400), `strategy_started.json` (202) and `strategies.json` (GET, observer token).
- **Real data.** Each dataset had a fresh run-local SQLite store with its holdout registered first. The cycle was kinds `equation` and `template`, `max_questions` 12, seed 1:
  - BTCUSDT H1 `6c553938382664886415` (cut 1719792000);
  - ETHUSDT H1 `d7ed9c6d23c83405187d` (same cut);
  - EURUSD M1 `e2a59b6d24136254879b` (last 20%).

  The results:
  - 24 equation records in all: 15 with a magnitude target and 9 with `next_ret`.
  - M9 (defaults, 99 permutations) on the 9 `next_ret` findings gave 8 `rejected` (the base test fails on the research region) and 1 `supported_not_robust` (EURUSD P feedback: reliability not passed).
  - The gate refused all 24. **No strategy was invented, no package was built, and nothing was paper-traded.**
  - M9's holdout stage read each registered holdout once per `next_ret` finding (9 accesses). These holdouts were already used in earlier milestones, so they are not untouched.
- **NOT RUN:**
  - invention, the adversarial suite or a Phase 13 evaluation on real data (the gate refused everything);
  - M9 on the real magnitude findings;
  - the Compose worker (no Docker daemon);
  - the app on a device or emulator, or against a live backend;
  - Android lint.
- **Recovery:** revert the M15 commits. There is no migration.
  - `strategy_dna` records already written stay in the knowledge store; the reverted code's `KINDS` check would refuse only new writes.
  - Phase 08 strategy versions registered by an invention stay in `ResearchStore`. Any version whose spec has a `finding` condition would fail validation after the revert.

## CP-028 — THANOS Infinity M16: controlled self-improvement, proposals only (unreleased)

- **Date:** 2026-12-10. **Parent:** `f2a42f2` (CI fixes, PR #40). **Branch:** `claude/infinity-m16-1796933402`.
- **Directive.** The user sent "دواتر" (next) after the CI fixes. They were told that an earlier instruction had excluded M16, that the §6 text was not received, and that `AGENTS.md` advises a new session. They answered "بەڵێ" (yes) and approved the plan ("بەڵێ دەست پێ بکە"). M16 implements the master plan's definition, "Controlled self-improvement of code: proposals, sandbox, regression gate, human approval", as proposals only.
- **Scope.**
  - `research/infinity/improve.py`:
    - proposals of whole-file `create`/`replace` operations (at most 10, 200 kB of diff) against a named base commit, read with `git show` from `THANOS_IMPROVEMENT_SOURCE_PATH`;
    - an allowlist in code: `research/infinity/*.py` outside the protected modules (holdout, verification, controls, calibration, sign, reliability, temporal, sensitivity, strategy_dna, signal, agents, compute_jobs, improve, `__init__`), and new `backend/tests/test_infinity_*.py` files;
    - hard refusals for security, permissions, settings, secrets, trading, MT5, migrations, CI, Docker, `AGENTS.md`, `SECURITY_POLICY`, the sandbox, M16 and its tests. An existing test cannot be modified or deleted;
    - static checks: Phase 07 `review()` plus an `ast` ban on newly added process, network, dynamic-code, filesystem and cross-layer imports and calls;
    - refused proposals recorded with their reasons;
    - the regression gate (`run_gate`) in the Phase 07 workspace and `DockerRunner`: the base and the patched commit each run the Infinity tests (with a pytest plugin in `improve.py` that writes per-test outcomes), a fixed-seed calibration benchmark (five scenarios × five seeds, 3,000 rows, 49 permutations) and ruff. The patched run must lose no test, add no ruff finding and fail no benchmark scenario that passed. Without a runner the gate is `blocked`;
    - `decide`: approval needs a principal other than the proposer (403 `self_approval`), the latest gate `passed` and the same diff hash. It records the version `m16-<proposal>-<sha12>` with `applied_by_system: false`. One decision per proposal;
    - `patch`: the forward or reverse patch, with `applies_to_head` from `git apply --check`.
  - Knowledge kinds `improvement_proposal`, `improvement_evaluation` and `improvement_decision` (no migration).
  - Settings `improvement_source_path` and `improvement_sandbox_image`. Workflow `infinity.improvement`, task `infinity.improvement.evaluate` (not retried), and event `infinity.improvement.finished`.
  - API under `/api/v1/infinity/improvements`:
    - `GET` list and `GET /{id}` (research:read);
    - `POST` propose (research:write, audited; 400 `proposal_refused` with reasons; agent principals refused with 403);
    - `POST /{id}/evaluate` (engineering:run, compute, heavy);
    - `POST /{id}/decision` (engineering:approve, admin, Idempotency-Key; a service token can never hold this permission);
    - `GET /{id}/patch` (research:read, audited).

    `docs/PHASE14_API_SECURITY_MATRIX.md` totals 379 entries (378 served; 372 authenticated, 6 public, 1 bridge; 212 read, 31 compute, 87 write, 49 admin), checked against the policy table.
  - `infrastructure/docker/sandbox-research.Dockerfile`: the gate's image (not built).
  - Android: an Improvements research tab.
- **No migration. No new dependency.** Nothing in the system writes to the source tree; a person applies an approved patch. Live trading stays hard-disabled.
- **Test changes to existing files.** Neither change weakens a check:
  - `test_infinity_m15.py` asserted exactly 373 policy entries; it now asserts at least 373, and `test_infinity_m16.py` asserts the exact 379.
  - `test_infinity_m10.py` subtracts later milestones' routes before checking its exact 342. `/infinity/improvements` was added to that list, as M12–M15 were.
- **Corrections made during development:**
  - knowledge records are keyed `record_id`, not `id`;
  - the API self-approval test now proposes and decides through the API, because the principal id is `user:<id>`;
  - the new event type had to be registered in `ai/workflows/events.py`;
  - at 1,500 rows and three seeds the benchmark's planted-feature scenario failed now and then, so it was enlarged.
- **Ruff:** `ruff check backend ai scripts research` gave `All checks passed!`
- **Repository checks:**
  - `module registry ok: 15 modules`;
  - `secret scan clean`;
  - `android structure present (12 paths)`;
  - the CI bandit command (`bandit -q -r backend/app ai research -ll -b .bandit-baseline.json`) exited 0.
- **Backend tests** (local, Python 3.13, PostgreSQL 16):

  | Command | Result |
  | --- | --- |
  | `THANOS_TEST_POSTGRES_URL=postgresql+psycopg://thanos@127.0.0.1:55432/wftest pytest -q` (in `backend/`) | `649 passed, 1 skipped, 1 warning in 378.20s (0:06:18)` |

  - The skip is the Docker sandbox test (`tests/test_phase07.py`: no daemon). The warning is Starlette's deprecation notice for its test client.
  - An earlier full run gave `1 failed, 648 passed, 1 skipped`. The failure was the M10 route count above, fixed.
  - The new file is `test_infinity_m16.py` (50 tests). It covers:
    - every refused path class, the allowed paths and the recorded refusals;
    - the construct ban, where a legacy import is not blamed;
    - the Phase 07 secret and vacuous-test refusals;
    - plan errors, and diff and reverse-patch round trips with `git apply`;
    - the gate blocked with `DisabledRunner`, with a `DockerRunner` whose binary is missing, and with an unavailable runner;
    - with a scripted runner that executes nothing: pass, a breaking patch, a ruff regression and a benchmark regression;
    - the comparison rules;
    - benchmark reproducibility;
    - the pytest hook on trusted code in a subprocess;
    - self-approval refused, versioned patches, reject and a stale diff;
    - the API with enforced authentication: 401s, the exact 379-entry policy, a full flow through the worker, 428 without an Idempotency-Key, self-approval 403 and the owner's approval 200, and 503 when no source path is configured.
- **Android** (local; Gradle 8.14.3; SDK platform 35). `gradle --offline --rerun-tasks :domain:test :core:network:test :data:test :feature:infinity:testDebugUnitTest :app:assembleDebug` gave `BUILD SUCCESSFUL in 1m 23s` (146 tasks executed) and produced `app-debug.apk`:

  | Module | Tests | Failures |
  | --- | --- | --- |
  | `:domain` | 40 | 0 |
  | `:core:network` | 74 | 0 |
  | `:data` | 17 | 0 |
  | `:feature:infinity` | 35 (Compose UI, Robolectric) | 0 |

  Six new fixtures are unedited responses from a local backend with enforced authentication and no Docker daemon. They include a gate `blocked` with `docker_daemon_unreachable`, a 400 `proposal_refused` and a 409 `gate_not_passed`.
- **NOT RUN:**
  - the real Docker regression gate: the `docker` CLI exists, but the daemon is unreachable, so every gate here was `blocked`. No proposal passed a real gate, was approved or was applied;
  - building `thanos-sandbox-research:0.16`;
  - the app on a device or emulator, or against a backend whose gate passed;
  - Android lint.
- **Recovery:** revert the M16 commit. There is no migration and nothing was applied to the source tree.
  - `improvement_*` records already written stay in the knowledge store; the reverted code's `KINDS` check would refuse only new writes.
  - Sandbox workspaces are removed after each gate. A leftover one under `<engineering_workspace_root>/improvements` can be deleted.

## CP-029 — THANOS Infinity M17: Live Cognition Observatory (unreleased)

- **Date:** 2026-12-10. **Parent:** `e4cf5e0` (M16, PR #41). **Branch:** `claude/infinity-m17-1796936655`.
- **Directive.** After M16 the user asked for an assessment of five capability areas, then wrote "ئەمەوێت ئەوی سانۆس ئەیکات بە لایڤ ببینرێت و چاودێری بکرێت و دەست پێ بکە پلانەکانت" (what THANOS does should be seen and monitored live; start the plans).
  - The user was told that `AGENTS.md` advises a new session; continuing here was the user's decision.
  - M17 is beyond the original master plan. The plan's blocked row for the rest of section 12 lost the number M17, M18 is THANOS on the phone alone (backend in the APK, user request after M17), and M19 (live market data, Dukascopy ticks first) is planned, not started.
- **Scope.**
  - `backend/app/services/observatory.py`:
    - workflow events (`wf_events`), transitions (`wf_transitions`, joined to their execution for the workflow id) and knowledge records (`amqi_records`) as one feed in five lanes;
    - a per-source cursor `(timestamp, id)`, base64url JSON decoded strictly (400 `bad_cursor`), with an exact cursor for each item;
    - rows read only up to `now − 2 s`;
    - each source kept in its database order, merged by a stable sort on time;
    - event payloads redacted (`redact_obj`) and withheld above 4 KB; transition reasons redacted and capped at 200 characters; record payloads never sent;
    - a snapshot with workers (heartbeat age, `alive` within 30 s), runs by status, up to 20 active runs and knowledge in the last hour by lane;
    - `StreamGate`: in-memory limits on open streams.
  - `backend/app/api/v1/observatory.py`: `GET /observatory/snapshot`, `/feed` and `/stream`.
    - Permissions: `research:read`; workflow items and workers only with `workflow:read`, otherwise the source is named `not_permitted`.
    - The stream sends `retry`, `hello`, the backfill, a snapshot, polls each second, a snapshot every 10 s, a heartbeat after 15 s of quiet, and `end` after `THANOS_OBSERVATORY_STREAM_SECONDS`.
    - It resumes from `Last-Event-ID`; beyond the limit it answers 429 `stream_limit`.
  - Settings: `observatory_max_streams` (16), `observatory_streams_per_principal` (2) and `observatory_stream_seconds` (300).
  - Route policy: three `read` entries, 382 in total. `docs/PHASE14_API_SECURITY_MATRIX.md` totals 382 (381 served; 375 authenticated, 6 public, 1 bridge; 215 read, 31 compute, 87 write, 49 admin), checked against the policy table.
  - Android:
    - `ObservatoryApi`, `SseParser` and `ObservatoryStreamClient` (core:network);
    - `ObservatoryController` and models (domain);
    - mapping and `ObservatoryRemoteRepository` (data);
    - `LiveScreen` and `InfinitySection.Live` (feature);
    - `ObservatoryViewModel`, DI and the `infinity/live` route (app).
- **No migration. No new dependency. No write path.** Live trading stays hard-disabled and is shown as such.
- **Test changes to existing files.** Neither change weakens a check:
  - `test_infinity_m16.py` asserted exactly 379 policy entries; it now asserts at least 379, and `test_infinity_m17.py` asserts the exact 382;
  - `test_infinity_m10.py` subtracts later milestones' routes before checking its exact 342, and `/observatory` was added to that list;
  - `test_phase14_api.py`'s `Env` now defaults `observatory_stream_seconds` to 1. The role-matrix sweep opens `GET /observatory/stream` once per role, and with the 300 s default the first full run stalled for over 25 minutes. The sweep still checks every route and role; only the stream's length changed. To allow 1 s, the setting's floor was lowered from 10 to 1.
- **Corrections made during development:**
  - backfill items all carried the head cursor, so a resume from an early item skipped the rest; each item now has its own cursor, and a test resumes from every one;
  - ordering by id strings put `transition:10` before `transition:9`;
  - the route set `cache-control` twice (the middleware already sends `no-store`);
  - on Android, closing the socket on cancellation was mapped to "offline"; the repository now checks for cancellation first.
- **Static checks** (local):
  - `ruff check backend ai scripts research`: `All checks passed!`;
  - `scripts/check_module_registry.py`: `module registry ok: 15 modules`; `scripts/check_secrets.py`: `secret scan clean`; `scripts/check_android_structure.py`: `android structure present (12 paths)`;
  - the CI bandit command (`bandit -q -r backend/app ai research -ll -b .bandit-baseline.json`) exited 0.
- **Backend tests** (local, Python 3.13, PostgreSQL 16):

  | Command | Result |
  | --- | --- |
  | `THANOS_TEST_POSTGRES_URL=postgresql+psycopg://thanos@127.0.0.1:55432/wftest pytest -q` (in `backend/`) | `669 passed, 1 skipped, 1 warning in 371.16s (0:06:11)` |

  - The skip is the Docker sandbox test (no daemon). The warning is Starlette's deprecation notice for its test client.
  - An earlier full run was stopped after more than 25 minutes in the role-matrix sweep (see the `test_phase14_api.py` change above); it produced no result line.
  - The new file is `test_infinity_m17.py` (20 tests): cursor round trips and refusals, a lane for every kind and event, the SSE frame shape, backfill then tail in order without repeats, paging by limit, the settle window, payloads never sent and secrets redacted, the lane filter and a bad lane, missing or withheld sources named rather than faked, a cursor older than a source, worker liveness only on a fresh heartbeat, active runs, `StreamGate` limits, the exact 382-entry policy, 401 without a session, workflow items only with `workflow:read`, a stream's hello, items, snapshot and `end` with resume, 429 `stream_limit` and a 400 bad resume, resume from every backfill item's own cursor, and the feed and snapshot on PostgreSQL.
- **Android** (local; Gradle 8.14.3; SDK platform 35). `gradle --offline --rerun-tasks :domain:test :core:network:test :data:test :feature:infinity:testDebugUnitTest :app:assembleDebug` gave `BUILD SUCCESSFUL in 1m 23s` (146 tasks executed) and produced `app-debug.apk` (12.8 MB):

  | Module | Tests | Failures |
  | --- | --- | --- |
  | `:domain` | 48 | 0 |
  | `:core:network` | 81 | 0 |
  | `:data` | 23 | 0 |
  | `:feature:infinity` | 40 (Compose UI, Robolectric) | 0 |

  Four new fixtures are unedited responses from the real app through a test client: a snapshot, a 13-item feed, a stream (hello, 13 observations, a snapshot and `end`) and a 400 `bad_cursor`. The captured demo run itself ended with `permission_denied: governance: no_policy`, the real behaviour for an undeclared task, kept as it was.
- **NOT RUN:**
  - the Live section on a device or emulator (no KVM here, no phone), against a backend with a running worker;
  - several clients at once against the stream limits, and any load test;
  - Android lint.
- **Recovery:** revert the two M17 commits. There is no migration and nothing is written by the observatory; the three settings fall back to unknown environment variables, which are ignored.

## CP-030 — THANOS Infinity M18: THANOS on the phone alone (unreleased)

- **Date:** 2026-12-11. **Parent:** `56c8c3f` (M17 branch, PR #42, open). **Branch:** `claude/infinity-m18-1796940052`.
- **Directive.**
  - The user wrote "وە من سێرڤەرم هەیە نە کۆمپیوتە ویندۆس هەموشتێکم لە ناو ئەم ئەپەیا دەوێت" (no server and no Windows computer; everything inside the app). Then they wrote "مۆبایل ئۆنلای و بەبێ تێرمۆکسیش بەس ئەپی ئەندرۆید هەموی تیابێت" (mobile only, no Termux, everything in the Android app).
  - Asked to choose, they chose to embed all of THANOS in the APK. They accepted an APK about 50–80 MB larger and that it cannot be run on a phone here.
  - M18 is beyond the original master plan. Live market data moved to M19.
- **Spike** (before any app change):
  - pydantic-core 2.50.5 was cross-compiled for `aarch64-linux-android` with NDK 27.2 against Chaquopy's Python 3.13.16 (cargo with a PyO3 config file);
  - a throwaway Chaquopy APK with every backend package built (44 MB);
  - Chaquopy in an Android library module was checked.
- **Scope.**
  - `backend/app/embedded.py`:
    - `build_settings`: production, enforced auth, SQLite under the app's directory, AES key ring generated once (0600) and never replaced, `sandbox_runtime=disabled`, provider keys only from `PROVIDER_KEYS`;
    - `create_owner` and `has_owner`;
    - `EmbeddedServer`: uvicorn on loopback only, the worker and self-healing as threads; a failed bind is reported as `failed`;
    - `Bridge`: JSON for the app.
  - `ai/compute/isolation.py`: `available()` is false on Android.
  - Android:
    - flavors `remote` (unchanged) and `embedded`;
    - `:embedded` (Chaquopy 17.2.0, `requirements.txt` pinned to the versions tested, sources copied at build time, `ChaquopyBridge`, `KeystoreSecretBox`, `EmbeddedService`, `EmbeddedRuntime`);
    - `:feature:embedded` (controller, vault, setup screen);
    - `RuntimeGate` per flavor;
    - an embedded network config with cleartext to `127.0.0.1` only.
  - `scripts/android/build_pydantic_core_wheel.sh` and `make_wheel.py`: the sdist and the Chaquopy target are both pinned by SHA-256.
  - CI:
    - `android-assemble` builds `assembleRemoteDebug` and runs `:feature:embedded` UI tests too;
    - the new `android-embedded` job builds the wheel and the phone APK, and uploads the `thanos-phone-debug-apk` artifact.
- **No migration.** One new build dependency: the Chaquopy Gradle plugin, which is used only by `:embedded` and therefore by the embedded flavor. On the phone, numpy 1.26.2 and cryptography 42.0.8 (Chaquopy's builds) replace the server's numpy 2 and cryptography 43+; the backend's own pins are unchanged.
- **Static checks** (local): `ruff check backend ai scripts research`: `All checks passed!`; `module registry ok: 15 modules`; `secret scan clean`; `android structure present (12 paths)`; bandit exited 0; `bash -n` on the wheel script.
- **Backend tests** (local, Python 3.13, PostgreSQL 16):

  | Command | Result |
  | --- | --- |
  | `THANOS_TEST_POSTGRES_URL=postgresql+psycopg://thanos@127.0.0.1:55432/wftest pytest -q` (in `backend/`) | `679 passed, 1 skipped, 1 warning in 431.22s (0:07:11)` |
  | `pytest -q tests/test_embedded_m18.py` with the phone's versions (Python 3.12, numpy 1.26.2, cryptography 42.0.8, pydantic-core 2.50.5) | `10 passed in 11.75s` |
  | `pytest -q` (whole suite, SQLite) with the phone's versions, before the M18 code | `1 failed, 658 passed, 11 skipped, 1 warning in 435.68s (0:07:15)` |

  - The skip in the first run is the Docker sandbox test (no daemon).
  - The one failure with the phone's versions is `test_infinity_m13.py::test_failed_jobs_are_reported_and_their_questions_stay_open`. It expects a child process limited to 128 MB to fail, and with numpy 1.26 one fits. The phone has no child processes: isolation now reports itself unavailable there.
  - The new file is `test_embedded_m18.py` (10 tests):
    - production settings;
    - the key ring is created once, is private, and is never replaced (empty and malformed files refused);
    - only allowlisted keys are accepted, blank keys are ignored, and secrets stay out of `repr`;
    - live trading is still refused;
    - loopback only, and isolation is refused on Android;
    - a real start with API, worker and healer, `/health`, 401 without a session, owner creation, login, a snapshot showing a live worker, then stop and the port closed;
    - a restart keeps the owner and refuses a second one;
    - a busy port is reported as `failed`;
    - the bridge's JSON never echoes a key.
- **Wheel script.** `scripts/android/build_pydantic_core_wheel.sh android/build/android-wheels` ran end to end: `Finished release profile in 1m 50s`, producing `pydantic_core-2.50.5-0-cp313-cp313-android_24_arm64_v8a.whl` (2.0 MB).
- **Android** (local; Gradle 8.14.3; SDK platform 35; NDK 27.2). `gradle --rerun-tasks -Pthanos.buildPython=/usr/local/bin/python3.13 :domain:test :core:network:test :data:test :feature:infinity:testDebugUnitTest :feature:embedded:testDebugUnitTest :app:assembleRemoteDebug :app:assembleEmbeddedDebug` gave `BUILD SUCCESSFUL in 1m 23s` (252 tasks executed):

  | Module | Tests | Failures |
  | --- | --- | --- |
  | `:domain` | 48 | 0 |
  | `:core:network` | 81 | 0 |
  | `:data` | 23 | 0 |
  | `:feature:infinity` | 40 (Compose UI, Robolectric) | 0 |
  | `:feature:embedded` | 14 (4 vault, 7 controller, 3 Compose UI under Robolectric) | 0 |

  - `app-remote-debug.apk` is 12.8 MB, the same as before M18.
  - `app-embedded-debug.apk` is 58.9 MB. Checked inside it: `libpython3.13.so`; `pydantic_core/_pydantic_core.so`; numpy, cryptography and the other pinned packages; 266 compiled modules of `app`, `ai`, `research` and `thanos_phone`; and the stdlib extension modules the backend needs (`_sqlite3`, `_ssl`, `_asyncio`, `_socket`, `select`, `resource`, `_zoneinfo`).
  - JVM-only tests with no Android SDK in the environment (as the `android-jvm` CI job runs) still pass with the new modules configured.
- **NOT RUN:**
  - the embedded APK on a phone or an arm64 emulator: no phone here and no KVM. Nothing on the Android side of Python (Chaquopy start, the Keystore box, the foreground service, the setup screen against the real bridge) has run;
  - start time, memory and battery on a phone;
  - the new `android-embedded` CI job, until it runs on GitHub;
  - Android lint.
- **Recovery:** revert the M18 commits. There is no migration. On a phone, uninstalling `ai.thanos.app.phone` removes its database, key ring and sealed provider keys; the `remote` app is a different package and is not affected.

## CP-031 — The phone APK on an emulator, lint, and fixes (unreleased)

- **Date:** 2026-12-11. **Parent:** `99a95ff` (main, M18 merged as PR #43). **Branch:** `claude/phone-fixes-179697175918389`.
- **Directive.** The user asked for the problems and gaps to be fixed. The largest gap after M18 was that the embedded APK had never run on Android.
- **Changed:**
  - `backend/app/main.py`: the module-level `app` is built on first access (module `__getattr__`), not at import. The phone imports `app.main` for `create_app` and was building a second, full backend from empty settings.
  - `backend/app/embedded.py`: `has_owner` and `create_owner` dispose the one-off security store.
  - `scripts/android/build_pydantic_core_wheel.sh` and `make_wheel.py`: an ABI argument (`arm64-v8a` default, `x86_64`), with the pinned SHA-256 of Chaquopy's x86_64 Python target (`77a6a332…bfb6`, checked against Maven Central's SHA-1 `f8989dcf…e30c2e`).
  - `android/embedded` and `android/app`: `-Pthanos.abis` (default `arm64-v8a`).
  - Android lint fixes: KTX `SharedPreferences.edit` in `KeystoreTokenStore` and `PrefsSealedStore`; an always-true `SDK_INT` check in `EmbeddedService`.
  - Docs: `INFINITY_PHONE.md` (emulator build, what has run on Android), `KNOWN_ISSUES.md`, `INFINITY_KNOWN_LIMITATIONS.md`, `CHANGELOG.md`, `DEVELOPMENT_JOURNAL.md`, `NEXT_ACTIONS.md`, `INFINITY_NEXT_ACTIONS.md`.
- **Emulator run** (x86_64, API 30 `default` image, emulator 37.3.10, no KVM: `ANDROID_I_WANT_MY_TCG=yes -accel off`, 3 cores, 4 GB):
  - `scripts/android/build_pydantic_core_wheel.sh android/build/android-wheels x86_64` built `pydantic_core-2.50.5-0-cp313-cp313-android_24_x86_64.whl`.
  - `:app:assembleEmbeddedDebug -Pthanos.abis=x86_64` built a 61.6 MB APK with `lib/x86_64` only; `adb install -r -g` succeeded.
  - First launch (with the double app): Python ran and created the settings, key ring and directories; the extra app logged "no security database". After the fix, the backend listened on 127.0.0.1:8765 about 8 minutes after launch, and 409 s after launch with cleared data. These times are software CPU emulation and say nothing about a phone.
  - Worker log: `worker localhost-…  started in direct mode`.
  - `GET /api/v1/health` through `adb forward tcp:18765 tcp:8765`: `{"status":"ok","service":"thanos-ai","version":"0.14.0",…}`.
  - Setup screen (read with `uiautomator dump`): **Backend: running**, address `127.0.0.1:8765 (this phone only)`; mismatched passwords refused with "The passwords differ"; the owner was created ("Owner emuowner created. Sign in with it.") and the form was replaced by "An owner exists".
  - Login through the API with the intended password answered 401 `invalid_credentials`: the masked field held 19 characters for a 23-character password, because `adb shell input text` dropped characters on the slow emulator. Data were cleared and the backend restarted for a second attempt; the emulator was then stopped from outside the session before it finished.
- **Backend tests** (local, Python 3.13, PostgreSQL 16): `THANOS_TEST_POSTGRES_URL=postgresql+psycopg://thanos@127.0.0.1:55432/wftest pytest -q` (in `backend/`): `679 passed, 1 skipped, 1 warning in 455.62s (0:07:35)`. The skip is the Docker sandbox test. `tests/test_embedded_m18.py`: `10 passed`.
- **Checks:** `ruff check backend ai scripts research` clean; module registry ok (15 modules); secret scan clean; Android structure present; bandit exit 0; `bash -n` on the wheel script ok.
- **Android** (local; Gradle 8.14.3):
  - `:app:lintRemoteDebug :app:lintEmbeddedDebug :embedded:lintDebug :feature:embedded:lintDebug :feature:infinity:lintDebug`: no errors. Remaining warnings are newer dependency versions (not upgraded here) and the missing x86_64 ABI for ChromeOS (arm64 only by design).
  - `:domain:test :core:network:test :data:test :feature:infinity:testDebugUnitTest :feature:embedded:testDebugUnitTest :app:assembleRemoteDebug :app:assembleEmbeddedDebug`: `BUILD SUCCESSFUL in 22s`; domain 48, core:network 81, data 23, feature:infinity 40, feature:embedded 14 tests, 0 failures. `app-embedded-debug.apk` (arm64) 58.9 MB; `app-remote-debug.apk` 13.0 MB.
  - `:app:assembleRemoteRelease`: completes, unsigned (it was NOT RUN offline in Phase 14).
- **NOT RUN:**
  - sign-in in the app, an Infinity cycle, the Live screen, and provider keys through the Keystore, on any Android device;
  - anything on a real phone (no phone here); start time, memory and battery there;
  - an arm64 emulator (no KVM, and arm64 images do not run on an x86_64 host);
  - CI on this branch, until GitHub runs it.
- **Not changed:** the M13 test that expects a 128 MB child process to fail still fails with the phone's numpy 1.26 and passes with the server's numpy 2. The phone has no child processes; the test stays as it is.
- **Recovery:** revert the CP-031 commits. No migration, no data change. `uvicorn app.main:app` and `import app.main` behave as before for servers.

## CP-032 — THANOS Infinity M19: live market data (unreleased)

- **Date:** 2026-12-11. **Parent:** `29e17b7` (main, CP-031 merged as PR #45). **Branch:** `claude/m19-market-data-1796975530`.
- **Directive.** The user made the agent the autonomous engineering director: inspect what exists, close the remaining gaps, and do not ask for approval of routine engineering decisions; no live trading, no fabricated data, phone-compatible. M19 had been planned as live data starting with Dukascopy ticks. The registry's largest data gap was "no bid/ask or tick source".
- **Changed** (three commits):
  - M19a:
    - `research/market_data/dukascopy.py`: hourly tick files (`decode_bi5_ticks`, `tick_path`).
    - `research/quant/providers.py`: `DukascopyTicksProvider` (`dukascopy_ticks`): M1 bid bars, a measured spread per bar, quote-count volume, M1 only, 31 days, 1 s pacing.
    - `research/quant/instruments.py`: tick mappings for XAUUSD, XAGUSD, EURUSD, GBPUSD and USDJPY.
    - `research/quant/quality.py`: the `tick_execution_research` reason, and the tick volume meaning.
  - M19b:
    - `research/quant/feeds.py` (new).
    - `research/quant/acquisition.py`: `register=False` and `segment()`.
    - `research/quant/providers.py`: `followable`, `feed_align_s` and `feed_settle_s`.
    - `research/quant/store.py`: four tables, three of them immutable.
    - Alembic `0010_quant_feeds`.
    - `backend/app/services/quant_runtime.py`: workflow `quant.follow`.
    - `ai/workflows/adapters.py`: task `market_data.follow`.
    - `ai/workflows/events.py`: `quant.feed.snapshot`.
    - `backend/app/api/v1/quant.py`: 7 routes.
    - `backend/app/security/route_policy.py`: 389 entries.
    - `docs/PHASE14_API_SECURITY_MATRIX.md`.
  - M19c:
    - Android Quant Lab section Live: `QuantApi.kt` DTOs, routes and helpers; `QuantLabScreen.kt`; `QuantLabViewModel.kt`; `ThanosApp.kt`.
    - Test resources `core/network/src/test/resources/quant/`.
    - Docs: `docs/QUANT_LAB.md` §1, §7–§10 and §12; `CHANGELOG.md`; `DEVELOPMENT_JOURNAL.md`; `NEXT_ACTIONS.md`; `KNOWN_ISSUES.md`; `docs/MODULE_REGISTRY.md`; `docs/DEVELOPMENT_STATUS.md`; the Infinity master plan, execution status, changelog, next actions and known limitations; `docs/INFINITY_OBSERVATORY.md`; `docs/android/SCREEN_REGISTRY.md`.
- **Real-data run** (2026-12-11, live HTTP client, real clock, SQLite; `FeedService` driven directly):
  - Binance BTCUSDT M1, backfill 0.25 day:
    - Poll 1 at 08:09 UTC: `recorded, up_to_date, snapshot`. 360 bars (open times 02:08–08:07), no gaps, snapshot 0 `accepted` 100.
    - After 150 s, poll 2: `recorded, up_to_date`, 5 bars.
    - A snapshot request: snapshot 1, 365 bars, with parent snapshot 0.
  - Dukascopy EURUSD ticks to M1, backfill 0.25 day:
    - Poll 1: chunk 01:00 had 4 attempts, each `timeout: ConnectTimeout`. The acquisition ended `partial`; the feed answered `retry_later` and its cursor stayed at 01:00.
    - Poll 2: the same acquisition resumed, fetched only that chunk, and completed 6/6. 360 bars (01:00–06:59), no gaps, snapshot `accepted` 100, `spread_sensitive_research` eligible.
    - Measured spread: median 0.00003, maximum 0.00006.
  - Both providers ended `live_tested: true`.
  - The API then served this data (auth disabled, loopback, a copy of the store). `GET /quant/feeds`, `GET /quant/feeds/{id}` and a refused `POST …/snapshot` (409 `nothing_new`) were saved unedited as the Android test resources.
- **Backend tests** (local, Python 3.13, PostgreSQL 16): `THANOS_TEST_POSTGRES_URL=postgresql+psycopg://thanos@127.0.0.1:55432/wftest pytest -q` (in `backend/`): `700 passed, 1 skipped, 1 warning in 493.75s (0:08:13)`. The skip is the Docker sandbox test. `tests/test_quant_m19.py` and `tests/test_quant_m19_feeds.py`: 21 tests, including `0010_quant_feeds` upgrade and downgrade on PostgreSQL 16.
- **Checks:** `ruff check backend ai scripts research` clean; module registry ok (15 modules); secret scan clean; Android structure present; bandit exit 0.
- **Android** (local; Gradle 8.14.3):
  - `:domain:test :core:network:test :data:test :feature:infinity:testDebugUnitTest :feature:embedded:testDebugUnitTest :app:assembleRemoteDebug :app:assembleEmbeddedDebug :app:lintRemoteDebug :app:lintEmbeddedDebug`: `BUILD SUCCESSFUL in 1m 18s`.
    - Tests: domain 48, core:network 84 (3 new), data 23, feature:infinity 40, feature:embedded 14; 0 failures.
    - APKs: `app-embedded-debug.apk` (arm64) 61,093,817 bytes; `app-remote-debug.apk` 13,926,681 bytes.
  - Lint: no errors. The warnings are the same as CP-031 (dependency versions, ChromeOS ABI).
  - `:feature:command:lintDebug :embedded:lintDebug :feature:embedded:lintDebug :feature:infinity:lintDebug`: no errors; `feature:command` has no issues.
- **NOT RUN:**
  - a feed on a phone or an emulator;
  - a feed for longer than two polls;
  - a feed through the Phase 10 worker against the real network (the worker path ran in tests with a mocked transport);
  - CI on this branch, until GitHub runs it.
- **Recovery:** revert the three M19 commits.
  - `0010_quant_feeds` has been applied only to test databases. If a deployment applied it, `alembic downgrade 0009_security` drops the four feed tables and their rows.
  - Snapshot datasets stay in the dataset store, with their provenance.
  - No other table changes.

## CP-033 — THANOS Infinity M20: universal data engine I and forward validation (unreleased)

- **Date:** 2026-12-11. **Parent:** `7b355b6` (main, CP-032 merged as PR #46). **Branch:** `claude/m20-forward-holdouts-1796978364`.
- **Directive.** The user asked, in Sorani, for thirteen capabilities, from a universal market data engine to a production release APK, plus a search of GitHub sources to make them simpler. The user approved the plan M20–M26: the agent makes the signing key, and the APK goes to the user only. M20 is the first milestone. GitHub libraries (nolds, ruptures and changepy, BOCPD ports, PySR) are algorithm references only; none is a dependency.
- **Changed:**
  - `research/quant/feeds.py`:
    - extension feeds (`extends`, `until`), checking the base on provider, instrument, timeframe, price side and provider symbol;
    - 31-day history segments; `reached_until`;
    - an exact-prefix check on every snapshot (`snapshot_prefix_broken`);
    - `base` in the detail.
  - `research/quant/store.py`: `extends` and `until` columns, and `add_missing_columns`, an additive SQLite upgrade. Alembic `0011_feed_extends`.
  - `research/discovery/bars.py` and `datasets.py`: optional `buy_volume`. The hash changes only when it is present; `slice` and `resample` carry it.
  - `research/quant/providers.py`, `instruments.py`, `acquisition.py`, `quality.py`:
    - Binance taker-buy volume (`taker_buy_volume`);
    - Dukascopy `feed_align_s` and `feed_settle_s`;
    - the merge;
    - `Q.buy_volume_out_of_range`, `Q.buy_volume_unobserved` and `order_flow_research`.
  - `research/quant/engine.py` (new): `MarketDataEngine.catalogue` and `resolve`.
  - `research/infinity/holdout.py`: `retire()` and the status `retired`; refusals named `holdout_<status>`.
  - `research/infinity/verification.py`:
    - research rows cut at the named holdout as well;
    - `not_run_earlier_holdout_active`; later holdouts bound the test rows;
    - the version-prefix check uses the columns the candidate's version carried;
    - the integrity reason names its cause;
    - `version_substitution` in the evidence.
  - `backend/app/api/v1/quant.py` (`FeedIn.extends` and `until`; a bounded feed runs once with no schedule; `GET /quant/catalogue`, `GET /quant/resolve`) and `infinity.py` (`POST /infinity/holdouts/{id}/retire`). `route_policy.py`: 392 entries.
  - Tests: `backend/tests/test_infinity_m20.py` (new, 13 tests). Counts updated in `test_migrations.py`, `test_phase14_postgres.py`, `test_quant_m19_feeds.py` and `test_infinity_m10.py`; the M10 test now excludes M20's three routes from its count of earlier routes.
  - Android:
    - `QuantApi.kt`: feed base, catalogue and resolve DTOs, routes and helpers;
    - `QuantLabScreen.kt`: the Extends and Until fields, the catalogue and the resolve form;
    - `QuantLabViewModel.kt` and `ThanosApp.kt`;
    - `QuantCatalogueTest.kt` and seven `quant/m20_*.json` resources.
  - Docs:
    - `docs/QUANT_LAB.md` §13 and `docs/INFINITY_VALIDATION_STANDARD.md`;
    - `docs/PHASE14_API_SECURITY_MATRIX.md` and `docs/MODULE_REGISTRY.md`;
    - the Infinity master plan, execution status, changelog, next actions and known limitations;
    - `docs/android/SCREEN_REGISTRY.md`;
    - `CHANGELOG.md`, `DEVELOPMENT_JOURNAL.md`, `NEXT_ACTIONS.md` and `KNOWN_ISSUES.md`.
- **Real-data run** (2026-12-11, live HTTP client, real clock, SQLite; on a copy `m20real` of the CP-021 evidence folder; the CP-021 files are unchanged):
  1. **Extend.**
     - `binance_btcusdt_h1@6c553938382664886415` was extended until 2026-12-01 00:00 UTC to `@4ae0df5a69d75452c9b7`: 16,776 new bars (2025-01-01 00:00 to 2026-11-30 23:00), 34,319 in all. The base rows are identical, no bar is missing in the new part, and taker-buy volume is observed on 100% of new bars. 37 s.
     - ETH was extended the same way to `binance_ethusdt_h1@05d5bae0d3cb50816d6f`, in 36 s.
     - Both are `accepted_with_warnings`, with provenance `extends`.
  2. **Retire.** The CP-021 holdouts `kr_49c3a8e1…` (BTC) and `kr_14d92254…` (ETH) were each read by 8 configurations. Both were retired with the recorded reason.
  3. **Register** forward holdouts from 2025-01-01 (16,776 rows each, budget 20): BTC `kr_2437a19e…`, ETH `kr_599b3de0…`.
  4. **Pre-declare** every CP-021 candidate (16), with no selection, at 11:49:12 UTC. The file `m20_predeclared.json` has sha256 `ed70ad41…984998c`, checked again before pass 2.
  5. **Verify, pass 1.** All 16 were `rejected`: "data integrity failed: gaps". The holdout supported all 16.
     - The cause was a verifier bug: the extension's taker-buy column (NaN on the base rows) changed the prefix hash.
     - It was fixed and covered by a regression test.
  6. **Verify, pass 2.** The identical configurations were re-run. Each holdout result was served from its record (`repeat_served_from_record`), and distinct configurations stayed at 8 per holdout. Every holdout result was `supported`, p ≤ 4e-6.
     - **`robust_under_stress` (7), unchanged from CP-021:**
       - BTC `dlog_range` equation (holdout R² 0.218), MI `absret→next_absret` (0.027 nats), MI `rv20→next_range` (0.127 nats), `next_range = absret + rv20` (R² 0.261);
       - ETH MI `absret→next_absret` (0.021 nats), MI `rv20→next_range` (0.131 nats), `next_range = absret + rv20` (R² 0.240).
     - **`supported_not_robust` (5), unchanged:**
       - BTC and ETH MI `logret→next_ret` and `logret→next_up`: the bid–ask bounce flag, negative lag-1;
       - ETH `dlog_range` equation: purged CV.
     - **`rejected_directional` (3):** BTC and ETH TE `logret→next_ret` (CP-021 `inconclusive`), and BTC TE `logret→next_up` (CP-021 `rejected`). The dependence is in magnitude only; the signed association was not established.
     - **`rejected` (1):** ETH TE `logret→next_up`. The base test fails on the research region.
     - Reproduction of the first report: `reproduced`.
  7. **EURUSD M1.** `dukascopy_eurusd_m1@e2a59b6d24136254879b` was extended through `dukascopy` candles until 2024-03-23 to `@46db180e7f93ca2532f5`.
     - Poll 1: a real `retry_later`. Poll 2 recorded the range.
     - 10,080 new bars, 27,360 in all, base rows identical, `accepted_with_warnings`.
     - The M14 P-feedback equation was not verified on it. That needs the template verifier planned for M22.
  8. **API capture** for the Android fixtures (auth disabled, loopback, real Binance):
     - a one-week BTC H1 base (168 bars) was extended by a bounded feed through the worker to 720 bars, with no schedule created;
     - an ETH extension of that base was refused with `extension_mismatch`;
     - the catalogue and three resolve bodies were saved unedited.
- **Backend tests** (local, Python 3.13, PostgreSQL 16): `THANOS_TEST_POSTGRES_URL=postgresql+psycopg://thanos@127.0.0.1:55432/wftest pytest -q` (in `backend/`): `713 passed, 1 skipped, 1 warning in 530.16s (0:08:50)`
  - The first full run (before the last two fixes) had 6 failures in the M14 and M15 tests: a holdout on another dataset with the same start was counted as "later" and bounded the test rows to zero. Fixed (strictly later only), and those files pass.
- **Checks:** `ruff check backend ai scripts research` clean; module registry ok (15 modules); secret scan clean; Android structure present; bandit exit 0.
- **Android** (local; Gradle 8.14.3, offline):
  - Tests: domain 48, core:network 88 (4 new), data 23, feature:infinity 40, feature:embedded 14; 0 failures.
  - `:app:assembleRemoteDebug :app:assembleEmbeddedDebug`: `app-embedded-debug.apk` 61,114,477 bytes, `app-remote-debug.apk` 13,955,186 bytes.
  - `:app:lintRemoteDebug :app:lintEmbeddedDebug :feature:command:lintDebug`: 0 errors. The app has 11 warnings, the same kinds as CP-031 (dependency versions, ChromeOS ABI); `feature:command` has no issues.
- **NOT RUN:**
  - an extension feed on a phone;
  - `0011_feed_extends` on a deployment (it ran on the local PostgreSQL 16 in tests: upgrade, downgrade to `0010_quant_feeds`, upgrade).
- **CI** on `166c714` (PR #47): all seven checks passed: `backend-tests`, `android-jvm`, `android-assemble`, `android-embedded`, `secret-scan`, `security-scan` and `compose-config`. The user squash-merged PR #47 into main as `78c4060`.
- **Recovery:** revert the M20 commit.
  - `0011_feed_extends` has been applied only to test databases. If a deployment applied it, `alembic downgrade 0010_quant_feeds` drops the two columns.
  - SQLite databases keep the two added nullable columns, which M19 code ignores.
  - Retirement records are immutable knowledge records. A reverted build reads a retired holdout as invalidated, which is stricter.

## CP-034 — THANOS Infinity M21: market physics (unreleased)

- **Date:** 2026-12-11. **Parent:** `78c4060` (main; M20, CP-033, squash-merged as PR #47). **Branch:** `claude/m21-market-physics-179700660320631`, cut from `origin/main` because the M20 branch was squash-merged and is not an ancestor of main.
- **Directive.** The second milestone of the approved plan for the thirteen-item request: market physics (chaos, fractal, entropy, nonlinearity). nolds (MIT) and statsmodels' `bds` (BSD-3) were algorithm references only. No code was copied and no dependency was added.
- **Changed:**
  - `research/infinity/physics.py` (new, `infinity-physics-1`, numpy only):
    - surrogates: `shuffle`, `phase_randomised`, `iaaft`;
    - `dfa`, `mfdfa`, `permutation_entropy`, `sample_entropy`, `bds`, `lyapunov` (Rosenstein), `correlation_dimension` (Grassberger–Procaccia, Theiler window) and `saturation`, `time_reversal`;
    - `check_ties`, which refuses series with more than 1% exactly-zero returns;
    - `CLAIMS` and `split_test` for the templates, and `profile` for the route.
  - `research/infinity/templates.py` (`infinity-templates-2`):
    - four physics templates: `physics.multifractality` (at least 10,000 bars), `physics.nonlinear_dependence`, `physics.entropy_deficit` and `physics.low_dim_chaos` (at least 1,500 each);
    - a per-template `min_rows`;
    - IAAFT placebos.
  - `research/infinity/engine.py`: the template statistic reads `value_train`.
  - `research/infinity/controls.py`: generators and M14 scenarios `tpl_cascade`, `tpl_garch`, `tpl_logistic`, `tpl_henon` and `tpl_ar1_gauss` (quiet); a scenario may set its own length. The Student-t GARCH generator is `_garch_t5`, so the M9 `garch` scenario keeps its own `_garch`.
  - `backend/app/api/v1/infinity.py`: `POST /infinity/physics/profile`, which reads the research rows before the earliest active holdout only. `route_policy.py`: 393 entries (`research:read`, compute, heavy, audited). The security matrix was updated.
  - Tests:
    - `backend/tests/test_infinity_m21.py` (new, 15 tests): known systems, null size, power over ten seeds, the flat-bar refusal, a physics cycle, holdout isolation of the profile, and the route policy.
    - `test_infinity_m14.py`: 13 templates, the new refusals, and the cycle counts. Its "online" check now matches the whole word, because "nonlinear" contains "online".
    - `test_infinity_m10.py` and `test_infinity_m20.py`: route counts independent of the M21 route.
  - Android: `InfinityApi.kt` (profile request and response DTOs, `physicsProfile`), `PhysicsProfileTest.kt` (3 tests) and three unedited `infinity/physics/m21_*.json` bodies.
  - Docs:
    - `docs/INFINITY_TEMPLATES.md` (the M21 section with calibration and real data);
    - the Infinity master plan, execution status, changelog, next actions and known limitations;
    - `docs/MODULE_REGISTRY.md`, `docs/DEVELOPMENT_STATUS.md` and `docs/PHASE14_API_SECURITY_MATRIX.md`;
    - `CHANGELOG.md`, `DEVELOPMENT_JOURNAL.md`, `NEXT_ACTIONS.md` and `KNOWN_ISSUES.md`.
- **Known-system checks:**
  - logistic map λ₁ 0.6933 (ln 2 = 0.6931); Hénon λ₁ 0.408 and D2 1.25, saturated;
  - white noise: DFA α 0.512, PE 0.9994, sample entropy 2.19, MF-DFA width 0.034, D2 not saturated;
  - a random walk: DFA 1.488;
  - BDS: about −0.6 and 0.3 on noise, about 16 on ARCH(1);
  - IAAFT null size: 6 or fewer rejections in 40 AR(1) series.
- **Calibration** (ten seeds, 39 surrogates per null, alpha 0.05; `INFINITY_TEMPLATES.md`):
  - cascade multifractality 8 of 10 at 20,000 bars;
  - GARCH BDS, logistic entropy deficit and Hénon chaos 10 of 10 each;
  - AR(1) at 20,000 bars and a random walk: 0 false positives on every template.
- **Real-data run** (2026-12-11, SQLite, on a copy `m21real` of the CP-033 folder; research rows only, BTC and ETH cut at 1735689600, 17,543 rows each; seed 21):
  - **Pass 1** gave EURUSD M1 an MF-DFA width of 4.2 and no D2. The cause was 31.1% exactly-zero returns (longest run 2,880 bars) from 5,760 zero-volume weekend filler bars. The flat-bar refusal was added, and the run was repeated in a fresh copy. Pass 1 is kept as `m21real_pass1`.
  - **Pass 2, BTCUSDT H1** (replicated on ETH; 15.4 s):
    - multifractality: statistically interesting and reproduced. Width 0.199 against a shuffled median 0.088 (training) and 0.216 against 0.073 (test), p = 1e-6.
    - nonlinear dependence: statistically interesting and reproduced. BDS 11.87 against 0.74, and 9.70 against 0.87.
    - entropy deficit: rejected (p 0.775 and 0.275).
    - low-dimensional chaos: rejected. D2 does not saturate (change 1.13 and 1.27 over m = 4..6), so no surrogates were run.
    - 4 placebos tested, none passed.
  - **Pass 2, ETHUSDT H1:** multifractality (p 4.2e-6) and nonlinear dependence statistically interesting and reproduced on BTC; entropy deficit and chaos rejected; 0 of 4 placebos passed.
  - **Pass 2, EURUSD M1:** all four templates refused for the flat bars; no question was run.
  - **Profiles** (19 surrogates):
    - BTC: MF-DFA width 0.209 against 0.073, BDS 7.59, time reversal 0.20, sample entropy 1.74 against 1.94, D2(6) 4.93 against 5.18 but not saturated;
    - ETH similar; EURUSD marked unreliable.
  - **Reading.** Multifractality and nonlinear dependence are known stylised facts of returns: positive controls, not discoveries. These records are evidence level 2. They have not been verified on the forward holdout, which needs the M22 template verifier.
  - **API capture** (auth disabled, loopback): BTC with a forward holdout registered from 2025-01-01, EURUSD M1, and a 422 for 5 surrogates. The bodies were saved unedited, with NaN as null.
- **Backend tests** (local, Python 3.13, PostgreSQL 16): `THANOS_TEST_POSTGRES_URL=postgresql+psycopg://thanos@127.0.0.1:55432/wftest pytest -q` (in `backend/`): `731 passed, 1 skipped, 1 warning in 654.26s (0:10:54)`. The skip is the Docker sandbox test (no daemon). 15 tests are new (`test_infinity_m21.py`).
  - The first full run gave `1 failed, 730 passed, 1 skipped`. `test_infinity_m9_science.py::test_volatility_clustering_is_magnitude_only_never_a_direction` failed because the new GARCH generator was also named `_garch` and replaced the M9 generator, so `generate("garch")` changed. It was renamed `_garch_t5` (`ruff --select F811` is clean), and the second full run above passed. The M21 calibration was unaffected: `tpl_garch` always used the new generator.
- **Checks:** `ruff check backend ai scripts research` clean; module registry ok (15 modules); secret scan clean; Android structure present; bandit exit 0; `git diff --check` clean.
- **Android** (local; Gradle 8.14.3, offline):
  - Tests: domain 48, core:network 91 (3 new), data 23, feature:infinity 40, feature:embedded 14; 0 failures.
  - `:app:assembleRemoteDebug :app:assembleEmbeddedDebug`: `app-embedded-debug.apk` 61,140,352 bytes, `app-remote-debug.apk` 13,970,628 bytes.
  - `:app:lintRemoteDebug :app:lintEmbeddedDebug :feature:command:lintDebug`: 0 errors. The app has the same 11 warnings as CP-033; `feature:command` has none.
- **NOT RUN:**
  - the profile or a physics cycle on a phone;
  - forward-holdout verification of the physics records (done later in CP-035).
- **CI:** draft PR #48 from this branch; all 7 checks passed on `f53e0aa`.
- **Recovery:** revert the M21 commit. There is no migration. Physics records in a knowledge store stay as immutable records, and a reverted build lists them but cannot re-run them.

## CP-035 — THANOS Infinity M22: symbolic regression and law validation (unreleased)

- **Date:** 2026-12-11. **Parent:** `f53e0aa` (M21, CP-034). **Branch:** `claude/m21-market-physics-179700660320631`, committed on top of M21 while PR #48 is open.
- **Directive.** The third milestone of the approved plan for the thirteen-item request: symbolic regression and mathematical validation of laws. PySR and SymbolicRegression.jl (Apache-2.0) were algorithm references only. No code was copied and no dependency was added.
- **Changed:**
  - `research/infinity/mathlab.py` (`infinity-gp-2`):
    - `pareto_front`, `select_by_score` (PySR score on the validation split, 1.5× tolerance), `refine_constants` (Levenberg–Marquardt with the linear scaling refitted, training split only), `_mse`;
    - operators `exp` (dimensionless argument, clipped at e^50), `square`, `abs`;
    - `MIN_RELATIVE_GAIN` = 1e-6 for front members and refinements;
    - `discover` with GP records `pareto_front`, `refinement` and `selection`.
  - `research/infinity/template_verify.py` (new, `infinity-template-verify-1`):
    - stages integrity, reproduction, placebo, holdout in M9's step protocol, and `holdout_test` per template family;
    - verdicts `out_of_sample_supported`, `rejected`, `inconclusive`; refusals for linear templates, placebos and results that are not interesting;
    - reports, `validation_evidence`, the meta-research method `template_test`, and `reproduce`. A served holdout query hashes as the original evaluation.
  - `backend/app/services/infinity_runtime.py`: `template_verifier`, `verifier_for` and `verifier_of_run`; `verify_step` dispatches on the record.
  - `backend/app/api/v1/infinity.py`:
    - `POST /infinity/verifications` accepts `model_test`;
    - the list takes the union of verdicts and adds `method`, `template_stages` and `template_verdicts`;
    - the detail and reproduce routes dispatch by run and by report method.
    - No new route: 393 policy entries, and the security matrix is unchanged.
  - `research/infinity/finding.py` and `strategy_dna.py`: messages name the M22 verifier; the M15 gate still refuses `model_test` records.
  - Tests: `backend/tests/test_infinity_m22.py` (new, 14 tests).
    - GP-2: the operators and dimension rules, the front with a noise-size gain, the score, a refined exponent, a non-identifiable constant refused (seed 6 is accepted without the threshold), and a planted square law.
    - The verifier: a persistent fGn supported on its holdout (one stage per call, reproduction with no budget spent), a flipped H rejected, no holdout, a substituted dataset, an earlier holdout, the refusals, the holdout-test edge cases, and the API through the worker.
  - Android:
    - `InfinityApi.kt`: `method` on rows, progress and payloads; `template_stages` and `template_verdicts`; template evidence fields.
    - `InfinityVocabulary.kt`: `out_of_sample_supported` (Info tone) and `verificationMethod`.
    - `InfinityMapping.kt`, `FindingSections.kt`, `InfinityModels.kt`, `EvidenceScreen.kt`: template rows with their own stages; a Template test section; the Pareto front facts and chart; `templateVerifiable`.
    - Tests: `TemplateVerificationDtoTest.kt` (3) and `TemplateVerificationMappingTest.kt` (5), on four unedited `infinity/m22/*.json` bodies.
  - Docs:
    - `docs/INFINITY_TEMPLATES.md` ("M22") and `INFINITY_DISCOVERY_ENGINE.md` ("GP-2");
    - `INFINITY_VALIDATION_STANDARD.md`, `INFINITY_ARCHITECTURE.md`, and the Infinity master plan, execution status, changelog, next actions and known limitations;
    - `docs/android/INFINITY_ANDROID.md`, `docs/MODULE_REGISTRY.md` and `docs/DEVELOPMENT_STATUS.md`;
    - `CHANGELOG.md`, `DEVELOPMENT_JOURNAL.md`, `NEXT_ACTIONS.md` and `KNOWN_ISSUES.md`.
- **Real-data run** (2026-12-11, SQLite, on a copy `m22real` of the CP-034 folder):
  - **Pre-declared** in `m22_predeclared.json` before any holdout was read: the four statistically interesting M21 records (BTC and ETH H1, multifractality and nonlinear dependence), the verifier version and the configuration (seed 22). The rule: each is verified once and every verdict is reported.
  - **All four `out_of_sample_supported`** on the CP-033 forward holdouts (16,776 rows, 2025-01-01 to 2026-12-01). Every stage passed.
    - BTC multifractality: holdout width 0.172 against a shuffled median 0.061 (z 7.7).
    - BTC BDS: 11.29 against an IAAFT median 0.57 (z 22.0).
    - ETH BDS: 11.21 (z 18.1).
    - ETH multifractality: 0.199 against 0.058 (z 8.6).
    - Every p is 1e-6: no surrogate reached the value, and `null_p` floors its Gaussian-tail refinement at 1e-6.
  - **Reproduction** of the first report: `reproduced`, the same result hash, no budget spent. Each holdout now has 10 of 20 configurations used.
  - **Reading.** These are known stylised facts, so they are positive controls for the templates and the verifier, not discoveries.
  - **GP-2** (fresh store through the API, BTC research rows before 2025-01-01, seed 22, 20 s per GP question):
    - `next_range = 0.00252 + 0.530·(rv20 + absret)`: front complexities 1, 2, 3, 4 and 8, c = 3 selected; test R² 0.234; pipeline-null p 1e-6. This is the structure GP found in CP-021.
    - `next_absret = 0.00133 + 0.222·(absret + rv20)`: test R² 0.091, p 1e-6.
    - `next_ret`: rejected (p 0.85).
  - **Bug found and fixed.** In the first GP-2 run the `next_ret` front held `(c − logret)`. Levenberg–Marquardt moved the non-identifiable constant c from −0.502 to −1988.9 for a training-MSE gain of 3e-19, and the score selected that member. `MIN_RELATIVE_GAIN` was added with a test, and the capture was repeated. The first capture is kept as `m22fixtures_pre_fix`.
  - **API capture** (auth disabled, loopback, fresh store with forward holdouts on BTC and ETH): the BTC multifractality record verified through `POST /infinity/verifications` and the worker (`out_of_sample_supported`, grade `out_of_sample_validated`), the list, the record, and the GP-2 `next_range` record. Bodies saved unedited.
- **Backend tests** (local, Python 3.13, PostgreSQL 16): `THANOS_TEST_POSTGRES_URL=postgresql+psycopg://thanos@127.0.0.1:55432/wftest pytest -q` (in `backend/`): `745 passed, 1 skipped, 1 warning in 440.15s (0:07:20)`. The skip is the Docker sandbox test (no daemon). 14 tests are new (`test_infinity_m22.py`).
- **Checks:** `ruff check backend ai scripts research` clean; module registry ok (15 modules); secret scan clean; Android structure present; bandit exit 0; `git diff --check` clean.
- **Android** (local; Gradle 8.14.3, offline):
  - Tests: domain 48, core:network 94 (3 new), data 28 (5 new), feature:infinity 40, feature:embedded 14; 0 failures.
  - `:app:assembleRemoteDebug :app:assembleEmbeddedDebug`: `app-embedded-debug.apk` 61,171,186 bytes, `app-remote-debug.apk` 13,973,743 bytes.
  - `:app:lintRemoteDebug :app:lintEmbeddedDebug :feature:command:lintDebug`: 0 errors. The app has the same 11 warnings as CP-034; `feature:command` has none.
- **NOT RUN:**
  - a template verification or a GP-2 cycle on a phone;
  - the scaling, events, tail, levels and spread holdout tests on real data;
- **CI:** PR #48; all 7 checks passed on `29b60b8`.
- **Recovery:** revert the M22 commit. There is no migration. Template verification reports and stage records stay as immutable records; a reverted build lists them but cannot reproduce them. The holdout accesses stay counted.

## CP-036 — THANOS Infinity M23: liquidity, order flow and regimes (unreleased)

- **Date:** 2026-12-11. **Parent:** `29b60b8` (M22, CP-035). **Branch:** `claude/m21-market-physics-179700660320631`, committed on top of M22 while PR #48 is open.
- **Directive.** The fourth milestone of the approved plan for the thirteen-item request: liquidity intelligence, order flow and regime detection. ruptures (BSD-2), changepy (MIT) and Adams & MacKay's BOCPD were algorithm references only. No code was copied and no dependency was added; everything is numpy.
- **Changed:**
  - `research/quant/microstructure.py` (new, `microstructure-1`):
    - signed flow from the M20 taker-buy volume, `volume_kind`, and `bvc_buy_fraction` (bulk-volume classification, labelled as an estimate);
    - `ols_hac` (Newey–West errors) and `kyle_lambda`;
    - `amihud`, `roll_spread`, `corwin_schultz`, and `spread_validation` against the measured Dukascopy spread;
    - `vpin` (Easley, López de Prado and O'Hara 2012), 50 buckets a day;
    - `analyze`, which states what each bar type allows and refuses the rest with a reason.
  - `research/intelligence/regimes.py` (`9.3`):
    - `pelt` (exact pruning; costs `mean` and `meanvar`) and `segment_gain`;
    - `bocpd` (Normal-Inverse-Gamma prior, Student-t predictive). It is causal and records the bar each change was detected at;
    - `timeline`: six lanes, each marked causal or retrospective (trend, volatility, filtered HMM, PELT volatility, PELT drift, BOCPD). At most 20,000 bars.
  - `research/infinity/templates.py` (`infinity-templates-3`):
    - `game_theory.kyle_lambda` is testable on bars with taker flow (family `flow`);
    - new `statistics.drift_regimes` (family `breaks`);
    - every template has a `question_kind`.
  - `research/infinity/template_verify.py`: holdout tests for the flow and breaks families, with the research coefficients fixed.
  - `research/infinity/engine.py`, `hypothesis.py`: the `structural_break` question kind (cost 30).
  - `research/infinity/controls.py`: calibration scenarios `tpl_kyle`, `tpl_flow_independent`, `tpl_drift_regimes`, `tpl_garch_drift` and `tpl_ar1_drift`.
  - `backend/app/services/holdout_view.py` (new): `research_rows` cuts any request at the first active holdout of the dataset.
  - API:
    - `POST /quant/microstructure` and `POST /intelligence/regimes/timeline` are compute routes that need authentication. They read research rows only. An omitted `start` reads the latest rows the cap allows.
    - `POST /infinity/cycles` accepts `structural_break`.
    - `infinity_runtime.check_templates` refuses a template whose kind the request did not choose.
  - `backend/app/security/route_policy.py`: 395 entries (+2); `docs/PHASE14_API_SECURITY_MATRIX.md` updated.
  - Tests:
    - `backend/tests/test_infinity_m23.py` (new, 21 tests). It covers a planted Kyle impact with HAC errors, Roll and Corwin–Schultz against a known spread, VPIN edge cases, and BVC labelling. PELT is checked against exhaustive optimal partitioning. BOCPD causality, timeline lanes on planted regimes, the question kinds, the placebos and false-positive scenarios, and the holdout tests are covered. A `structural_break` cycle through verification is run, as are the two routes' holdout cut and policy, and the omitted-start window.
    - Earlier count, version and discipline assertions in `test_infinity_m10`, `m14`, `m20` and `m21` now allow the new routes and templates.
  - Android:
    - `core/network`: `Microstructure.kt` (new): the DTOs, `microstructureLines`, `vpinSeries`, `timelineBands` and `timelineLines`.
    - `QuantApi.kt`: the two routes; the sections Liquidity and Regimes; `RetrofitQuantApiFactory.create(callTimeoutSeconds)`.
    - `QuantLabScreen.kt`: Liquidity (lines and a VPIN chart) and Regimes (one coloured band per lane with change marks).
    - `QuantLabViewModel.kt`: a 300 s client for these two calls; cancellable jobs.
    - Tests: `MicrostructureTest.kt` (4) on three unedited `quant/m23_*.json` bodies.
  - Docs:
    - `docs/QUANT_LAB.md` §14, `CHART_INTELLIGENCE.md`, `INFINITY_TEMPLATES.md` ("M23"), `INFINITY_VALIDATION_STANDARD.md`, `INFINITY_ARCHITECTURE.md`;
    - the Infinity master plan, execution status, changelog, next actions and known limitations;
    - the security matrix, `docs/MODULE_REGISTRY.md` and `docs/DEVELOPMENT_STATUS.md`;
    - `CHANGELOG.md`, `DEVELOPMENT_JOURNAL.md`, `NEXT_ACTIONS.md` and `KNOWN_ISSUES.md`.
- **Calibration** (20 seeds, alpha 0.05):
  - `tpl_kyle` power 20/20;
  - `tpl_flow_independent` false positives 1/20 (binomial tail p 0.64);
  - `tpl_drift_regimes` power 20/20;
  - `tpl_garch_drift` false positives 0/20;
  - `tpl_ar1_drift` false positives 0/20.
  - Before AR(1) prewhitening was added, `tpl_ar1_drift` gave 1 false positive in 2 seeds; that version was discarded.
- **Real-data run** (2026-12-11, SQLite, fresh folder `m23real`):
  - **Data.** Fresh Binance BTCUSDT and ETHUSDT H1, 2023-12-01 to 2026-11-30: 26,304 bars each, taker flow on every bar, `accepted_with_warnings`. Forward holdouts from 2025-01-01 (budget 20) leave 9,528 research rows each.
  - **Microstructure** (research rows):

    | | BTC | ETH |
    | --- | --- | --- |
    | Kyle λ per median bar volume (HAC se, t) | 0.0170 (0.00053, 32.3) | 0.0213 (0.00068, 31.4) |
    | R² | 0.443 | 0.434 |
    | Imbalance lag-1 autocorrelation | 0.147 | 0.178 |
    | VPIN mean, p95 (19,847 buckets) | 0.083, 0.119 | 0.080, 0.118 |
    | Roll, Corwin–Schultz | 13.4 bp, 18.8 bp | 17.0 bp, 23.2 bp |

    These bars carry no measured spread, so the two spread estimates are not validated on them.
  - **Timeline** (research rows, about 2 s each):
    - PELT volatility found 24 and 23 segments;
    - PELT drift found 1 segment each;
    - BOCPD found 3 changes each, detected with a median delay of 199 and 99 bars;
    - the trend lane is `range` for 96% and 98% of bars.
  - **Cycles,** one per home dataset (seeds 23, 24; 99 nulls):
    - `kyle_lambda` statistically interesting on both: BTC λ 0.0189, test R² 0.381 against unsigned volume's −0.013; ETH λ 0.0230, test R² 0.312 against −0.001;
    - `drift_regimes` rejected on both (no drift change on either split).
  - **Pre-declared** per round (`m23_predeclared.json`, `m23_predeclared_eth.json`), each before its holdout was read. **Both `out_of_sample_supported`.**
    - BTC: holdout R² 0.326 with the research coefficients;
    - ETH: holdout R² 0.074.
    - Both p 1e-6 against circular shifts of the holdout flow.
  - **Reading.** This is the contemporaneous price impact of net taker buying: a positive control, not a discovery, and not a forecast.
  - **EURUSD (Dukascopy ticks): NOT RUN at this commit.**
    - The 120-hour acquisition (2024-03-04 to 2024-03-09, `qa_76686a9aa2299be3f9e3215601916`) was still running when this commit was made: 43 hours fetched and 5 failed with HTTP 503 after four attempts each.
    - Partial data is never registered, so the spread estimators were not yet read against the measured spread on real data.
    - The failed hours are resumed after the run. The descriptive results are recorded with M24 (CP-037), whose tick replay reads the same raw files.
  - **API capture** (auth disabled, loopback): the microstructure and timeline bodies for BTC and a refused timeline, saved unedited as Android fixtures.
- **Backend tests** (local, Python 3.13, PostgreSQL 16): `THANOS_TEST_POSTGRES_URL=postgresql+psycopg://thanos@127.0.0.1:55432/wftest pytest -q` (in `backend/`): `768 passed, 1 skipped, 1 warning in 568.89s (0:09:28)`. The skip is the Docker sandbox test (no daemon). 23 tests are new: 21 in `test_infinity_m23.py` and the two new power scenarios (`tpl_kyle`, `tpl_drift_regimes`) in the parametrised M14 power test.
  - The first regression run of the earlier milestones gave 5 failures, all count, version or discipline assertions about the new routes and templates. They were updated as earlier milestones did.
- **Checks:** `ruff check backend ai scripts research` clean; module registry ok (15 modules); secret scan clean; Android structure present; bandit exit 0; `git diff --check` clean.
- **Android** (local; Gradle 8.14.3, offline):
  - Tests: domain 48, core:network 98 (4 new), data 28, feature:infinity 40, feature:embedded 14; 0 failures.
  - `:app:assembleRemoteDebug :app:assembleEmbeddedDebug`: `app-embedded-debug.apk` 61,207,076 bytes, `app-remote-debug.apk` 14,021,194 bytes.
  - `:app:lintRemoteDebug :app:lintEmbeddedDebug :feature:command:lintDebug`: 0 errors. The app has the same 11 warnings as CP-035; `feature:command` has none.
- **NOT RUN:**
  - the timeline, the microstructure call or a flow cycle on a phone;
  - Glosten–Milgrom on a real tick dataset with a forward holdout;
  - Roll and Corwin–Schultz against a measured spread on real data (EURUSD, above; run in CP-037).
- **CI:** all 7 checks passed on `71bb9b3` (PR #48).
- **Recovery:** revert the M23 commit. There is no migration. Knowledge records from `structural_break` cycles stay as immutable records; a reverted build lists them but cannot re-run their question kind.

## CP-037 — THANOS Infinity M24: tick replay, measured costs and strategy conditions (unreleased)

- **Date:** 2026-12-11. **Parent:** `71bb9b3` (M23, CP-036). **Branch:** `claude/m21-market-physics-179700660320631`, committed on top of M23 while PR #48 is open.
- **Directive.** The fifth milestone of the approved plan for the thirteen-item request: strategy intelligence, backtesting and tick replay. The replay is built from the Phase 08 backtester and the Phase 13 `simulator.fill_quote`. backtesting.py (AGPL), vectorbt (Commons Clause) and hftbacktest (Rust/numba) were not used. No code was copied and no dependency was added.
- **Changed:**
  - `research/trading/replay.py` (new, `replay-1`):
    - `tick_acquisitions` and `load_quotes`: the acquisitions a `dukascopy_ticks` dataset version names (a snapshot's segments and parent included), one raw `.bi5` object per hour from the content-addressed store, decoded into bid and ask quotes. Missing hours are reported. Non-tick datasets are refused with `not_tick_data` or `no_provenance` before the instrument is looked up;
    - `rebuild_check`: the quotes rebuilt into minute bars with `providers.ticks_to_minutes`, compared field for field;
    - `run`: the Phase 08 signals, ATR sizing and exits, executed quote by quote (entry by `fill_quote` after the latency; stops at the crossing quote; targets as limits; time and end-of-data exits). The result has a deterministic `result_hash` over the configuration, the rule, the data and quotes digests, the trades and the order counts;
    - `_compare`: the same rule through the Phase 08 bar backtester, matched per signal bar;
    - `frames`: one page of thinned frames (last quote of each slice, with its low bid and high ask) and the trade events in it;
    - `measured_costs` (quoted spread overall and by UTC hour; latency drift at 0, 100, 250, 500 and 1000 ms, quotes older than 5 s dropped) and `bar_costs` (a bar dataset's spread column, or `no_measured_spread`);
    - `ReplayStore`: immutable JSON files named `rp_` + the first 24 hex digits of the result hash.
  - `research/quant/acquisition.py`: `AcquisitionService.raw(provider_id, sha)` returns a stored raw object after a hash check (`raw_missing` 404).
  - `research/discovery/series.py` (new): `flow_imbalance`, `perm_entropy_240` and `dfa_alpha_512`, each causal. `research/discovery/strategy.py`: the `series` condition (validation, a cached `Context.series`, evaluation). Specs without it keep their fingerprints.
  - `research/infinity/strategy_dna.py` (`15.1`):
    - `cost_model`: `assumed` (M15) or `measured` (each bar's observed spread, no commission; at least 95% of the research rows need a spread);
    - `context_filter`: one per-bar condition from a template `model_test` record on the same instrument and timeframe whose latest M22 verdict is `out_of_sample_supported` (Kyle → flow sign; entropy deficit → entropy below the training median; anomalous diffusion → the DFA side of 0.5);
    - `invent` stores a refusal for either; the record holds `costs` and `context`; `package` marks a measured-cost package `spread: "observed"` with the `SPREAD` capability.
  - API:
    - `backend/app/api/v1/quant.py`: `POST /quant/replays` (201), `GET /quant/replays`, `GET /quant/replays/{id}`, `GET /quant/replays/{id}/frames`, `POST /quant/costs`. Every window is cut at the first active holdout; a stored replay is withheld when an active holdout overlaps it (409 `holdout_overlap`); frames re-read the quotes and refuse a changed digest (409 `quotes_changed`). The API keeps one window's quotes in memory.
    - `backend/app/api/v1/infinity.py`: `InventConfigIn.cost_source` and `context`.
  - `backend/app/security/route_policy.py`: 400 entries (+5: 393 authenticated, 6 public, 1 bridge; read 222, compute 35, write 94, admin 49). `docs/PHASE14_API_SECURITY_MATRIX.md` updated.
  - Tests:
    - `backend/tests/test_infinity_m24.py` (new, 15 tests). Hand-built quotes cover a long filled at the ask after the latency, a gapped stop, a short reading the ask, time and end-of-data exits, determinism and the bar comparison, the rebuild check finding a changed bar, frame paging and thinning, stale quotes in the measured costs, and the immutable store. Series causality by truncation and against direct references. The DNA cost model and each context refusal; an invention with measured costs and a refused context. The API on 12 hours of synthetic `.bi5` files through a mocked transport (holdout cut, refusals, frames, costs) and the route enforcement (401, 403, 200, 404).
    - Count and prefix assertions in `test_infinity_m10`, `m20` and `m23` now allow the new routes.
  - Android:
    - `core/network`: `Replay.kt` (new): the DTOs, `replayLines`, `costsLines`, `replayChart`, `frameText`, `eventLines` and the speed list.
    - `QuantApi.kt`: the five routes; the section Replay.
    - `QuantLabScreen.kt`: the Replay section and player (Canvas bid and ask lines with entry and exit marks, a text legend, a live-region description, Play and Pause, speed, previous and next hour, a slider).
    - `QuantLabViewModel.kt`: replay, paging, a 250 ms play loop and scrubbing; `ThanosApp.kt` wires the actions.
    - Tests: `ReplayTest.kt` (4) on six unedited `quant/m24_*.json` bodies.
  - Docs:
    - `docs/QUANT_LAB.md` §15 and the route table, `INFINITY_STRATEGY_DNA.md` ("M24"), `INFINITY_ARCHITECTURE.md`, `API_CONTRACTS.md`, `android/SCREEN_REGISTRY.md`;
    - the Infinity master plan, execution status, changelog, next actions and known limitations;
    - the security matrix, `docs/MODULE_REGISTRY.md` and `docs/DEVELOPMENT_STATUS.md`;
    - `CHANGELOG.md`, `DEVELOPMENT_JOURNAL.md`, `NEXT_ACTIONS.md` and `KNOWN_ISSUES.md`.
- **Real-data run** (2026-12-11, SQLite, the M23 folder copied):
  - **Data.** The M23 EURUSD acquisition `qa_76686a9aa2299be3f9e3215601916` completed after one resume (118 hours done, 2 with no data). Dataset `dukascopy_ticks_eurusd_m1@99c6df10cfcceb7972de`: 7,053 minute bars, 2024-03-04 to 2024-03-08, `accepted_with_warnings`, no holdout.
  - **Microstructure** (the check CP-036 could not run):
    - measured relative spread mean 1.99e-5, median 1.83e-5;
    - Corwin–Schultz mean 2.18e-5; against the measured spread over four 1,440-bar windows, median ratio 0.98, correlation −0.77;
    - Roll undefined over the whole window; defined in 3 of 4 windows, median ratio 1.35, correlation −0.90;
    - Kyle, Amihud and VPIN refused (quote-count volume).
  - **Timeline:** PELT volatility 20 segments; BOCPD 8 changes, median delay 99 bars; PELT drift 1 segment; the trend lane mostly `range`.
  - **Replay** through the API (auth disabled, loopback) with an illustrative RSI fade (`rsi14 < 25` long, `> 75` short, 2 ATR stop and target, 30 bars). It was **not pre-declared and is not a finding**:
    - 358,169 quotes from 118 raw objects, 0 invalid records; the rebuild matched all 7,053 bars; 0.41 s for the first replay;
    - latency 250 ms: 65 trades (38 target, 26 stop, 1 time), 14 orders expired, mean R 0.153; median entry spread 2 points, latency drift −0.5, stop overshoot 0.65;
    - bar backtester: 72 trades, 57 matched by signal, median entry difference 0 points, 56 with the same exit, mean R 0.201;
    - latency 0 ms: 66 trades, mean R 0.217; 1000 ms: 63 trades, mean R 0.196 (0.06 s each);
    - `result_hash` `06abd53efdf9c9cda8d189f8…`, replay id `rp_06abd53efdf9c9cda8d189f8`;
    - frames for the hour of the first trade: 218 frames, 1,558 quotes, 2 events, 0.02 s.
  - **Costs:** spread median 2, mean 2.40, p90 3, p99 14 points. Absolute latency drift, median 0.5, 0.5, 0.5, 1.0 and 1.0 points at 0, 100, 250, 500 and 1000 ms (p90 1.5, 2.0, 2.0, 2.5, 3.0).
  - **Refusals:** costs on `binance_btcusdt_h1` → 400 `no_measured_spread`; a replay on it → 409 `not_tick_data`.
  - **Strategy DNA with measured costs or a context filter: NOT RUN on real data.** No record in the real M22 store passes the M15 gate (no `robust_under_stress`). The M9 robust findings exist only on the Binance BTC and ETH H1 datasets, which carry no spread column (measured costs would be refused) and taker flow only from 2025-01-01 in those versions, inside their holdout. The verified Kyle record is on the M23 dataset version in another store.
  - **API capture:** the replay, list, frames and costs bodies and the two refusals, saved unedited as Android fixtures.
- **Backend tests** (local, Python 3.13, PostgreSQL 16): `THANOS_TEST_POSTGRES_URL=postgresql+psycopg://thanos@127.0.0.1:55432/wftest pytest -q` (in `backend/`): `783 passed, 1 skipped, 1 warning in 654.01s (0:10:54)`. The skip is the Docker sandbox test (no daemon). 15 tests are new.
  - The first full run gave 2 failures (`test_cross_asset_cycle_and_verification_on_postgresql`, `test_idea_lab_and_council_on_postgresql`): the local PostgreSQL had stopped after a container restart (connection refused). It was started again and the suite repeated.
- **Checks:** `ruff check backend ai scripts research` clean; module registry ok (15 modules); secret scan clean; Android structure present; bandit exit 0; `git diff --check` clean.
- **Android** (local; Gradle 8.14.3, offline):
  - Tests: domain 48, core:network 102 (4 new), data 28, feature:infinity 40, feature:embedded 14; 0 failures. The first run did not compile: the test fake `CapturingQuantApi` lacked the five new methods, and two assertions read a nullable message. A frame test then failed because it expected an entry mark from the last frame before the entry quote; marks appear from the first frame at or after their quote, which the test now checks on both sides.
  - `:app:assembleRemoteDebug :app:assembleEmbeddedDebug`: `app-embedded-debug.apk` 61,243,424 bytes, `app-remote-debug.apk` 14,079,144 bytes. The first build failed twice: `FlowRow` in the player needed `@OptIn(ExperimentalLayoutApi::class)`, and the app module cannot see `JsonObject`, so the request is built by `replayRequest` in `core/network`.
  - `:app:lintRemoteDebug :app:lintEmbeddedDebug :feature:command:lintDebug`: 0 errors. The app has the same 11 warnings as CP-036 (Gradle and plugin versions, ChromeOS ABI); `feature:command` has none.
- **NOT RUN:**
  - the Replay player, a replay or the costs call on a phone;
  - Strategy DNA with measured costs or a context filter on real data (above);
  - CI on this commit, until GitHub runs it (PR #48).
- **CI** on `b5b3458` (PR #48): all seven checks passed: `backend-tests`, `android-jvm`, `android-assemble`, `android-embedded`, `secret-scan`, `security-scan` and `compose-config`. The user squash-merged PR #48 (M21–M24) into main as `d69066d`.
- **Recovery:** revert the M24 commit. There is no migration. Replay files under `quant/replays/` are inert JSON that a reverted build does not read. Strategy DNA records made with `cost_source` or `context` stay as immutable records; a reverted build lists them but cannot re-run them.

## CP-038 — Keyless web search, changeable provider models and HTTP 429 handling (unreleased)

- **Date:** 2026-12-12. **Parent:** `d69066d` (main; M21–M24, squash-merged as PR #48). **Branch:** `claude/keyless-search-models-ratelimits-179705851421687`, cut from `origin/main`.
- **Directive.** The user's request, between M24 and M25: replace the Brave search requirement with free search that needs no API key; let the phone choose which models each provider uses; fix HTTP rate-limit errors. This is not an Infinity milestone. M25 and M26 move to CP-039 and CP-040.
- **Changed:**
  - **Web search** (`ai/web/search.py`):
    - providers: `BraveSearch` (optional, keyed), `DuckDuckGoLite` (the HTML Lite page, parsed with the standard library `HTMLParser`; result links unwrapped from `uddg`; a human-check page is `search_blocked`, never parsed as results), `WikipediaSearch` (MediaWiki search API, language from settings) and `OpenAlexSearch` (scholarly works);
    - `SearchRouter`: tries providers in order and falls back on failure. A provider that answers 429 or blocks rests for its `Retry-After`, otherwise 60 s, up to 900 s. When all are resting, the error is `rate_limited` 429 with `retry_after`. A per-owner hourly window gives the same error with the wait until the oldest search leaves the window;
    - one fixed User-Agent, `Mozilla/5.0 (compatible; THANOS-research/1.0)`; no rotation and no attempt to pass bot checks;
    - `ai/web/research.py` records which provider answered, whether the answer was cached, and whether a fallback was used.
  - **Settings:** `THANOS_WEB_SEARCH_PROVIDERS` (from `duckduckgo`, `wikipedia`, `openalex`; validated), `THANOS_WEB_SEARCH_PER_HOUR` (default 10), `THANOS_WEB_SEARCH_WIKIPEDIA_LANG`, `THANOS_MODEL_SELECTION_PATH`. A Brave key, when set, is tried first. The phone build (`backend/app/embedded.py`) enables the three keyless providers with 60 searches an hour, keeps the model selection in `state/models.json`, and sets the OpenAI base URL that the server leaves unset.
  - **Model selection:**
    - `backend/app/services/model_selection.py` (new): validated model ids (at most 20 per provider), an atomic JSON store, and an mtime-keyed cache;
    - `ai_gateway.build_runtime` takes a provider's models from the selection first, then from settings; `include_unlisted` lets discovery reach a keyed provider that has no models yet;
    - `GET /ai/models/selection` (`system:read`) and `PUT /ai/models/selection/{provider}` (`agents:configure`, audited). Unknown provider 404, no store 409, invalid ids 422; an empty list clears the choice;
    - the Provider Intelligence status row adds `credential`, `model_source` and `discoverable`; the blocker says what to do (base URL, key, or Discover then Use).
  - **HTTP 429:**
    - `ai/providers/openai_compatible.py`: the wait is read from `Retry-After` (seconds or an HTTP date), `retry-after-ms`, the OpenAI `x-ratelimit-reset-*` durations and the Anthropic `anthropic-ratelimit-*-reset` times, else from a Gemini `RetryInfo.retryDelay`, bounded to 3600 s. A 429 for `insufficient_quota` is a billing error and is not retried. Response bodies are not copied into error messages;
    - `ai_gateway`: a provider in rate-limit cooldown is skipped; when every route is resting or rate-limited, chat answers 429 `provider_rate_limited` with `retry_after_s`;
    - `backend/app/core/errors.py`: a 429 or 503 with `retry_after_s` carries a `Retry-After` header (at least 1 s); web routes pass the search wait through.
  - **Policy:** 402 entries (+2: 395 authenticated, 6 public, 1 bridge; read 223, compute 35, write 95, admin 49). `docs/PHASE14_API_SECURITY_MATRIX.md` regenerated from the policy; its "By area" table had been stale since M11 and is now correct.
  - **Android:**
    - `core/network/RateLimitRetry.kt` (new): `RateLimitRetryInterceptor` in the shared secure client. It retries a 429 or 503 at most twice, only for GET, HEAD and OPTIONS or a 429 with code `rate_limited`, and only when the wait is 10 s or less. It stops when the call is cancelled;
    - Research Center shows the search providers and the hourly limit;
    - Providers screen: Discover appears for every discoverable provider; a model panel lists discovered models with Use and Drop, a manual id field, and Save (`ModelChoicePanel`);
    - the Brave key on the setup screen is labelled optional.
  - **Tests:** `test_web_search_keyless.py` (11), `test_model_selection.py` (6), `test_rate_limits.py` (6), all with mocked transports; count and prefix assertions in `test_infinity_m10`, `m20` and `m24` allow the two new routes. Android: `RateLimitRetryTest.kt` (4), and one new test each in `ResearchApiTest`, `IdeaLabControllerTest` and `IdeaLabScreensTest`; `IdeaLabApiTest` counts the PUT route.
  - **Docs:** `docs/WEB_INTELLIGENCE.md`, `API_CONTRACTS.md`, `MODULE_REGISTRY.md`, `DEVELOPMENT_STATUS.md`, `android/SCREEN_REGISTRY.md`, `INFINITY_MASTER_PLAN.md`, the security matrix, `.env.example`, `CHANGELOG.md`, `DEVELOPMENT_JOURNAL.md`, `NEXT_ACTIONS.md` and `KNOWN_ISSUES.md`.
- **Live search from this container** (2026-12-12, one query each, no retry loops): DuckDuckGo Lite returned 5 results once and a human-check page once; Wikipedia answered 429; OpenAlex answered 200. The router's fallback is what keeps search usable when one source refuses. Results from a phone network may differ.
- **Backend tests** (local, Python 3.13, PostgreSQL 16): `THANOS_TEST_POSTGRES_URL=postgresql+psycopg://thanos@127.0.0.1:55432/wftest pytest -q` (in `backend/`): `806 passed, 1 skipped, 1 warning in 693.62s (0:11:33)`. The skip is the Docker sandbox test (no Docker here). Two new tests failed on their first run and were fixed in the tests: the owner-window wait expectation (3601 → 3501, counted from the first search) and a model-order assertion (the registry lists models sorted).
- **Checks:** `ruff check backend ai scripts research` clean; module registry ok (15 modules); secret scan clean; Android structure present; bandit exit 0; `git diff --check` clean.
- **Android** (local; Gradle 8.14.3, offline):
  - Tests: domain 49, core:network 107, data 28, feature:infinity 41, feature:embedded 14; 0 failures.
  - `:app:assembleRemoteDebug :app:assembleEmbeddedDebug`: `app-embedded-debug.apk` 61,266,251 bytes, `app-remote-debug.apk` 14,095,619 bytes. The first compile failed once: the shared `Body` text composable takes no modifier, so the model row uses `Text` with a weight.
  - `:app:lintRemoteDebug :app:lintEmbeddedDebug :feature:command:lintDebug`: 0 errors; the same 11 app warnings as CP-037; `feature:command` none.
- **NOT RUN:**
  - search, discovery, model choice or a rate-limited call on a phone;
  - a live provider call or a real provider 429 (all provider tests use mocked transports; no paid key is used in tests or CI);
  - CI on this commit, until GitHub runs it. **Later:** CI passed 7/7 on `0cacb22` (compose-config, secret-scan, security-scan, backend-tests, android-jvm, android-assemble, android-embedded).
- **Recovery:** revert the CP-038 commit. There is no migration. A `state/models.json` written by this build is ignored by a reverted build, which falls back to the models in settings. With the revert, search again needs a Brave key.

## CP-039 — THANOS Infinity M25: autonomous research programmes (unreleased)

- **Date:** 2026-12-12. **Parent:** `0cacb22` (CP-038; CI 7/7). **Branch:** `claude/keyless-search-models-ratelimits-179705851421687`, while draft PR #49 is open.
- **Directive.** The sixth milestone of the approved plan for the user's 13-item request: an autonomous research programme bound to a feed, driven by its snapshots, with budgeted verification, pause and stop; it never promotes and never orders. Plus observatory lanes and Android Live views.
- **Changed:**
  - **Programmes** (`research/infinity/program.py`, new, `infinity-program-1`):
    - `ProgramConfig` (feed, kinds without `cross_asset`, templates, max questions, seed, candidates 1–5, holdout rows 200–20,000, rounds 1–50) and `Programs` over the knowledge store; two new record kinds, `research_program` and `program_event`, append-only and idempotent per (event, round);
    - a round: research the newest snapshot (M13 admission first; refused while another active holdout covers the instrument and timeframe), pre-register the first *n* results with the research end and the holdout start, wait for `holdout_rows` later bars, register the holdout through `HoldoutRegistry` (budget = candidates, actor `program:{id}`), verify each candidate once (`Verifier.step` or the M22 template verifier through `verifier_for`), and close the round with the verdicts;
    - after a round the programme is `awaiting_retirement` until a person retires the holdout; pause, resume and stop (final) are events; a per-programme lock makes a concurrent step return `busy`; `max_rounds` stops it.
  - **Runtime** (`backend/app/services/infinity_runtime.py`): `programs()`, the hooks (feed snapshots, dataset load, cycle, verifier, M13 admission with the owner's ledger), `program_step`; programme cycles enter the same M13 ledger as the caller's own. `build_infinity` takes the quant runtime's feed service; `main.py`, `workers/main.py`, `workflow_runtime.py` and `embedded.py` attach the workflow engine.
  - **Workflow:** `infinity.program` (task `infinity.program.step`, `research_compute`, poll, idempotent, 12 h timeout), started by a `quant.feed.snapshot` subscription the programme creates (`payload.feed_id` filter, 12 per hour); event `infinity.program.round` (`ai/workflows/events.py`).
  - **API** (`backend/app/api/v1/infinity.py`): `POST /infinity/programs` (201), `GET /infinity/programs`, `GET /infinity/programs/{id}` (with `recent_steps`), `POST .../pause`, `.../resume`, `.../stop` (each toggles the subscription), `POST .../step` (202). Errors: 404 `unknown_feed`, 409 `feed_stopped`, `program_stopped`, `program_not_active`, 400 `invalid_program`, 503 `workflows_not_configured`.
  - **Policy:** 409 entries (+7: 402 authenticated, 6 public, 1 bridge; read 225, compute 36, write 99, admin 49). `docs/PHASE14_API_SECURITY_MATRIX.md` regenerated.
  - **Observatory** (`backend/app/services/observatory.py`): lanes `data` (`quant.feed.*`, `quant.dataset.*`) and `programs` (`infinity.program.*`, the two programme record kinds).
  - **Android:**
    - `InfinityApi` programme DTOs and routes; `ProgramModels.kt`, `ProgramMapping.kt`, repository and controller methods (`loadPrograms`, `openProgram`, `createProgram` checked locally first, `controlProgram`, `stepProgram`);
    - a Programmes tab in Infinity Research (`ProgramsTab.kt`), with Stop behind a confirmation;
    - Live lanes Data and Programmes (`Lane`, `LiveScreen.laneColor`).
  - **Tests:** `test_infinity_m25_program.py` (14) and `test_infinity_m25_api.py` (5); route counts and prefixes in `test_infinity_m10`, `m17`, `m20` and `test_model_selection`. Android: `ProgramApiTest` (2), `ProgramMappingTest` (3), one controller test and two screen tests.
  - **Docs:** `INFINITY_MASTER_PLAN.md` ("M25"), `INFINITY_EXECUTION_STATUS.md`, `INFINITY_CHANGELOG.md`, `INFINITY_NEXT_ACTIONS.md` (item 18), `INFINITY_KNOWN_LIMITATIONS.md`, `INFINITY_OBSERVATORY.md`, `INFINITY_ARCHITECTURE.md`, `INFINITY_VALIDATION_STANDARD.md`, `android/INFINITY_ANDROID.md`, `android/SCREEN_REGISTRY.md`, `QUANT_LAB.md`, `MODULE_REGISTRY.md`, `DEVELOPMENT_STATUS.md`, the security matrix, `CHANGELOG.md`, `DEVELOPMENT_JOURNAL.md`, `NEXT_ACTIONS.md` and `KNOWN_ISSUES.md`.
- **Real data** (`$S/m25_real.py`, evidence `$S/m25real/m25_evidence.json`; a fresh store, the real API through `TestClient` with authentication disabled locally, and the real worker):
  - base: Binance BTCUSDT H1 2025-10-01 to 2026-09-01, 8,040 rows (`binance_btcusdt_h1@0514fd25bc5c1c8acfa6`);
  - the acquisition and feed services read a clock set to 2026-09-15 00:30 UTC. The extension feed recorded bars to that time, and its first snapshot (`@4e910c6415913203b09c`, 8,376 rows, research end 2026-09-14 23:00 UTC) started the programme (kinds information, dynamics, regime, anomaly; 6 questions; 3 candidates; 500 holdout rows);
  - the step pre-registered 3 candidates at 07:23:59 UTC (wall clock);
  - the clock was then set to real time. The feed fetched the later bars from Binance, and its snapshot (`@10b61134d1276205cdf3`, 10,495 rows, to 2026-12-12 07:00 UTC) started the next step: holdout `kr_4ec48b112c19436c96f90e749b324` registered over 2,119 bars at 07:25:05 UTC, then three verifications. These bars are historical, but they were fetched only after the pre-registration record existed;
  - verdicts, all with the holdout read once (`evaluated`):

    | Candidate | Verdict | Holdout |
    | --- | --- | --- |
    | `dlog_range = 0.44 − 0.64·range/atr14 + 0.18·volume/vol20` (sparse regression; research test R² 0.20) | `robust_under_stress` (all 8 stages) | R² 0.229 on 2,119 bars, coefficients −0.62 and +0.17, same signs |
    | MI `anomaly.abs_ret_z → next_ret`, lag 0 | `rejected_directional` | magnitude only; signed ρ = −0.0035, p = 0.84 |
    | TE `anomaly.abs_ret_z → next_ret`, lag 1 | `rejected` | rejected on the untouched holdout |

  - The supported equation describes the bar range, not price direction: a range that is large relative to ATR is followed by a smaller one (volatility mean reversion, a known stylised fact). It is not a trading signal. The programme now waits at `awaiting_retirement`. 45 CPU seconds were charged to the M13 ledger, and the observatory feed showed items in the `data` and `programs` lanes.
  - The control responses (pause, resume, a refused and a started step, `unknown_feed`, `invalid_program`) were captured afterwards from the same store for the Android fixtures.
- **Backend tests** (local, Python 3.13, PostgreSQL 16): `THANOS_TEST_POSTGRES_URL=postgresql+psycopg://thanos@127.0.0.1:55432/wftest pytest -q` (in `backend/`): `825 passed, 1 skipped, 1 warning in 533.84s (0:08:53)`. The skip is the Docker sandbox test (no Docker here). Before the full run, five test mistakes were fixed in the new tests: a retirement reason under 10 characters, two wrong field names (`charged_cpu_seconds_24h`, `unknown_feed`), an assertion made while the execution was still running, and an E501 line.
- **Checks:** `ruff check backend ai scripts research` clean; module registry ok (15 modules); secret scan clean; Android structure present; bandit exit 0; `git diff --check` clean.
- **Android** (local; Gradle 8.14.3, offline):
  - Tests: domain 50, core:network 109, data 31, feature:infinity 43, feature:embedded 14; 0 failures.
  - `:app:assembleRemoteDebug :app:assembleEmbeddedDebug`: `app-embedded-debug.apk` 61,289,824 bytes, `app-remote-debug.apk` 14,131,789 bytes.
  - `:app:lintRemoteDebug :app:lintEmbeddedDebug :feature:command:lintDebug`: 0 errors. The app reported 2 warnings (a newer kotlinx-serialization, ChromeOS ABI) and 2 hints, where CP-038 reported 11 warnings; no dependency changed, and the difference in the version checks was not investigated. `feature:command` has none.
- **NOT RUN / NOT BUILT:**
  - the Live price stream, regime band and physics gauges planned for M25 (NOT BUILT; moved to M26);
  - a programme on a phone; a second round (it needs a person to retire the holdout);
  - CI on this commit, until GitHub runs it.
- **Recovery:** revert the CP-039 commit. There is no migration. Programme records are append-only knowledge records of two new kinds; a reverted build ignores them, and a programme's workflow subscription can be disabled with the existing workflow subscription controls.

## CP-040 — THANOS Infinity M26: market views and navigation on Android (unreleased)

- **Date:** 2026-12-12. **Parent:** `fc96a6a` (main, PR #49 squash-merged; CI 7/7 on the M25 head `2e3615b`). **Branch:** `claude/m26-release-apk-179706155619771`, draft PR #50. Commits: `d2d329d` (Physics section and Live market view), `2f6b90c` (routes, home links, tests), and this checkpoint's commit (lint fix, docs).
- **Directive.** The seventh milestone of the approved plan. During it the user asked (2026-12-12) for every major pair, gold, silver and indices from several free sources, with a target pair and timeframe chosen in the app. That becomes M27 (CP-041). The release APK moves to M28 (CP-042), so it carries M27.
- **Changed (Android only; no backend change, no migration, no new runtime dependency):**
  - `core:network` `MarketView.kt` (new):
    - physics request, gauges and text: `physicsRequest`, `physicsGauges`, `physicsGaugeText`, `physicsLines`; "undefined" for a null value; "not reliable on this series" when the backend says so;
    - the snapshot chart: `latestSnapshot`, `snapshotChartRequest` (bars only, 2–3,000 bars, the last 500 by default), `priceLine` (null below two finite closes), `priceLineText`.
  - `RetrofitInfinityApiFactory.create(baseUrl, callTimeoutSeconds)` (1–600 s; Quant Lab uses 300 s for physics); `QuantSections` gains "Physics".
  - `QuantLabScreen.kt` / `QuantLabViewModel.kt`:
    - the Physics section: one gauge per measurement; a marker only for a non-null z; grey when unreliable;
    - `LiveMarketView` in the feed detail: the newest snapshot's price line, and "Regime band" and "Physics gauges" on request. Each result is drawn only when its tag (`regimesFor`, `physicsFor`) equals the snapshot's dataset label.
  - Navigation:
    - `quant/{section}` (`ThanosApp.kt`, `researchLinkRoute`) and `infinity/programs` (`InfinityNavigation.kt`, `ResearchScreen(initialTab)`; the tab index is derived from the tab list);
    - a "Market research" card on the home screen (`DashboardScreen`, `ResearchLinks`).
  - Tests:
    - `MarketViewTest` (6) on unedited M21 physics captures and new captures in `core/network/src/test/resources/quant/m26/` (`m26_feed_detail.json`, `m26_snapshot_chart.json`, `m26_chart_too_wide.json`; from the M25 store through the real API with authentication disabled locally);
    - `QuantLabScreensTest` (3, Robolectric) — the first tests in `:feature:command`, which gets a Robolectric test setup;
    - `ResearchLinkRouteTest` (1) in `:app`.
    - CI `android-assemble` now also runs `:feature:command:testDebugUnitTest :app:testRemoteDebugUnitTest`.
  - Docs: `QUANT_LAB.md` §10, `android/INFINITY_ANDROID.md`, `android/SCREEN_REGISTRY.md`, `INFINITY_MASTER_PLAN.md` ("M26", M27 and M28 rows), `INFINITY_EXECUTION_STATUS.md`, `INFINITY_CHANGELOG.md`, `INFINITY_NEXT_ACTIONS.md` (item 19), `DEVELOPMENT_STATUS.md`, `CHANGELOG.md`, `DEVELOPMENT_JOURNAL.md`, `NEXT_ACTIONS.md` and `KNOWN_ISSUES.md`.
- **Android** (local; Gradle 8.14.3, offline):
  - Tests: domain 50, data 31, core:network 115, feature:infinity 43, feature:embedded 14, feature:command 3, app 1; 0 failures. A first run was cut off by an interruption; its result was not used, and the tests were run again in full.
  - `:app:assembleRemoteDebug :app:assembleEmbeddedDebug`: `app-embedded-debug.apk` 61,289,824 bytes, `app-remote-debug.apk` 14,139,465 bytes.
  - Lint (`:app:lintRemoteDebug :app:lintEmbeddedDebug :feature:command:lintDebug :feature:dashboard:lintDebug`):
    - The first run failed with 1 error: `URLEncoder.encode(String, Charset)` needs API 33, while minSdk is 26. The home links would have crashed on Android 8–12.
    - Fixed with the `encode(String, "UTF-8")` overload; the route test passes unchanged.
    - Re-run: 0 errors; the app has the same 2 warnings as CP-039; `feature:command` and `feature:dashboard` have none.
- **Backend:** not changed and not re-run (CP-039: `825 passed, 1 skipped`).
- **NOT RUN:** these screens on a device or emulator; CI on these commits until GitHub runs it.
- **Recovery:** revert the CP-040 commits. No data, migration or backend state is involved.

## CP-041 — THANOS Infinity M27: research focus, Kraken and the cross-source check (unreleased)

- **Date:** 2026-12-12. **Parent:** the CP-040 commit on `claude/m26-release-apk-179706155619771`, draft PR #50 (still open). Commits: `c1c7154` (code, tests and docs) and this checkpoint's commit.
- **Directive.** The user asked (in Sorani) for data on every pair they care about from several free sources, not only Dukascopy, and for a target to be given so that research does not start on every instrument at once. Answers: the target is a pair; the universe is the seven majors, gold, silver and indices. The user rejected the first plan: the app must offer the **pair and the timeframe**, and the rest follows from that choice.
- **Changed:**
  - Research focus: `research/quant/focus.py` (`options`, `normalize`, `serves`, `outside`, `require`, at most 3 targets); `QuantStore` table `quant_focus` (append-only); Alembic `0012_quant_focus`; `backend/app/services/focus_guard.py`.
  - Routes (policy 414 entries, 413 served): `GET /quant/focus/options`, `GET /quant/focus`, `PUT /quant/focus` (`research:write`, audited), `POST /quant/focus/{symbol}/acquire` (`research:write`; data only, `research_started: false`), `POST /quant/crosscheck` (`research:read`, compute).
  - Enforcement:
    - autonomous scan and schedules: no focus → 409 `no_research_focus`; `include` outside the focus → 409 `outside_research_focus`; the orchestrator's universe is one dataset per target (`focus_universe`, resampled when needed) and records `targets_without_data`; a schedule with no focus at fire time queues nothing;
    - while a focus is set: Infinity cycles, programmes, AMQI X programmes (empty list → focus datasets, else `no_focus_data`) and multi-market comparisons (at least one series in the focus) are refused outside it. `cross_sources` and context series may name other instruments.
  - `KrakenProvider` (`research/quant/providers.py`): keyless OHLC, trades, M1–D1, the last 720 bars; error bodies mapped; uncommitted and no-trade bars dropped and counted. Mappings EURUSD, GBPUSD, USDCHF, AUDUSD, USDCAD. New instruments USDCHF, AUDUSD, USDCAD (Kraken and MT5 only).
  - `research/quant/reference.py` (ECB SDMX CSV) and `research/quant/crosscheck.py` (pairs and ECB, thresholds in the response; never blends).
  - `scripts/generate_security_matrix.py` writes `docs/PHASE14_API_SECURITY_MATRIX.md` from the policy; it reproduced the previous document exactly before the new rows. CI step "Security matrix matches the route policy" runs `--check`.
  - Android: DTOs, API methods and helpers in `QuantApi.kt`; the Research target picker (pair, then the timeframes its sources serve; at most 3 targets, removable), per-target sources, Acquire target and Cross-check in `QuantLabScreen.kt` / `QuantLabViewModel.kt`; the target pre-fills the acquisition, feed and resolve forms.
  - Tests: `backend/tests/test_infinity_m27.py` (16, on captured Kraken and ECB bodies in `backend/tests/fixtures/m27/`); `FocusTest` (8, on unedited real bodies in `core/network/src/test/resources/quant/m27/`); `QuantLabScreensTest` +2 (Robolectric). Updated expectations: migration head `0012_quant_focus`; the M10 policy count excludes the M27 routes; Kraken is a followable provider in the M19 status test.
- **Real run** (2026-12-12, real network and clock, through the API with authentication disabled locally; `m27_capture.py`, then resume passes; bodies saved unedited):
  1. With no focus the autonomous scan was refused: 409 `no_research_focus`. Four targets: 422 (at most 3).
  2. Focus set to EURUSD H1 and USDJPY H1 through `PUT /quant/focus` (the picker's route).
  3. Kraken EURUSD H1: **718 bars** (2026-11-12 14:00 to 2026-12-12 UTC); a start 30 days older was refused with the first bar Kraken serves.
  4. `POST /quant/focus/{EURUSD,USDJPY}/acquire` (30 days, Dukascopy M1, research resamples to H1): 202; GBPUSD: 409 `outside_research_focus`.
  5. Cross-check of the Kraken window against the ECB: **21 fixings, median 6.56 bp, max 27.5 bp, 100 % inside the bar range → consistent**. Probe of all Kraken pairs against ECB (2026-11-12 to 12-12): EURUSD 6.56 bp, GBPUSD 4.71, USDCHF 6.70 (95 % in range), AUDUSD 5.50, USDCAD 7.93 (86 %): consistent; USDJPY 96 bp (8 %): inconsistent, 286 of 701 bars without a trade, so not mapped.
  6. The scan with the focus completed on **EURUSD H1 only** and reported `targets_without_data: ["USDJPY H1"]`; an `include` of GBPUSD was refused 409.
  7. After moving the focus to USDJPY H1, a cycle on the Kraken EURUSD dataset was refused 409 `outside_research_focus`.
  8. Dukascopy answered 503 and slowly during the run. The 30-day acquisitions did not finish in the first 420 s drain. A resumed worker ran them to `partial` (EURUSD 26/30 chunks, USDJPY 22/30; the failed chunks had 8 attempts each, HTTP 503 or read timeouts). Partial data was not registered. Three passes through `POST /quant/acquisitions/{id}/resume` then completed both: USDJPY 30/30 and EURUSD 30/30, 43,200 M1 rows each (2026-11-12 to 2026-12-12).
  9. Cross-check, Dukascopy against Kraken, EURUSD at H1: **`agree`**. 705 common bars, 0 missing on either side, median |Δclose| 3.89 bp (p95 32.1, max 48.9 bp), mean signed difference 7.6 bp, return correlation 0.948. Against the ECB: Dukascopy 22 fixings, median 6.29 bp, 100 % in range; Kraken as above. Both consistent.
  10. Dukascopy USDJPY against the ECB: 22 fixings, median 1.46 bp, max 15.7 bp, 95 % in range → consistent. USDJPY therefore has one verified intraday source (Dukascopy) and the ECB check.
- **Backend** (local, PostgreSQL 16 for the Postgres tests): `ruff check backend ai scripts research` passed; `python scripts/generate_security_matrix.py --check` "security matrix ok"; bandit on the new modules: no medium or high issue (one pre-existing `assert` in `providers.py`).
  - First full run: `2 failed, 839 passed, 1 skipped` — both stale expectations caused by M27 (the M10 policy count, the M19 followable list); fixed.
  - Re-run: **`841 passed, 1 skipped, 1 warning in 706.96s (0:11:46)`**.
  - `check_secrets`, `check_module_registry` (15 modules), `check_android_structure`, `git diff --check`: clean.
- **Android** (local; Gradle 8.14.3, offline): domain 50, data 31, core:network 123 (FocusTest 8; a ninth FocusTest on the completed Dukascopy cross-checks was added afterwards and passes, 9/9), feature:infinity 43, feature:embedded 14, feature:command 5, app 1; 0 failures. `:app:assembleRemoteDebug :app:assembleEmbeddedDebug`: `app-embedded-debug.apk` 61,325,329 bytes, `app-remote-debug.apk` 14,180,791 bytes. Lint (`:app:lintRemoteDebug :app:lintEmbeddedDebug :feature:command:lintDebug`): 0 errors; the app has the same 2 warnings as CP-040; `feature:command` none.
- **NOT ADDED:** NZDUSD; Dukascopy history for USDCHF, AUDUSD, USDCAD; the six index CFDs and the `index_cfd` session (Dukascopy throttled the paced probe; nothing is added unverified).
- **NOT RUN:** the picker on a device or emulator; one week of US 500; CI until GitHub runs it.
- **Recovery:** revert the CP-041 commits. On PostgreSQL, `alembic downgrade 0011_feed_extends` drops `quant_focus` (only if `0012` was applied). SQLite stores keep an unused `quant_focus` table, which is harmless.

## CP-042 — THANOS M28: signed release APK 0.28.0 (unreleased)

- **Date:** 2026-12-12. **Parent:** `08733e0` on main (PR #50, merged by the user, includes `60d7c6b`: signing, version, CI job, phone doc). This checkpoint's commit (stale-message fix, docs) is on `claude/m28-release-apk-17970905769183`, draft PR #51.
- **Directive.** The release APK planned since CP-033, moved last so that it carries M27. The user chose that the agent creates the signing key, and that the APK goes to them only.
- **Changed:**
  - `android/app/build.gradle.kts`: versionCode 2, versionName 0.28.0; `signingConfigs.release` only when `THANOS_KEYSTORE_FILE` (env) or `storeFile` (in the ignored `android/keystore.properties`) is set, with password, alias and key password from the same source; `buildTypes.release`: `isMinifyEnabled = false`. Without a key the release APK is built unsigned (`:app:assembleRemoteRelease` checked: `app-remote-release-unsigned.apk`).
  - `.gitignore`: `keystore.properties` and `android/keystore.properties` (`*.jks`, `*.keystore` were already ignored).
  - `.github/workflows/ci.yml`: job `android-release`, `if: github.event_name == 'workflow_dispatch'`; fails naming missing secrets (`THANOS_KEYSTORE_BASE64`, `THANOS_KEYSTORE_PASSWORD`, `THANOS_KEY_ALIAS`, `THANOS_KEY_PASSWORD`); decodes the key into the runner's temp directory, builds `:app:assembleEmbeddedRelease`, deletes the key, verifies with `apksigner` and prints the certificate digest. No upload (public repository). Not run on GitHub: it needs the secrets and a manual dispatch.
  - Fix found by the smoke test: `QuantLabViewModel.loadWorkspace` kept the message of an earlier failed load (an "unauthenticated" from before sign-in) after every later clean load. `nextWorkspaceMessage` clears an earlier load's error and keeps an action's message; `WorkspaceMessageTest` (3).
  - Docs: `INFINITY_PHONE.md` (release APK, moving from a debug install, what ran on the emulator), `CHANGELOG.md`, `DEVELOPMENT_JOURNAL.md`, `KNOWN_ISSUES.md`, `NEXT_ACTIONS.md`, `DEVELOPMENT_STATUS.md`, `INFINITY_MASTER_PLAN.md` (M28 row), `INFINITY_EXECUTION_STATUS.md`, `INFINITY_CHANGELOG.md`, `INFINITY_NEXT_ACTIONS.md`.
- **Key.** Generated with `keytool` in the session's scratchpad: PKCS12, RSA 4096, alias `thanos`, valid to 2054-04-29, subject `CN=THANOS AI, O=THANOS`, a random 32-character password. Certificate SHA-256 `30:45:BE:58:18:6F:C9:14:CF:35:0D:E7:22:E7:BD:66:6C:D2:3B:7D:88:29:66:E2:91:D7:1E:43:FF:78:5E:2A`. Never committed, never printed (`git check-ignore` confirms `android/keystore.properties` is ignored; `check_secrets` clean).
- **APK.** `:app:assembleEmbeddedRelease` (arm64-v8a): `thanos-0.28.0-phone-arm64-release.apk`, 55,613,006 bytes, `ai.thanos.app.phone` versionCode 2 `0.28.0-phone`, minSdk 26, targetSdk 35; `apksigner verify`: Verifies (v2 scheme), signer `CN=THANOS AI, O=THANOS`, digest as above. SHA-256 of the file `d932b5c6938f3abc12817c53bd9e9e39b6f4a1c9f8528acbb84902bcf0517e63`.
- **Emulator smoke test** (x86_64 build of the same code and key, `-Pthanos.abis=x86_64`; API 30, emulator 37.3.10, no KVM: software CPU emulation, 3 cores, 4 GB; times say nothing about a phone):
  1. `adb install -r -g`: Success; launched 14:40:51 UTC. A System UI "isn't responding" dialog appeared (emulation speed) and was answered "Wait".
  2. `GET /api/v1/health` through `adb forward`: `{"status":"ok","service":"thanos-ai","version":"0.14.0"}` at 14:52:30 (11 min 39 s). Setup screen: **Backend: running**.
  3. Owner created on the setup screen: "Owner emuowner created. Sign in with it." (A first attempt failed: a tap landed on the keyboard and added two characters to "Repeat password"; the field length was checked, the field cleared and retyped.) Login through the API: 200.
  4. Through the phone backend's API: `/quant/focus/options` (10 instruments, at most 3 targets); the scan without a focus → 409 `no_research_focus`; `PUT /quant/focus` EURUSD H1 → 200; `POST /quant/focus/EURUSD/acquire` → 202, then `failed` "3 consecutive chunk failures": **the emulator has no internet here** (ping fails, no proxy); nothing was registered.
  5. In the app: **sign-in on the Security screen** ("emuowner (owner), no MFA"); Quant Lab Data showed the target picker, "EURUSD H1 ✕", its four sources and Acquire target / Cross-check — and the stale "unauthenticated" line (the bug above).
  6. After the fix, the rebuilt APK was installed **over** the running one (`adb install -r`, same key): Success; backend up again at 15:37:15; login 200; the focus EURUSD H1 was still stored; in the app the session survived, the stale line was gone, and **Set target** with Pair USDJPY and Timeframe H1 (menu: M1, M5, M15, M30, H1, H4, D1) answered "Target USDJPY H1 set. Research outside the targets is refused."; both targets showed as chips.
  7. The emulator was stopped.
- **Android checks** (local): `:app:testRemoteDebugUnitTest` 4 tests (WorkspaceMessageTest 3, ResearchLinkRouteTest 1), 0 failures; `:app:lintEmbeddedRelease` 0 errors (the same 2 warnings as before); CI on PR #50 passed 7/7 on `c1c7154` (M27 code).
- **Delivery.** The APK, the keystore and `keystore.properties` were sent to the owner through the session's file cards only. No GitHub release, no tag, no artifact.
- **NOT RUN:** the APK on a real phone; data acquisition, a cycle and the Live screen on Android; the `android-release` CI job.
- **Recovery:** revert the CP-042 commits. Installed copies are unaffected; a reverted build would again be debug-signed and could not update the release install.

## CP-044 — Pillar 1: THANOS survives Android, and the phone's data can leave it (unreleased)

- **Date:** 2026-12-12. **Parent:** `068d7cec20c3700608feea386d93e3e575aa4c94` on main (CP-043, PR #52). Branch `ccr-a0119e11-r3txzz`. Directive: the owner's "start" on the next-level plan, saved as `docs/NEXT_LEVEL_PLAN.md`; this is Pillar 1. App 0.29.0 (versionCode 3); backend `APP_VERSION` 0.14.0; no migration, no dependency, no route change.
- **Changed:**
  - `ai/workflows/engine.py`: `release_dead_process_leases(live_worker)` hands every running step leased by another worker back through the existing `_lease_lost` path (idempotent → `retrying`; non-idempotent → `outcome_uncertain`, run `recovery_required`).
  - `backend/app/embedded.py`: the first start in a new Python process (`Bridge._fresh_process`) calls it and reports `recovered`; `export_data` / `import_data` on the bridge, refused while the backend runs, never echoing the passphrase; `resources(home)` (VmRSS, CPU seconds, threads, data size, free space; unknown = `None`) in the start and status replies.
  - `backend/app/phone_data.py` (new): format `thanos.phone-data.v1` — scrypt (N=2^15, r=8, p=1) + AES-256-GCM, 1 MiB chunks with position-bound nonces, tar with a SHA-256 manifest, SQLite backup API; import stages, verifies, then swaps and keeps the previous data in `thanos.before-import`.
  - Android: `EmbeddedService` sticky, starts the backend on a null intent, notification **Stop** action; `EmbeddedController.exportTo` / `importFrom` / `measure` and the recovery notice; setup screen panel **Your data** and a resources line; `RuntimeGate` system file pickers (archive written to the app cache, then copied; the cache copy is deleted); versionCode 3, versionName 0.29.0.
  - Tests: `backend/tests/test_pillar1_recovery.py` (4, one sends a real `SIGKILL` to a backend process mid-step), `backend/tests/test_pillar1_phone_data.py` (15), `PhoneDataControllerTest` (10), `DataPanelScreenTest` (4).
  - Docs: `docs/NEXT_LEVEL_PLAN.md` (new), `docs/INFINITY_PHONE.md`, `docs/DEVELOPMENT_STATUS.md`, `docs/NEXT_ACTIONS.md`, `docs/EXECUTION_JOURNAL.json`, README, `NEXT_ACTIONS.md`, `KNOWN_ISSUES.md`, `PROJECT_MEMORY.md`, `CHANGELOG.md`, `DEVELOPMENT_JOURNAL.md`.
- **Executed (Python 3.13.18):**
  - full backend suite with `THANOS_TEST_POSTGRES_URL` (local PostgreSQL 16): `879 passed, 1 skipped in 555.53s`;
  - `ruff check backend ai scripts research`: All checks passed; security matrix, secret scan, module registry, docs consistency: clean; bandit with the baseline: no new finding;
  - Android, local Gradle 8.14.3 with JDK 17 and Android SDK 35 (Maven Central answered 429 for Robolectric, so Google's Maven Central mirror was used through an uncommitted init script): `:domain:test :core:network:test :data:test :feature:infinity:testDebugUnitTest :feature:command:testDebugUnitTest :feature:embedded:testDebugUnitTest :app:testRemoteDebugUnitTest` — 285 tests, 0 failures (embedded 28, command 5, infinity 43, app 4, data 31, domain 50, network 124); `:app:assembleRemoteDebug` built and `scripts/verify_apk.py --debug --version 0.29.0` accepted it (13,259,507 bytes, `ai.thanos.app` 0.29.0, SHA-256 `b56c0d5ea6420c6fb8607a85ffbe60f62591b5f6ad02c27ffa6902e83b98b49e`, local build, not for distribution); `:app:compileEmbeddedDebugKotlin` compiled with `-x :embedded:installDebugPythonRequirements`. The Pillar 1 test files were run again after the last edit (a guard around the start-time measurement): `19 passed in 22.76s`.
- **CI on `1a2863b` (draft PR #53), run https://github.com/hamahasan441-png/ThanosAi/actions/runs/49025780708:** 7/7 required jobs `success` (`android-release` skipped: manual dispatch only). `backend-tests`: `879 passed, 1 skipped, 1 warning in 515.19s` (the skip: Docker sandbox). `verify_apk.py`: `app-embedded-debug.apk` 59,635,056 bytes, `ai.thanos.app.phone` 0.29.0-phone, SHA-256 `0b98cf31c24db529d2c3b48a522608a6f2dc66872c10d899839f8e8e27a17b51` (the full embedded APK, with Pillar 1's Python, built and checked in CI); `app-remote-debug.apk` 13,259,507 bytes, `ai.thanos.app` 0.29.0, SHA-256 `1182a92e50c7d29d82ccb3697530d25b541b1f33377561b19d1af9ec65bb6955`.
- **NOT RUN:** the embedded APK build locally (no NDK or pydantic-core wheel; `:app:compileEmbeddedDebugKotlin` compiled with the Python packaging task skipped — CI builds the full APK); the sticky restart, the Stop action, the file pickers and the resource numbers on any device; the 24-hour run on the owner's phone; the Docker sandbox test (no daemon).
- **Recovery:** revert the CP-044 commit(s). No migration and no stored data format changed; an export file made by 0.29.0 needs 0.29.0 or later to import. Data an import replaced stays in `files/thanos.before-import` on the phone.

## CP-043 — Master audit and release hardening (unreleased)

- **Date:** 2026-12-12. **Parent:** `652ead05798217e94db10576148f649baec0434f` on main (CP-042, PR #51). Branch `ccr-a0119e11-r3txzz`. Directive: MASTER PROMPT 29 (full audit, hardening, verified release candidate). The prompt's baseline `08733e07` / CP-041 was one merge behind the tree; the tree was used.
- **Audit:** `docs/MASTER_AUDIT_2026.md` (every subsystem, with the prompt's status vocabulary), `docs/VERIFICATION_MATRIX.md`, `docs/RELEASE_READINESS.md` (verdict **PARTIALLY VERIFIED**), `docs/NEXT_ACTIONS.md`, `docs/EXECUTION_JOURNAL.json` (machine-readable tasks and resume rule).
- **Changed:**
  - `ai/core/schema_upgrade.py`: `create_and_upgrade` / `add_missing_columns` — additive nullable columns for an existing SQLite database; required columns refused; PostgreSQL untouched. Wired into `SecurityStore`, `ResearchStore`, `KnowledgeStore`, `TradingStore`, `QuantStore` (wrapper keeps `QuantStoreError`), workflow `Store`, `MemoryEngine`.
  - `backend/tests/test_schema_integrity.py` (10): Alembic head equals the 8 ORM bases on tables, columns and nullability; each of six stores opens a database from an earlier release missing a nullable column; rows kept; required column refused; PostgreSQL no-op. The trading case **fails on the original `research/trading/store.py`** and passes after the fix (checked by reverting that file).
  - `scripts/check_docs_consistency.py` + CI step in `secret-scan`; `scripts/verify_apk.py` + CI steps after `assembleRemoteDebug`, before the phone-APK upload, and in `android-release`; `backend/tests/test_release_guards.py` (9).
  - Docs corrected: README current state and loopback quickstart; `docs/DEVELOPMENT_STATUS.md` as the single authoritative status (release-history lines moved verbatim to its end); stale `0009_security` head claims in it and in `PROJECT_MEMORY.md`; Module 01 in the registry; `NEXT_ACTIONS.md`, `KNOWN_ISSUES.md`, `CHANGELOG.md`, `DEVELOPMENT_JOURNAL.md`.
- **Executed (Python 3.13.18):**
  - starting commit, no PostgreSQL: `829 passed, 13 skipped in 624.17s`;
  - starting commit, PostgreSQL-only tests against local PostgreSQL 16 on loopback: `12 passed, 167 deselected in 13.86s`;
  - CP-043, full suite with `THANOS_TEST_POSTGRES_URL` (local PostgreSQL 16): `860 passed, 1 skipped in 525.05s` (the skip: Docker sandbox, no daemon);
  - `ruff check backend ai scripts research`: All checks passed; security matrix, secret scan, module registry, docs consistency: clean; bandit with the baseline: no new finding;
  - `pip-audit` in the container's global Python flagged system setuptools 68.1.2, wheel 0.42.0, soupsieve 2.9.2 (not backend dependencies); in a clean venv with `backend[dev]`: `No known vulnerabilities found`.
- **CI on `0bcc0cc` (draft PR #52), run https://github.com/hamahasan441-png/ThanosAi/actions/runs/49016112179:** 7/7 required jobs `success` (`android-release` skipped: manual dispatch only).
  - `backend-tests`: `857 passed, 4 skipped, 1 warning in 732.96s`. The 4 skips: the Docker sandbox test, and **three Redis Streams workflow tests that skip because the runner has no `redis-server`** (they pass locally, where it is installed). Fixed in the follow-up commit: the job installs `redis-server` and runs `pytest -q -rs` so every skip prints its reason.
  - `verify_apk.py` on the real APKs: `app-remote-debug.apk` 13,259,507 bytes, `ai.thanos.app` 0.28.0, SHA-256 `88be72eaa066aab7a15f3a88e64b2efa738f17c021509957c98a8c3538f71030`; `app-embedded-debug.apk` 59,601,228 bytes, `ai.thanos.app.phone` 0.28.0-phone, Chaquopy assets and `libpython` for arm64-v8a present, SHA-256 `f05aafe4b1a8bb4f6e478e041f6e540e0bb97fb54e161217753eea0eae857f20`.
  - `secret-scan`: `docs consistent: head 0012_quant_focus, newest checkpoint CP-043`.
- **CI on `ad5504e` (Redis fix), run https://github.com/hamahasan441-png/ThanosAi/actions/runs/49017543199:** 7/7 required jobs `success`; `backend-tests` installed Redis 8.0.5 and reported `860 passed, 1 skipped, 1 warning in 619.18s`, the only skip `tests/test_phase07.py:483: docker daemon or sandbox image unavailable`. CI and local runs now agree.
- **NOT RUN:** Android Gradle builds locally (no Android SDK in this container; CI builds both flavours); the Docker sandbox test and Compose (no daemon); the APK on a real phone; MT5 terminal; any live AI provider call; the `android-release` job (needs the owner's secrets and a dispatch).
- **Recovery:** revert the CP-043 commit(s). No migration was added and no data is rewritten; a phone database that gained columns through `create_and_upgrade` keeps them, and the earlier code ignores unknown nullable columns.

## CP-045 — Master plan v1 WP0: embedded without login + five-tab skeleton (unreleased)

- **Date:** 2026-12-13. **Parent:** `b030520` on branch `ccr-271fcf0c-6cx3xu` (the Master plan v1 docs commit, on CP-044). Directive: the owner's «دەست بکە ماستەر پلانی v1» (start Master plan v1), executed per `docs/MASTER_PLAN_V1_EXECUTION.md` §4 WP0. App 0.30.0 (versionCode 4); backend `APP_VERSION` 0.14.0; **no migration, no new dependency, no new route** (route policy unchanged). Embedded flavour only; remote unchanged.
- **Changed:**
  - `backend/app/security/identity.py`: `bootstrap_local_owner()` (sole owner, username `owner`, random `secrets.token_urlsafe(48)` password hashed and discarded; refused once any user exists) and `issue_local_session(device, client)` (refused unless exactly one active owner; refused for an owner with MFA → `IdentityError("mfa_enabled", …, 409)`); the session-creation code extracted into a private `_new_session`, called by both `login` (behaviour unchanged) and `issue_local_session`.
  - `backend/app/embedded.py`: module `local_session(settings)` bootstraps the owner if none exists, mints the session, and audits `identity.bootstrap_local_owner` / `identity.local_session` (actor `embedded`); `Bridge.local_session(home)` returns `{ok, token, username, session_id, expires_at}` as JSON and returns `{ok:false, code, message}` on every failure. The token is never logged.
  - Android: `TokenSource.refresh()` + `AuthInterceptor` re-mint once on a 401 and retry (remote returns null, unchanged); `KeystoreTokenStore` gains `refresher`/`refresh`; `EmbeddedController` auto-signs the owner in on a running start (`mintLocked`/`doMintLocked`/`refreshToken`, `tokenSink`), `sessionReady`/`needsManualSignIn` state; `Runtime.kt`/`ChaquopyBridge` `localSession` + redacting `LocalSessionReply`; `EmbeddedSetupScreen` becomes the no-login gate and `EmbeddedSettingsScreen` holds keys and export/import; `ThanosApp.kt` five-tab bar (`Cmd | Data | Lab | Graph | Improve`), a **More** sheet keeping every old route, and a Settings route fed by the embedded flavour (`LocalEmbeddedSettings`); embedded `RuntimeGate.kt` opens automatically when the session is minted and wires the token store through a Hilt entry point. `versionCode 4`, `versionName 0.30.0`.
  - Tests: `backend/tests/test_wp0_local_owner.py` (7); `EmbeddedControllerTest`, `EmbeddedSetupScreenTest`, `DataPanelScreenTest`, `Fakes` updated to the no-login model; new `app/.../CommandTabsTest.kt`.
  - Docs: `docs/INFINITY_PHONE.md`, `docs/SECURITY_POLICY.md`, `docs/PHASE14_SECURITY_ARCHITECTURE.md`, `docs/DEVELOPMENT_STATUS.md`, `KNOWN_ISSUES.md`, `CHANGELOG.md`, `DEVELOPMENT_JOURNAL.md`, `docs/EXECUTION_JOURNAL.json` (`MP1-WP0` → done, `latest_checkpoint` CP-045), `NEXT_ACTIONS.md`, `docs/NEXT_ACTIONS.md`.
- **Executed (Python 3.13):**
  - `ruff check backend ai scripts research`: All checks passed.
  - `cd backend && pytest -q tests/test_wp0_local_owner.py`: `7 passed`. Related suites `test_embedded_m18.py test_phase14_security.py test_pillar1_phone_data.py test_pillar1_recovery.py`: `48 passed`.
  - full backend suite (no `THANOS_TEST_POSTGRES_URL` in this container, so the PostgreSQL-only cases skip): `874 passed, 13 skipped in 582.43s` (Python 3.13.18).
  - repository checks: `check_docs_consistency.py` → `docs consistent: head 0012_quant_focus, newest checkpoint CP-045`; `check_secrets.py` → clean; `check_module_registry.py` → 15 modules ok.
- **NOT RUN:** Android Gradle build and JVM/Robolectric tests locally (no Android SDK in this container; CI builds and tests both flavours); the phone itself — opening straight to THANOS Command with no login, the 401 re-mint, and the two-factor fallback to the in-app sign-in. The embedded APK build (no NDK here).
- **Recovery:** revert the CP-045 commit(s). No migration and no stored data format changed; an older build simply shows the previous owner-creation gate. The random owner password is never stored, so an existing install keeps its owner and the local session reuses it.

## CP-046 — WP1 — Source ranker and acquire-best
- Scope focus: `research/quant/ranker.py`; `research/quant/engine.py` plan/single-source resolve; `POST /quant/acquire-best` and `GET /quant/acquire-best/status` in `backend/app/api/v1/quant.py`; two route-policy entries; `backend/tests/test_wp1_ranker.py`.
- Executed: Focused pytest 73 passed, 2 skipped (earlier run); route policy + security matrix regenerated.
- CI run: NOT RUN (working tree is uncommitted).
- NOT RUN: Android Gradle compile/JVM/Robolectric tests and UI viewing; real phone; Docker sandbox; PostgreSQL and Redis tests; MT5 and live providers.
- Recovery: revert the working-tree changes; if migration `0013_test_reports` was applied, `alembic downgrade 0012_quant_focus` drops the two test tables (no existing table is changed).

## CP-047 — WP2 — Test bench workflow and immutable hashed reports
- Scope focus: `research/quant/testbench.py`; `QuantTestRow`/`QuantTestReportRow` in `research/quant/store.py`; migration `0013_test_reports`; `quant.test` workflow and `quant.test.run` task; `POST /quant/tests`, `GET /quant/tests`, `GET /quant/tests/{id}`, `GET /quant/tests/{id}/report`, `GET /quant/tests/{id}/trades`, `POST /quant/tests/{id}/reproduce`, `GET /quant/command/summary`; `backend/tests/test_master_plan_v1.py`.
- Executed: Focused pytest `test_master_plan_v1.py`: 10 passed (SQLite, mock transport). Partial acquisition resumes at most three times and stops `data_partial` with no report; a second report for one test is refused.
- CI run: NOT RUN (working tree is uncommitted).
- NOT RUN: Android Gradle compile/JVM/Robolectric tests and UI viewing; real phone; Docker sandbox; PostgreSQL and Redis tests; MT5 and live providers.
- Recovery: revert the working-tree changes; if migration `0013_test_reports` was applied, `alembic downgrade 0012_quant_focus` drops the two test tables (no existing table is changed).

## CP-048 — WP3 — Full metrics, blotter, cost labels, risk limit hits and stress (report only)
- Scope focus: `research/discovery/backtest.py` (spread cost per trade, extended metrics, optional `periods_per_year` with old default kept); `research/quant/report.py` (canonical body, `report_hash`, `deterministic_hash`, replay through `research.trading.risk.evaluate`, bootstrap stress, charts, `spread: unavailable` label, verdict from the Phase 13 ladder only).
- Executed: Focused pytest `test_master_plan_v1.py` passed: extended metrics, default annualisation unchanged, unavailable-spread label, ladder-only verdict, reproduce hash match.
- CI run: NOT RUN (working tree is uncommitted).
- NOT RUN: Android Gradle compile/JVM/Robolectric tests and UI viewing; real phone; Docker sandbox; PostgreSQL and Redis tests; MT5 and live providers.
- Recovery: revert the working-tree changes; if migration `0013_test_reports` was applied, `alembic downgrade 0012_quant_focus` drops the two test tables (no existing table is changed).

## CP-049 — WP4 — Report charts, Command tokens and cards, Result UI and share PNG
- Scope focus: Android source: `CommandApi`, `CommandViewModels`, `CommandHome`, `CommandComponents`, `CommandMotion`, `share_paths.xml`, FileProvider non-exported, `CommandContrastTest`, `CommandUiTest`.
- Executed: NOT RUN: Android compile/JVM/Robolectric tests (no Android SDK/Gradle/JDK in this container). No UI was viewed or screenshotted.
- CI run: NOT RUN (working tree is uncommitted).
- NOT RUN: Android Gradle compile/JVM/Robolectric tests and UI viewing; real phone; Docker sandbox; PostgreSQL and Redis tests; MT5 and live providers.
- Recovery: revert the working-tree changes; if migration `0013_test_reports` was applied, `alembic downgrade 0012_quant_focus` drops the two test tables (no existing table is changed).

## CP-050 — WP5 — Idea Lab hypotheses into the test bench
- Scope focus: `research/quant/strategy_ref.py` resolves a rule spec, a Strategy DNA survivor or a formalized Idea Lab candidate; `strategy_ref` and `idea_candidate_id` accepted by `POST /quant/tests`; tests in `backend/tests/test_master_plan_v1.py`.
- Executed: Focused pytest passed: spec, DNA (`research.strategy(version)`), formalized candidate, unknown → 404, unformalized → 409 `formalize_first`, multiple keys → 400.
- CI run: NOT RUN (working tree is uncommitted).
- NOT RUN: Android Gradle compile/JVM/Robolectric tests and UI viewing; real phone; Docker sandbox; PostgreSQL and Redis tests; MT5 and live providers.
- Recovery: revert the working-tree changes; if migration `0013_test_reports` was applied, `alembic downgrade 0012_quant_focus` drops the two test tables (no existing table is changed).

## CP-051 — WP6 — Programmes require a focus; one-tap focus run; feed picker
- Scope focus: `POST /infinity/programs` requires a focus (409 `no_research_focus`, `details.cta = set_focus`); `POST /infinity/focus-run` idempotent composite (acquire-best, feed and schedule, programme and subscription); `POST /quant/tests` also requires a focus; route-policy entries.
- Executed: Focused pytest passed: no-focus refusal, one-tap run creates acquisition/feed/programme, second call reuses all three (idempotent). Android feed picker NOT RUN.
- CI run: NOT RUN (working tree is uncommitted).
- NOT RUN: Android Gradle compile/JVM/Robolectric tests and UI viewing; real phone; Docker sandbox; PostgreSQL and Redis tests; MT5 and live providers.
- Recovery: revert the working-tree changes; if migration `0013_test_reports` was applied, `alembic downgrade 0012_quant_focus` drops the two test tables (no existing table is changed).

## CP-052 — WP7 — Knowledge graph API and Graph tab
- Scope focus: `test_report` added to `research/amqi_x/knowledge.py` `KINDS`; `export_graph` in `research/infinity/graph.py` (filter robust/rejected/user/system, deterministic nodes by created_at+id, typed edges, contradictions, limit ≤ 300); `GET /infinity/graph`; Android Graph tab source.
- Executed: Focused pytest passed: filters, deterministic order, limit, contradiction nodes/edges, invalid filter → 400. Android NOT RUN.
- CI run: NOT RUN (working tree is uncommitted).
- NOT RUN: Android Gradle compile/JVM/Robolectric tests and UI viewing; real phone; Docker sandbox; PostgreSQL and Redis tests; MT5 and live providers.
- Recovery: revert the working-tree changes; if migration `0013_test_reports` was applied, `alembic downgrade 0012_quant_focus` drops the two test tables (no existing table is changed).

## CP-053 — WP8 — Improve loop
- Scope focus: `research/infinity/improve_loop.py`: append-only `test_report` knowledge record per report, negative knowledge mirror for rejected reports (idempotent by deterministic hash); `GET /infinity/improve/summary` (failures, negative knowledge, eligible parents via the M15 gate, open M16 proposals, `mutation.allowed` only with a robust parent); `on_report` hook in `backend/app/main.py`; route-policy entry.
- Executed: Focused pytest passed: record written once, rejected report mirrored to negative knowledge, summary shape, mutation disabled without a robust parent, no patch applied. M16 Docker sandbox gate NOT RUN (no Docker).
- CI run: NOT RUN (working tree is uncommitted).
- NOT RUN: Android Gradle compile/JVM/Robolectric tests and UI viewing; real phone; Docker sandbox; PostgreSQL and Redis tests; MT5 and live providers.
- Recovery: revert the working-tree changes; if migration `0013_test_reports` was applied, `alembic downgrade 0012_quant_focus` drops the two test tables (no existing table is changed).

## CP-054 — WP9 — Phone polish and one version source
- Scope focus: App 0.33.0 (versionCode 7) and backend `APP_VERSION` 0.33.0; `scripts/check_docs_consistency.py` now fails unless both versions match; Android Settings/status source (`EmbeddedSettingsScreen` (PR #55), `CommandHome`, `CommandLabScreen`, `CommandImproveScreen`, `CommandOnboarding`, `QuantLabScreen`, `SecurityCenterScreen`).
- Executed: Backend focused tests passed (`test_release_guards.py` checks docs consistency once docs are updated). Android compile/JVM tests NOT RUN.
- CI run: NOT RUN (working tree is uncommitted).
- NOT RUN: Android Gradle compile/JVM/Robolectric tests and UI viewing; real phone; Docker sandbox; PostgreSQL and Redis tests; MT5 and live providers.
- Recovery: revert the working-tree changes; if migration `0013_test_reports` was applied, `alembic downgrade 0012_quant_focus` drops the two test tables (no existing table is changed).

## CP-055 — WP10 — Motion, empty states, onboarding, final docs and CI (folded delivery)
- Scope focus: Master Plan v1 WP1–WP10 changes on top of PR #55 WP0: backend WP1–WP3, WP5–WP9 and Android WP4/WP9/WP10 source; `docs/QUANT_LAB.md` §17–§18, `docs/INFINITY_PHONE.md`, `docs/API_CONTRACTS.md`, `docs/PHASE14_API_SECURITY_MATRIX.md` (426 entries), `docs/DEVELOPMENT_STATUS.md`, `KNOWN_ISSUES.md`, `CHANGELOG.md`, `DEVELOPMENT_JOURNAL.md`, `docs/EXECUTION_JOURNAL.json`, `NEXT_ACTIONS.md`, `PROJECT_MEMORY.md`, `docs/RELEASE_READINESS.md`, `docs/MODULE_REGISTRY.md`, `docs/SECURITY_POLICY.md`, `docs/PHASE14_SECURITY_ARCHITECTURE.md`.
- Executed: On this branch (rebased onto PR #55 WP0): focused pytest `test_master_plan_v1.py`, `test_wp1_ranker.py`, `test_wp0_local_owner.py`, `test_infinity_m10.py`, `test_infinity_m20.py`, `test_infinity_m25_api.py`, `test_infinity_m27.py`, `test_release_guards.py`, `test_migrations.py` → 82 passed, 2 skipped; ruff clean; docs consistency, security matrix `--check` (426 entries), secret scan, module registry and Android structure checks passed. Earlier focused checks: `test_master_plan_v1.py` 10 passed, `test_infinity_m27.py` + `test_phase14_security.py` + PR #55 `test_wp0_local_owner.py` + `test_wp1_ranker.py` 50 passed; security matrix regenerated (426 entries). Full backend suite in this container (Python 3.12 `.venv`, SQLite, mock transport): `885 passed, 4 failed, 16 skipped in 772.99s`; the 4 failures were stale route-count/focus assertions in `test_infinity_m10.py`, `test_infinity_m20.py` and `test_infinity_m25_api.py`, updated and re-run (`4 passed` in 9.69s). Docs consistency, security matrix `--check`, secret scan, module registry, Android structure check and `ruff check backend ai scripts research` passed. NOT RUN: Android Gradle compile/JVM/Robolectric tests, a real phone, Docker sandbox, PostgreSQL, Redis, MT5, live providers, CI.
- CI run: NOT RUN (working tree is uncommitted).
- NOT RUN: Android Gradle compile/JVM/Robolectric tests and UI viewing; real phone; Docker sandbox; PostgreSQL and Redis tests; MT5 and live providers.
- Recovery: revert the working-tree changes; if migration `0013_test_reports` was applied, `alembic downgrade 0012_quant_focus` drops the two test tables (no existing table is changed).

## CP-056 — Market science knowledge, point-in-time fundamentals, reasoning engine, extended metrics
- Scope focus: `research/knowledge/{catalog,documents,fundamentals,reasoning}.py` (nine-domain catalogue of 112 entries; append-only hash-chained knowledge documents with point-in-time reads, search, contradictions, outdated detection; fundamentals point-in-time gate; 11-section reasoning engine with observation-derived questions and no trade instruction); `research/discovery/features.py` (causal MACD, Bollinger, ROC, OBV, UTC-day VWAP); `research/discovery/backtest.py` and `research/quant/report.py` (`annualized_return`, `calmar`, `max_consecutive_wins`, per-trade and total `slippage_cost`); `backend/app/services/knowledge_runtime.py`, `backend/app/api/v1/{knowledge,reasoning,router}.py`, `backend/app/config/settings.py` (`THANOS_KNOWLEDGE_PATH`), `backend/app/main.py`, `backend/app/security/route_policy.py` (10 entries); `backend/tests/test_knowledge_system.py` (15 tests); route-count updates in `test_infinity_m10.py`, `test_infinity_m20.py`, `test_infinity_m27.py`; docs `docs/MARKET_SCIENCE_KNOWLEDGE.md`, `docs/MASTER_INTELLIGENCE_GAP_REPORT.md`, `docs/PHASE14_API_SECURITY_MATRIX.md` (436 entries), `docs/API_CONTRACTS.md`, `docs/DEVELOPMENT_STATUS.md`, `CHANGELOG.md`, `KNOWN_ISSUES.md`, `DEVELOPMENT_JOURNAL.md`, `docs/EXECUTION_JOURNAL.json`, `NEXT_ACTIONS.md`, `PROJECT_MEMORY.md`, `CHECKPOINTS.md`.
- Executed: Full backend suite in this container (Python 3.12 `.venv`, SQLite only, mock transport): `1 failed, 903 passed, 16 skipped in 745.62s`; the single failure was the stale M10 policy-count assertion (the 10 new `/knowledge` and `/reasoning` routes), fixed by adding those prefixes to the later-route exclusion list and re-run: `1 passed in 3.62s`. Focused: `tests/test_knowledge_system.py` → 15 passed in 4.73s; `test_knowledge_system.py` + `test_phase08.py` + `test_master_plan_v1.py` → 66 passed in 27.88s; focused batch of 11 test files → 160 passed, 2 skipped, 2 failed in 160.09s (stale M20 and M27 policy-count assertions, updated and re-run → 2 passed in 4.28s). `ruff check backend ai scripts research` clean; docs consistency, security matrix `--check` (436 entries), secret scan, module registry and Android structure checks passed. No migration or database schema change. NOT RUN: Android Gradle/JVM/Robolectric tests and UI viewing, a real phone, Docker sandbox, PostgreSQL, Redis, MT5, live providers, CI.
- CI run: NOT RUN (branch `master-intelligence-cp056` was not pushed; commit created after this entry).
- NOT RUN: Android Gradle compile/JVM/Robolectric tests and UI viewing; real phone; Docker sandbox; PostgreSQL and Redis tests; MT5 and live providers.
- Recovery: revert the working-tree changes; no migration was added, so no database downgrade is needed. If `THANOS_KNOWLEDGE_PATH` was set, the knowledge base is a separate JSON-lines file and is not touched by the code rollback.

## CP-057 — Visual Universe: one theme, shared primitives, adaptive shell, command access, visual audit
- Scope focus: Android only, based on merged `main` `4ff67ac` (CP-056), branch `visual-universe-cp057`; no backend, route, testTag or feature change; no new dependency; live trading stays hard-disabled. `ThanosTheme` delegates to `InfinityTheme` (dark Command Desk palette, typography, shapes, motion; `teal` added; `LocalContentColor` light default). New `VisualUniverse.kt` (`AiCoreState` 14 states, `deriveAiCoreState`, `deriveAiCoreStateForRuns`, `ThanosCore`, `AiCoreBadge`, 25 `ThanosGlyph` line icons, `ScreenHeader`, `ActionTile`). `ThanosCore` animates only for an active state with lifecycle STARTED and reduced motion off; `Completed` is one-shot; determinate rings need a real progress value. `AiChatApi` calls the existing `POST /api/v1/ai/chat`. `CommandAccessSheet` opens 17 real screens and sends free text to `/ai/chat` with busy, cancel, error (input kept) and read-only answer states. `ThanosApp` gets adaptive rail (>= 600 dp) / bottom bar shell, top bar, status row, alerts and onboarding root. Restyled screens: Command Center hero/shortcuts, More, Lab, Improve, Pending destinations, Dashboard, Agent Center, Memory Center, Research Center, Workflows, Engineering Center, and the Infinity shell header/rail. Audit, gaps and screenshots: `docs/VISUAL_UNIVERSE_AUDIT.md`.
- Executed: Local toolchain JDK 17, Gradle 8.11.1, Android SDK 35. Final combined command in `android/`: `$GRADLE :core:design:testDebugUnitTest :core:network:test :feature:command:testDebugUnitTest :feature:infinity:testDebugUnitTest :feature:embedded:testDebugUnitTest :app:testRemoteDebugUnitTest :domain:test :data:test :app:assembleRemoteDebug --no-daemon` → BUILD SUCCESSFUL, 325 tests, 0 failures (core:design 7, core:network 127, feature:command 24 incl. 5 screenshot renders, feature:infinity 43, feature:embedded 32, app 11, domain 50, data 31), APK `android/app/build/outputs/apk/remote/debug/app-remote-debug.apk` (13,939,775 bytes). New tests: `VisualUniverseTokensTest` (4), `VisualUniverseUiTest` (8), `VisualUniverseScreenshotTest` (5), `ShellStatusTest` (4), `AiChatApiTest` (3); `CommandContrastTest` extended with teal. Screenshots written to `docs/visual/` (411 × 915 dp, xhdpi, fixture state, Robolectric native graphics). Repository checks passed: `check_docs_consistency.py` (head `0013_test_reports`, newest CP-057), `check_secrets.py` (clean), `check_module_registry.py` (15 modules), `check_android_structure.py` (12 paths; no compile).
- CI run: NOT RUN (branch not pushed).
- NOT RUN: real phone/emulator UI, Android instrumented tests, `assembleEmbeddedDebug`, TalkBack/font-scale checks, expanded (rail) layout screenshot, backend suite (unchanged), Docker sandbox, PostgreSQL, Redis, MT5, live providers.
- Recovery: revert the working-tree changes on branch `visual-universe-cp057`; no migration, backend file or dependency was changed. `docs/visual/*.png` are test artefacts and can be deleted.
- Not done (do not report as complete): Market Intelligence, Quant Lab, Trading Center and Security Center screen bodies keep raw styling; no Android screens for AI Reasoning Center, Knowledge documents, Risk Center, Walk-forward Lab, Experiment Archive, System Diagnostics, Market watchlist, Instrument detail or full OHLCV chart; no light theme; no splash.
