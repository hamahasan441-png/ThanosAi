# Security policy

## Principles

- Fail closed. A missing approval is a denial.
- Secrets stay in the environment or a platform secret store. They are not committed, logged, or put in the Android APK.
- The backend is the trust boundary. The phone is not allowed to declare that a tool may run or that an order may be sent.
- Autonomy increases only with a recorded permission. Phase 01 has no tool runner and no order sender.

## Permissions

Since Phase 14 (0.14.0), every route except `/health`, `/ready`, `POST /identity/login` and the non-production OpenAPI docs requires a bearer session or a service token, and a permission from `backend/app/security/rbac.py`. Roles:

| Role | Can do |
| --- | --- |
| observer | Read research, agents, memory, web, engineering, workflows, trading and governance. No mutation. |
| researcher | Observer, plus research and data work, model calls, agent runs, memory writes, web fetches, workflow runs, strategy registration and simulation. |
| operator | Observer, plus workflow runs and approvals, paper trading, simulation, engaging trading and agent kill switches, security overview, incidents, and reading recovery. |
| administrator | The operational permissions, including user management, audit, recovery runs and backups. Not the owner-only permissions. |
| owner | Everything, including the owner-only permissions: `security:admin`, `governance:manage`, `trading:risk`, `trading:kill_release` and `trading:governance`. |

Invariants that bind every role, the owner included:

- **Live trading and orders:** nobody can enable live trading or place an order. No such permission or route exists.
- **Audit:** nobody can disable or edit the audit trail.
- **Self-change:** nobody can change their own role.
- **Rank:** only the owner can grant a role at or above their own rank.
- **Last owner:** the last active owner cannot be demoted or disabled.
- **Service tokens:** they never hold `security:admin`, `identity:manage`, `governance:manage`, `trading:risk`, `trading:kill_release` or `engineering:approve`.

Agents are not users. They are governed by `docs/PHASE14_AGENT_GOVERNANCE.md`.

The per-route table is `docs/PHASE14_API_SECURITY_MATRIX.md`. A route without a policy is refused, and a test fails the build.

## Secrets

- Name variables `THANOS_...`. Provider keys are referenced by `ProviderConfiguration.api_key_env`, which must match `[A-Z][A-Z0-9_]{0,79}`.
- Logs pass through `redact` for assignment-shaped secrets, including a single Bearer token.
- Readiness and health must not echo the database URL. A test covers the verbose health response.
- `.env` is gitignored. `.env.example` contains the placeholder `change-me` only.

## Isolation

- Live trading is a startup error if enabled.
- Android cleartext is allowed only in debug builds, and only to `10.0.2.2`, `localhost` and `127.0.0.1` (network security config).
- The HTTP client refuses public `http://` URLs and URLs with usernames.
- Redis in Compose is unauthenticated and unpublished. Production must set a password and a network policy before Redis is reachable.
- Postgres is unpublished on the host. The password comes from `POSTGRES_PASSWORD`.
- Alembic refuses to run without `THANOS_DATABASE_URL`.
- No shell tool, browser, or MCP server is installed.

## Approvals required later

- First live order: explicit operator act, configured limits, and a second check that is not the strategy that proposed the order.
- Agent write to a repository: human approval, a branch, and tests.
- Security policy edits: reviewed change, not an agent commit to `main`.
- Any self-modification of this file: same rule. The program must not rewrite it.

## Rate limiting, SSRF, sandbox

Rate limiting is implemented since Phase 14: per client IP for unauthenticated requests (`THANOS_RATE_LIMIT_AUTH_PER_MINUTE`) and per identity (`THANOS_RATE_LIMIT_PER_MINUTE`). The counters are in process memory, so each API replica limits on its own. Put a shared limiter at the reverse proxy before running several replicas.

SSRF refusal for `web.fetch` exists since Phase 06 (`docs/WEB_INTELLIGENCE.md`).

## Engineering engine (Phase 07)

- Generated code runs only in Docker with no network, no capabilities, a read-only root, uid 65534, and resource limits (`docs/CODING_SANDBOX.md`). Without Docker, execution is blocked and tests are `not_run`. A plain subprocess is never called a sandbox.
- The agent never receives the Docker socket, host secrets, or the source checkout. Only the task workspace is mounted.
- Registration is confined to `THANOS_ENGINEERING_ROOTS`. Paths are resolved inside the workspace; `..`, absolute paths, `.git`, and symlink escapes are refused.
- Git runs with hooks, fsmonitor, ssh, the ext protocol, credential helpers, external diff, and textconv disabled. The engine never pushes, force-pushes, deletes branches, or rewrites history. Writes to the source happen only through an approved `apply_to_source`, which refuses a dirty tree and never commits.
- Changes to protected paths (this file, `AGENTS.md`, CI workflows, settings, routing, the tool gateway, the engineering review/sandbox/path/git modules, Docker files, `.env`) are critical review findings. They block the checkpoint until an operator accepts them.
- Deleting a file needs an explicit `allow_delete` or an approved `delete` request.
- Dependencies are assessed, never installed. `approved` is always false in the record.
- Approvals are not authenticated in this build. Do not expose the engineering API beyond localhost until Module 13 adds authentication.

## Workflow engine (Phase 10)

- A workflow definition is data. It names registered task ids. The engine never imports modules or evaluates code or shell from a definition, and conditions use a fixed operator table.
- The task registry refuses these permissions: `trading`, `order_execution`, `broker_settings`, `shell`, `code_execution`, `source_write`, `git_push` and `security_policy`. No workflow task can place an MT5 order, change broker settings, run code outside the Phase 07 sandbox, write or push source, or change this policy. `engineering.review` is a preview only.
- `memory.add` requires an approval. An approval binds an `action_hash` of the execution, version hash, step, attempt, task, resolved inputs and spec. A decision for a changed action is refused as stale.
- Approvals, operator resolution of uncertain steps, and signal publishing are accepted only from loopback or `THANOS_WORKFLOW_TRUSTED_NETWORKS`. That restriction is not authentication. The approver name is recorded as `unauthenticated:<name>@<ip>`. Do not expose `/api/v1/workflow-*` beyond a trusted network until Module 13 adds authentication and RBAC.
- Inputs whose keys look like secrets are refused, and stored payloads are redacted. Do not put credentials in workflow inputs. Adapters read keys from settings.
- The Compose `worker` service runs with `THANOS_SANDBOX_RUNTIME=disabled` and has no Docker socket and no published port.
- Redis has no password on the internal Compose network. Do not publish its port. Production Redis needs authentication (Module 13).
- Event chains deeper than 3, a workflow triggering itself, and subscriptions over `max_per_hour` are refused.

## Quantitative research lab (Phase 11)

- Acquisition hosts are fixed in provider declarations (`data-api.binance.vision`, `datafeed.dukascopy.com`). URLs are built from templates. No route accepts a URL, so there is no arbitrary fetch or SSRF path.
- MT5 data enters only as CSV files directly inside `THANOS_QUANT_IMPORT_PATH`. Names with path components, symlinks and anything outside the folder are refused. There is no MT5 terminal connection and no order path.
- Raw files are write-once and verified by SHA-256 on every read. Provenance rows cannot be updated.
- Limits:
  - concurrent acquisitions and runs (each at most 8);
  - bars per acquisition and raw megabytes;
  - units, grid variants, Monte Carlo runs and bars per experiment;
  - time per workflow batch;
  - multi-market at most six series and 100,000 bars.
- Experiments run declared strategy specs through the Phase 08 backtester. No route accepts Python, shell or arbitrary code.
- Acquisition create, cancel and resume, experiment run, and run cancel are accepted only from loopback or `THANOS_WORKFLOW_TRUSTED_NETWORKS`. That is not authentication. Do not expose `/api/v1/quant` beyond a trusted network until Module 13 adds authentication and RBAC.
- No provider in this build needs a key. A future key belongs in settings, never in a request or a stored record.

## AMQI X (Phase 12)

- Research runs without any model provider. `research/amqi_x/` imports no provider SDK and no gateway module, and a test checks this.
- A model may only narrate a stored record, through the Module 02 registry and the configured provider and model. The route is checked before and after the call; it is never switched silently. The narration is checked for numbers the record does not hold and for promotional phrases. It never changes a record.
- Records, lineage, transitions, trials, holdout reads and decisions are immutable rows, refused on UPDATE or DELETE. Each record carries a SHA-256 that `verify` recomputes.
- Studies run fixed engines over stored bars. No route accepts code, a URL or a file path. Programs are Phase 10 workflow executions with permission `research_compute` and no external access.
- Limits:
  - active programs, set by `THANOS_AMQI_MAX_PROGRAMS`;
  - studies per program;
  - seconds per worker call;
  - bars per dataset;
  - matrix-profile windows;
  - hypotheses;
  - evolution population and generations;
  - a time-machine window.
- Program create and controls, and saving a synthetic series, are accepted only from loopback or `THANOS_WORKFLOW_TRUSTED_NETWORKS`. That is not authentication. Do not expose `/api/v1/amqi` beyond a trusted network until Module 13.
- No result is a trade instruction. Strategy candidates are research records; nothing is promoted to paper or live trading.

## Trading and MT5 (Phase 13)

- **Live trading.** It stays hard-disabled: the settings validator refuses `THANOS_LIVE_TRADING_ENABLED=true`. There is no broker order path in the backend. The MQL5 EA contains no `OrderSend` or `CTrade`, and a test checks that. No eligibility state permits live trading; the top state is `human_review_required`.
- **Workflow permissions.** The new permission `paper_trading` covers simulated fills only. `trading`, `order_execution` and `broker_settings` stay forbidden for every task.
- **Bridge authentication:**
  - every message is HMAC-SHA256 signed with `THANOS_MT5_BRIDGE_SECRET` (a SecretStr, at least 16 characters, never logged or returned);
  - the request must come from loopback or a trusted network;
  - the terminal must be paired by an operator;
  - stale, replayed and out-of-order messages are refused and counted.
- **Exposure.** The bridge is not an internet endpoint. Keep the backend and the terminal on one host or a private network.
- **Credentials.**
  - The account login is sent only as a keyed hash.
  - The Android app stores no broker credential.
  - No API response includes a secret, password, login or terminal path.
- **Risk limits.**
  - They are versioned, immutable, range-checked and all required; a missing limit rejects every order.
  - Only the trusted API changes them, with a reason. A model or research agent cannot.
  - Every risk decision, kill-switch change, paper control and eligibility change is written to an append-only hash-chained journal.
- **Recovery and audit.**
  - Trade events, eligibility events, holdout access and messages are append-only. UPDATE and DELETE are refused.
  - Paper recovery replays deterministically from saved state and never invents positions.

## Security and governance (Phase 14)

- **Earlier phases.** The trusted-network notes in the Phase 07, 10, 11 and 12 sections above describe the state before Phase 14. Those routes now also need authentication and a permission. The trusted-network check now applies only to the MT5 bridge and to local development with `THANOS_AUTH_MODE=disabled`. An authenticated user with the right permission is trusted from any address.
- **Fail closed.**
  - `THANOS_AUTH_MODE=enforced` is the default, and production refuses `disabled`.
  - Without a security database, enforced routes answer 503.
  - A tampered agent policy row refuses the agent.
  - Unconfigured backups answer `not_configured`.
- **Secrets.**
  - `THANOS_SECRET_KEYS` holds AES-256-GCM keys and is required in production. Generate a key with `python -m app.security.cli generate-key`.
  - Rotation: add the new key first, call `POST /api/v1/security/keys/rewrap`, then remove the old key, but only once no retained backup needs it.
  - Session and service tokens are stored as SHA-256 hashes. TOTP and MT5 key secrets are encrypted.
  - One-time secrets are never stored in idempotency records.
- **Never logged:** passwords, API keys, access tokens, HMAC keys, recovery codes, full provider payloads. Redaction applies to logs, audit summaries, incident evidence and outbound prompts. A test asserts it.
- **MT5 bridge.** Signature v2 with per-terminal keys, a nonce and a time window. v1 (`THANOS_MT5_LEGACY_V1`) is refused in production.
- **Android.** No secret is stored in the APK. The session token is encrypted with an AndroidKeyStore key. Release builds allow no cleartext, backups are excluded, and `FLAG_SECURE` is set.
- **Embedded local owner (Master plan v1 WP0, 0.30.0).** The phone app has no login, but authentication is not disabled. The single-user embedded backend bootstraps the sole owner with a random, unusable password (hashed and discarded) and mints a normal session **in process** through the Chaquopy bridge (`embedded.local_session` → `IdentityService.bootstrap_local_owner` / `issue_local_session`, which shares `login`'s session code). `auth_mode` stays `enforced`; there is **no** HTTP route that mints a session without credentials, so an unauthenticated call to loopback is still 401, and other apps on the phone cannot get a session. The local session is refused (and the in-app password sign-in is used) when the owner has MFA or when more than one account exists. The token is returned to the app once and never logged. Remote builds are unaffected.
- **Self-healing.** Only allowlisted, idempotent, bounded actions can run (`docs/PHASE14_BACKUP_RECOVERY.md`). No action changes security, permissions, authentication, audit, code, installed software, trading rules or evidence, and none runs a shell.
- **Incidents.** See `docs/PHASE14_INCIDENT_RESPONSE.md`. The notifier only writes to the log; connect a pager before relying on it.
- **Threat model.** See `docs/PHASE14_THREAT_MODEL.md`.

## Recovery

- **Code:** `git revert` the offending commit. Do not force-push `main` as a cleanup.
- **Database:** encrypted backups with verification and isolated restore tests (`POST /api/v1/recovery/backups`). A real restore is a manual procedure (`docs/PHASE14_BACKUP_RECOVERY.md`) and is never an automatic action. Copy the backup volume off the host.
- **Secrets:** rotate the environment value, and rewrap as described above. Nothing in git should need rotation because of this phase.

## Reporting

Do not open a public issue that contains a live secret. Rotate first, then describe the location.

## Master Plan v1 routes (CP-055)

The 7 new quant routes and 3 new infinity routes have explicit route-policy entries (426 total) and the Phase 14 security matrix is regenerated: reads are `research:read`, writes are `research:write` with loopback-only / authenticated rules, and no route is exempt. Live trading remains hard-disabled; no order route exists. The embedded local-owner session is unchanged from WP0 (PR #55).
