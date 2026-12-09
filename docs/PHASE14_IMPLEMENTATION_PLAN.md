# Phase 14 implementation plan

Starting point: `main` at `60252d5` (Phase 13 merged as PR #30). CI on that commit passed all five checks: backend-tests, secret-scan, compose-config, android-jvm and android-assemble.

## Audit findings (before Phase 14)

- **270 HTTP routes** (125 mutations) across 13 routers. There is no authentication.
  - 30 mutations were limited to loopback or `THANOS_WORKFLOW_TRUSTED_NETWORKS` (in amqi, quant, trading and workflows). That is trust by network location, which this phase must not rely on.
  - The other mutations, including engineering runs, memory import and delete, and web fetch, had no caller check at all.
- **Privileged operations:**
  - engineering source apply and rollback, and sandbox runs;
  - workflow approvals, uncertain-step resolution and dead letters;
  - trading kill switch, risk profiles, MT5 pairing, strategy evaluation and paper control;
  - AMQI and quant program controls;
  - memory import, export and delete.
- **MT5 bridge:** a single shared HMAC secret (`THANOS_MT5_BRIDGE_SECRET`) with no key id, no timestamp window and no nonce. Replay was refused only by per-session sequence numbers. There was no per-terminal key, rotation or revocation.
- **Agents:**
  - Phase 04 tools have static permissions (`DENIED` for shell, live trading and MT5 orders).
  - Phase 10 tasks declare permissions, and forbidden powers are refused at registration.
  - Nothing re-checks at claim time, so there is no revocation, expiry or kill switch per agent.
- **Providers:** budget limits exist (`ai/core/budget.py`), and retrieved text is wrapped with `wrap_untrusted`. There was no circuit breaker and no outbound secret filter.
- **Reliability:** Phase 10 already has leases, lease-loss reclaim, outcome-uncertain steps that need an operator, bounded retries with classification, dead letters, worker heartbeats and graceful drain. Phase 14 reuses them.
- **Android:**
  - 11 OkHttp clients, none with an auth header;
  - cleartext is allowed in debug through the manifest;
  - `allowBackup=false`;
  - one exported launcher activity;
  - no token storage and no network security config.

## Plan

1. **`backend/app/security/`** (one package):
   - **Cryptography:** scrypt password hashing, RFC 6238 TOTP, AES-256-GCM secret box with versioned keys, HMAC helpers and constant-time comparisons.
   - **Identity:** users, roles, sessions, service tokens and recovery codes.
   - **Authorization:** RBAC plus attribute rules.
   - **Audit:** a hash-chained audit trail.
   - **Monitoring:** security events and incidents.
   - **Requests:** idempotency records.
   - **Agents:** an agent registry with grants and kill switches.
   - **MT5:** per-terminal keys and nonces.
   - **Recovery and backup:** recovery runs, backups and configuration snapshots.

   All of it lives in one Alembic revision, `0009_security`.
2. **Route policy:** an explicit table that maps every (method, path) to a policy. An app-wide dependency enforces it after routing, and a test fails when a route has no entry. The middleware adds size limits, security headers, mutation audit and idempotency replay.
3. **Bridge v2:**
   - versioned header `v2 kid=,ts=,nonce=,sig=`;
   - per-terminal keys stored encrypted and bound to one terminal, with rotation and revocation;
   - a ±120 s window and a nonce store.

   v1 is off unless explicitly enabled. The MQL5 EA is updated to v2.
4. **Governance:**
   - **Agent registry:** every Phase 04 agent, Phase 07 engineering agent and Phase 10 task is an agent, read-only by default. Checks run at the tool call and at every workflow claim (start, resume and reassignment).
   - **Trading governance policy engine:** checks the package hash, ladder chain, evidence, risk profile, symbol, kill switch, data freshness and terminal before paper account creation and before every paper step.
   - **Provider guard:** outbound redaction, a circuit breaker, and validation of tool proposals.
5. **Recovery registry** of allowlisted, bounded, audited actions on top of the Phase 10 engine. Backups are encrypted, hashed and verified, and each one is restored into an isolated temporary database.
6. **APIs:** `/security`, `/identity`, `/governance`, `/incidents`, `/recovery`, `/audit`.
7. **Android:**
   - tokens stored with the Android Keystore;
   - one shared authenticated OkHttp client;
   - a network security config, with cleartext only in debug and only to local hosts;
   - backup exclusion and `FLAG_SECURE` on sensitive screens;
   - a login screen and the Security & Governance Center (A–P).
8. **Tests:** the route inventory, authentication and authorization on every route, adversarial cases, property and fuzz tests for the parsers, recovery, and backup/restore. Also bandit, pip-audit and the secret scan.

## Compatibility

`THANOS_AUTH_MODE=enforced` is the default, and production refuses any other value. Earlier-phase tests set `THANOS_AUTH_MODE=disabled` in `backend/tests/conftest.py`. Those tests check behaviour, not access control. The Phase 14 suite checks access control on every route in enforced mode.
