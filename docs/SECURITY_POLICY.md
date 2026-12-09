# Security policy

## Principles

- Fail closed. A missing approval is a denial.
- Secrets stay in the environment or a platform secret store. They are not committed, logged, or put in the Android APK.
- The backend is the trust boundary. The phone is not allowed to declare that a tool may run or that an order may be sent.
- Autonomy increases only with a recorded permission. Phase 01 has no tool runner and no order sender.

## Permissions

No user accounts and no RBAC exist yet. There is one implicit local operator. That is acceptable only while the API exposes health and readiness and does not mutate user data.

Future roles, not implemented:

- Owner: policy, secrets, live-trading arming
- Operator: research and paper trading
- Agent: tool calls inside an allowlist
- Viewer: read-only

## Secrets

- Name variables `THANOS_...`. Provider keys are referenced by `ProviderConfiguration.api_key_env`, which must match `[A-Z][A-Z0-9_]{0,79}`.
- Logs pass through `redact` for assignment-shaped secrets, including a single Bearer token.
- Readiness and health must not echo the database URL. A test covers the verbose health response.
- `.env` is gitignored. `.env.example` contains the placeholder `change-me` only.

## Isolation

- Live trading is a startup error if enabled.
- Android cleartext is debug-manifest only.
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

Rate limiting is not implemented. It is listed under Module 13 so it is not forgotten. Do not add a middleware that returns 200 and claims to rate-limit.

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

## Recovery

- Code: `git revert` the offending commit. Do not force-push `main` as a cleanup.
- Database: no backup job exists. Before production data, add a documented dump and a restore drill. Phase 01 has no data to back up.
- Secrets: rotate the environment value. Nothing in git should need rotation because of this phase.

## Reporting

Do not open a public issue that contains a live secret. Rotate first, then describe the location.
