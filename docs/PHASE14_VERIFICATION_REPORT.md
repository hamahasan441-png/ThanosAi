# Phase 14 verification report

Starting point: `main` at `60252d5`. Work branch: `ccr-f4dff11e-himdw7`. Every result below was produced in this session's container. Nothing marked NOT RUN was executed. Phase 14 is **not** 100% verified: the gaps are listed at the end and in `KNOWN_ISSUES.md`.

## Backend

| Check | Command | Result |
| --- | --- | --- |
| Lint | `ruff check backend ai scripts research` | All checks passed |
| Full suite with real PostgreSQL 16 | `cd backend && THANOS_TEST_POSTGRES_URL=... pytest -q` | **441 passed, 1 skipped, 1 warning in 249.94s (0:04:09)** (final run, after the last code change; an earlier run gave 440 passed, 1 skipped, 2 warnings in 204.10s) |
| Skipped test | `tests/test_phase07.py:483` | "docker daemon or sandbox image unavailable". This is the Phase 07 sandbox container test. The container has no Docker daemon. |
| Warning | | The Starlette `httpx` test-client deprecation notice (a dependency, not a product defect). The Pydantic `model_fields` deprecation seen in the earlier run was fixed in the Phase 14 test. |

### Phase 14 tests

There are 81 tests in 6 files.

| File | Tests | Covers |
| --- | --- | --- |
| `test_phase14_security.py` | 19 | crypto, the TOTP RFC 6238 vector, SecretBox rotation and tamper, redaction, RBAC/ABAC, sessions (TTL, idle, revoke), lockout, MFA and recovery codes, user lifecycle, service tokens, audit chain edits/gaps/duplicates/reordering, concurrent audit writers, incident detectors, production settings, key generation |
| `test_phase14_api.py` | 18 | route inventory equals the policy table; 401 on every one of 315 authenticated routes; more than 200 role denials; service-token scope; login, logout and monitoring; escalation; idempotency; failed handlers; per-identity rate limit; 413 (content-length and chunked); CORS and headers; production docs off and HSTS; fail-closed without a DB; mutation audit; bridge v2 replay, staleness, revocation, terminal binding, v1 refused and untrusted network; decisions recorded under the authenticated identity |
| `test_phase14_governance.py` | 18 | prohibited operations; narrow-only policies; a tampered policy fails closed; human-only expiring grants; kill switches and budgets; governor on every model call and every workflow claim; tool proposals as data; injection; breakers; trading governance; DB tampering detection; evidence gates; live trading blocked by config, roles, routes, agents, workflows and the bridge; source scan for order code |
| `test_phase14_recovery.py` | 10 | recovery registry rules, bounds, incidents, `outcome_uncertain`, automatic periods; encrypted backups, tamper and foreign key, pruning, not_configured; the trading and dataset backup sources; the recovery and backup API |
| `test_phase14_adversarial.py` | 14 | Hypothesis property and fuzz tests: forged tokens, wrong passwords, unknown-user timing, bridge header fuzz, signed-body bit flips, tool-proposal fuzz, redaction, SecretBox bit flips, audit hash per field, login and raw body fuzz (never 500), injection, traversal and deep nesting, token-kind binding, no secrets in logs |
| `test_phase14_postgres.py` | 2 | `0008` → seed → `0009` keeps data (18 `sec_` tables); identity, concurrent audit, append-only triggers, agent kill, backup and restore test on PostgreSQL; downgrade to `0008` and upgrade again; clean install to head with the triggers |

Earlier-phase tests run with `THANOS_AUTH_MODE=disabled` (set in `backend/tests/conftest.py`). Their assertions are unchanged: they check behaviour, and the Phase 14 files check access control in enforced mode. One earlier assertion changed meaning on purpose: a Phase 13 bridge request from an untrusted address now answers 403 in every mode, where it was 401 before.

## Migrations

`0009_security` adds 18 tables and, on PostgreSQL, the append-only triggers on `sec_audit` and `sec_evidence`. It was tested on:

- a clean PostgreSQL 16 database, to head;
- PostgreSQL 16 from `0008` with seeded Phase 13 data, which was kept;
- a PostgreSQL downgrade to `0008` and upgrade again;
- SQLite, through the ORM `create_all` path the tests use.

It was **not** run against an existing production deployment, because none was available.

## Static analysis and scans

| Check | Result |
| --- | --- |
| bandit 1.9.4, `-r backend/app ai research -ll` | 5 findings at medium or high, **all pre-existing (Phase 07)**: `ai/engineering/sandbox.py:68,74,77` (B103: chmod 0o777/0o666 on the sandbox share, which sits under a private 0700 base, so other users cannot reach it); `ai/engineering/sandbox.py:113` (B108: a `/tmp` tmpfs mount spec inside the sandbox container); `ai/engineering/gitops.py:42` (B108: a `HOME` fallback string). They were reviewed and recorded in `.bandit-baseline.json`. CI fails on any new medium or high finding. **0 medium or high findings in Phase 14 code.** |
| bandit low severity in `backend/app/security` | B101 asserts (type narrowing only; the 503 gate runs before any handler), B105 false positives on the strings `"bearer"` and `"scrypt"`, and B112 `try/except/continue` in retry loops |
| pip-audit 2.x, `--skip-editable` | "No known vulnerabilities found". The local package `thanos-ai-backend` is skipped as editable. |
| Secret scan | `python scripts/check_secrets.py`: clean |
| Module registry | `python scripts/check_module_registry.py`: ok, 15 modules |
| Compose | `docker compose --env-file .env.example -f infrastructure/docker/compose.yaml config`: exit 0. It renders `THANOS_AUTH_MODE=enforced`, the backup volume and the key passthrough. The image was **not** built, because the container has no Docker daemon. |

## Android

These ran at commit `d1665b3`. Android sources are unchanged since then.

| Check | Result |
| --- | --- |
| `gradle :domain:test :core:network:test` (offline, JDK 17) | Passed. `core:network` has 51 tests, including `SecurityApiTest` with 7. |
| `gradle :app:assembleDebug` | Succeeded. |
| `gradle :app:assembleRelease` | **NOT RUN to completion.** The offline dependency cache lacks `androidx.core:core:1.13.1`. The merged release manifest was inspected instead: `usesCleartextTraffic=false`, with the main network security config. |
| Device or emulator UI | **NOT RUN.** No emulator in this container. |

## Trading safety proof

Live trading cannot be enabled by any path in this build. The tests in `test_phase14_governance.py` check each path:

- **Configuration:** `THANOS_LIVE_TRADING_ENABLED=true` fails settings validation, so the process does not start.
- **Roles:** no role or permission names live trading. `PROHIBITED_OPERATIONS` contains `trading.live`, `trading.live_permission`, `mt5.orders`, `strategy.promote_live` and `kill_switch.bypass`.
- **Routes:** no route places an order or enables live mode. The route inventory test would catch a new one.
- **Agents and workflows:** governance refuses prohibited operations before any lookup, and no workflow task declares one.
- **Bridge:** the bridge's request types and message kinds contain no order placement. They carry telemetry only; `orders` is a read-only report of existing pending orders.
- **Source:** the EA source contains no `OrderSend`, `OrderSendAsync`, `CTrade`, `PositionOpen` or `PositionClose`. A scan of `ai/`, `backend/app/` and `research/` Python finds no `order_send`, `OrderSend`, `mt5.order_` or `MetaTrader5`.

## What is not verified

- A real MT5 terminal and the EA's v2 signing in MetaTrader. Only signed HTTP requests were tested.
- The Android UI on a device, the Keystore on hardware, and the release build (see above).
- A Docker image build and a Compose stack start in this session. CI runs the image build.
- Multi-replica behaviour. Rate limits and circuit breakers are per process.
- An external incident notifier. Incidents are only logged.
- A real disaster-recovery restore into PostgreSQL. Only restore tests into temporary SQLite were run, plus the PostgreSQL backup path.
- The Phase 07 Docker sandbox test, which was skipped here.
- CI on the pushed branch. Report it as pending until the run finishes.
