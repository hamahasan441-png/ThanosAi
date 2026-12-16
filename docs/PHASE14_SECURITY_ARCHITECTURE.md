# Phase 14 security architecture

Phase 14 adds authentication, authorization, audit, governance, recovery and backup to every part of THANOS that existed after Phase 13. It does not add a new product. Live trading stays disabled: this build has no order path at all.

## Where the code is

| Concern | Code |
| --- | --- |
| Cryptography: scrypt, TOTP (RFC 6238), AES-256-GCM SecretBox with key ids, HMAC, constant-time compare | `backend/app/security/crypto.py` |
| Users, sessions, MFA, recovery codes, service tokens | `backend/app/security/identity.py` |
| Permissions, roles, attribute rules | `backend/app/security/rbac.py` |
| Policy for every (method, path) | `backend/app/security/route_policy.py` |
| Enforcement: dependency plus ASGI middleware | `backend/app/security/enforcement.py` |
| Tables, audit chain, evidence | `backend/app/security/store.py`, migration `0009_security` |
| Events, detectors, incidents | `backend/app/security/monitoring.py` |
| Agent registry, grants, kill switches, budgets | `backend/app/security/agents.py`, hook `ai/core/governance.py` |
| Outbound redaction, circuit breakers, tool-proposal validation | `backend/app/security/provider_guard.py`, `backend/app/security/redaction.py` |
| MT5 bridge keys, signature v2, nonces | `backend/app/security/mt5_keys.py`, `research/trading/mt5.py`, `research/trading/mql5/ThanosBridge.mq5` |
| Trading governance policy engine | `research/trading/governance.py` |
| Recovery registry | `backend/app/security/recovery.py`, actions in `backend/app/security/runtime.py` |
| Encrypted backups and restore tests | `backend/app/security/backup.py` |
| Operator CLI: `bootstrap-owner`, `generate-key`, `verify-audit`, `backup` | `backend/app/security/cli.py` |
| HTTP APIs | `backend/app/api/v1/security.py` |
| Android client | `android/core/network/.../SecureHttp.kt`, `SecurityApi.kt`, `android/app/.../KeystoreTokenStore.kt`, `android/feature/command/.../SecurityCenterScreen.kt` |

## Zero-trust request path

Every request under `/api/v1` passes these steps in order. A step that cannot decide refuses.

1. **Middleware (ASGI):**
   - Refuses a body over `THANOS_MAX_REQUEST_BYTES` with 413. This applies to both a declared `Content-Length` and a chunked body; the chunked body is buffered up to the limit, then replayed.
   - Strips cookies. THANOS authenticates with bearer tokens only.
   - Adds security headers: `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`; on API responses a restrictive `Content-Security-Policy` and `Cache-Control: no-store`; and HSTS in production.
   - Applies CORS only for the exact origins in `THANOS_CORS_ORIGINS`.
2. **Route policy.** `route_policy.py` maps each (method, path) to a permission, `public` (`/health`, `/ready`, `POST /identity/login`, and the OpenAPI docs, which production does not serve), or `bridge` (MT5 signed ingest). A route without an entry answers 403. A test fails the build when any registered route lacks an entry.
3. **Rate limit.** Unauthenticated requests are limited per client IP in the authentication bucket (`THANOS_RATE_LIMIT_AUTH_PER_MINUTE`). The limiter is in-process; see KNOWN_ISSUES.
4. **Authentication.** The caller presents a bearer session token (`thn_ses_`) or a service token (`thn_svc_`). Only the SHA-256 of each token is stored. Sessions have both an absolute TTL and an idle timeout. A missing, invalid, expired or revoked token answers 401.
5. **Authorization (RBAC + ABAC):**
   - The role must hold the route's permission.
   - Service tokens are limited to their own scopes and can never hold the `SERVICE_FORBIDDEN` permissions.
   - Attribute rules decide escalation: nobody can grant a role at or above their own unless they are owner, nobody can change their own role, and the last active owner cannot be demoted or disabled.
6. **Per-principal rate limit.**
7. **Idempotency.** Administrative mutations require an `Idempotency-Key` (428 without one).
   - The same key with the same body replays the stored response.
   - The same key with a different body answers 409.
   - A response that carries a one-time secret is never stored. A replay of it answers 409 `idempotency_secret_withheld`.
   - A handler that fails releases its key.
8. **Audit.** Every mutation, and every denial, is appended to `sec_audit` with the actor, the route, the outcome and a redacted summary.
   - Each record stores the SHA-256 of the previous record, so the records form a hash chain.
   - On PostgreSQL, triggers refuse UPDATE and DELETE on `sec_audit` and `sec_evidence`.
   - `GET /api/v1/audit/verify` and the `audit.verify` recovery action re-walk the chain.

When no security database is configured, every enforced route answers 503. It never answers 200 without a check.

### Settings

- `THANOS_AUTH_MODE` defaults to `enforced`. `disabled` exists for local development and for the earlier-phase behaviour tests. Production refuses `disabled`.
- Production also refuses:
  - a missing `THANOS_SECRET_KEYS`;
  - `THANOS_MT5_LEGACY_V1=true`;
  - non-https CORS origins;
  - `THANOS_LIVE_TRADING_ENABLED=true`. This was refused since Phase 01 and is still refused.

## Identity

| Item | Rule |
| --- | --- |
| Roles | `observer`, `researcher`, `operator`, `administrator`, `owner`. Service tokens are a separate principal kind. The permission table is in `rbac.py`, and the per-route matrix is in `PHASE14_API_SECURITY_MATRIX.md`. |
| Owner-only permissions | `security:admin`, `governance:manage`, `trading:risk`, `trading:kill_release`, `trading:governance`. |
| Passwords | scrypt (N=2^15, r=8, p=1), at least 12 characters. An unknown username runs a dummy verification, so response timing does not reveal which usernames exist. |
| Lockout | After `THANOS_LOGIN_MAX_FAILURES` failures, the account locks for `THANOS_LOGIN_LOCKOUT_SECONDS`. A lockout raises an `account_locked` event. |
| MFA | TOTP. The secret is encrypted with the SecretBox, and a used time step is refused. Enrolment issues 10 single-use recovery codes, stored hashed and shown once. |
| First owner | `python -m app.security.cli bootstrap-owner --username NAME`. It is refused once any user exists. The password comes from the terminal or stdin, never from an argument or the environment. |
| Embedded local owner (WP0, 0.30.0) | On the single-user phone, the in-process bridge (`embedded.local_session`) bootstraps the owner with a random, discarded password (`IdentityService.bootstrap_local_owner`) and mints a normal session (`issue_local_session`, sharing `login`'s `_new_session`). `auth_mode` stays `enforced`; no HTTP route mints a session without credentials, so loopback is still 401 unauthenticated. Refused — falling back to password sign-in — when the owner has MFA (`mfa_enabled`) or more than one account exists (`not_single_owner`). The token is never logged. |

## Secrets and cryptography

- **`THANOS_SECRET_KEYS`** is `kid:base64(32 bytes),...`. The first key encrypts, and every listed key decrypts.
  - Rotation: add a new key first, then call `POST /api/v1/security/keys/rewrap` (owner only) to re-encrypt the stored ciphertexts under it, then drop the old key.
  - `python -m app.security.cli generate-key` prints one new key and stores nothing.
- **Encrypted with the SecretBox:** TOTP secrets, MT5 bridge key secrets and backups. Nothing is stored in plaintext.
- **Redaction** (`redaction.py`) masks secret-shaped values in four places:
  - logs;
  - audit summaries;
  - incident evidence;
  - prompts that leave for a model provider.

  A test asserts that no password, token or key reaches the logs.
- **Android** holds no HMAC key and no API secret. It holds only the user's session token, encrypted with an AndroidKeyStore AES-GCM key.

## MT5 bridge (signature v2)

- **Header:** `X-Thanos-Signature: v2 kid=<id>,ts=<unix>,nonce=<16..64>,sig=<hex>`.
- **Signed message:** `"v2\n" + kid + "\n" + ts + "\n" + nonce + "\n" + sha256(body)`.
- **Keys** are per terminal:
  - issued by `POST /api/v1/security/mt5/keys`, which returns the secret once;
  - stored encrypted;
  - bound to one terminal id, with an expiry;
  - revocable.
- **Refusals.** A message is refused for:
  - a timestamp outside `THANOS_MT5_SIGNATURE_WINDOW_SECONDS`;
  - a repeated nonce;
  - a revoked or expired key;
  - a terminal that does not match the key;
  - a v1 signature (unless `THANOS_MT5_LEGACY_V1=true` outside production);
  - a client outside the trusted networks.

  Each refusal is an event, and replays and bad signatures open incidents.
- The EA computes v2 signatures. It still reads telemetry only and has no order code.

## Data stores

Migration `0009_security` adds 18 `sec_` tables. The table list is in `PHASE14_BACKUP_RECOVERY.md` and `CHECKPOINTS.md`. It changes no earlier table.

The migration was tested three ways:

- on a clean database;
- upgrading from `0008` with seeded data, which was kept;
- downgrading to `0008` and upgrading again.

All three were tested on PostgreSQL 16 and SQLite.

## Related documents

- `PHASE14_THREAT_MODEL.md`
- `PHASE14_API_SECURITY_MATRIX.md`
- `PHASE14_AGENT_GOVERNANCE.md`
- `PHASE14_INCIDENT_RESPONSE.md`
- `PHASE14_BACKUP_RECOVERY.md`
- `PHASE14_ANDROID_SECURITY.md`
- `PHASE14_VERIFICATION_REPORT.md`

## Master Plan v1 routes (CP-055)

The new Master Plan v1 routes are in `backend/app/security/route_policy.py`: `POST /quant/tests`, `POST /quant/tests/{id}/reproduce`, `POST /infinity/focus-run` require `research:write`; the reads (`GET /quant/tests*`, `GET /quant/command/summary`, `GET /infinity/graph`, `GET /infinity/improve/summary`) require `research:read`; the security matrix lists all 426 entries. The embedded local-owner session is unchanged from WP0 (PR #55).
