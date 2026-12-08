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

Not implemented. They are listed under Module 13 so they are not forgotten. Do not add a middleware that returns 200 and claims to rate-limit.

## Recovery

- Code: `git revert` the offending commit. Do not force-push `main` as a cleanup.
- Database: no backup job exists. Before production data, add a documented dump and a restore drill. Phase 01 has no data to back up.
- Secrets: rotate the environment value. Nothing in git should need rotation because of this phase.

## Reporting

Do not open a public issue that contains a live secret. Rotate first, then describe the location.
