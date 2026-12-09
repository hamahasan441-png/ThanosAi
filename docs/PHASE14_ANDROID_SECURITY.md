# Phase 14 Android security

## Client hardening

| Control | Where |
| --- | --- |
| **Session token storage.** The token is encrypted with an AES-256-GCM key in the AndroidKeyStore (`thanos_session_key`). The key never leaves the keystore. Only the ciphertext and IV are stored, in the private `thanos_auth` SharedPreferences. | `app/.../KeystoreTokenStore.kt` |
| **No secrets in the APK.** There is no HMAC key, API key or MT5 key in source, resources or `BuildConfig`. The app holds only the session token that the user obtains by signing in. | Checked by `scripts/check_secrets.py` and review |
| **One authenticated HTTP client.** `secureClientBuilder()` is used by all 11 Retrofit factories. `AuthInterceptor` adds `Authorization: Bearer`, removes any `Cookie` header, and adds a random `Idempotency-Key` to every non-GET request. `CookieJar.NO_COOKIES` is set. | `core/network/.../SecureHttp.kt` |
| **401 handling.** A 401 clears the stored token and returns the app to the sign-in form. | `AuthInterceptor`, `KeystoreTokenStore.onUnauthorized` |
| **Transport.** In release, the network security config allows no cleartext and trusts system CAs only (`usesCleartextTraffic=false`). In debug, cleartext is allowed only to `10.0.2.2`, `localhost` and `127.0.0.1`, for the emulator and a local backend. | `res/xml/network_security_config.xml`, `src/debug/res/xml/network_security_config.xml` |
| **Backups.** `allowBackup=false` and `fullBackupContent=false`. `dataExtractionRules` excludes everything from cloud backup and device transfer. | `AndroidManifest.xml`, `res/xml/data_extraction_rules.xml` |
| **Screen capture.** `FLAG_SECURE` is set on the activity, so the screens cannot be captured or shown in recents thumbnails. | `MainActivity.kt` |
| **Exported components.** Only the launcher activity is exported. | Manifest |

## Sign-in

The Security Center opens on a sign-in form with fields for username, password, and an optional TOTP code or recovery code. It calls `POST /api/v1/identity/login`. On success it stores the token through `KeystoreTokenStore`. Errors are mapped to plain messages by `loginErrorMessage`:

- invalid credentials;
- locked;
- MFA required;
- invalid MFA code;
- rate limited.

Sign-out calls `POST /identity/logout`, then clears the token.

## Security & Governance Center (sections A–P)

Every section loads from a real API. A section that fails shows its error, and the screen reports "partial" when any section fails. A 401 signs out.

| Section | API |
| --- | --- |
| A. Security Overview | `GET /security/overview` |
| B. Active Sessions | `GET /identity/sessions`, revoke |
| C. Users and Roles | `GET /identity/users`, role and status changes |
| D. Permission Registry | `GET /identity/roles` |
| E. Agent Permissions | `GET /governance/agents`, kill (global and per agent) |
| F. Provider Security | `GET /security/providers` (breakers and redaction) |
| G. API Security Status | `GET /security/routes` |
| H. MT5 Terminal Trust | `GET /security/mt5/keys`, revoke |
| I. Trading Governance | `GET /governance/trading` |
| J. Kill Switches | Trading and agent kill state |
| K. Audit Trail | `GET /audit`, `GET /audit/verify` |
| L. Security Incidents | `GET /incidents`, acknowledge, escalate, resolve |
| M. Worker Health | `GET /security/workers`, `GET /recovery/health` |
| N. Workflow Recovery | `GET /recovery/actions`, `GET /recovery/runs`, run |
| O. Backup Status | `GET /recovery/backups`, create, verify, restore-test |
| P. Configuration Integrity | `GET /security/config`, snapshot |

**Read-only users see no mutation controls.**
- An action button is drawn only when `canDo(me, permission)` holds for the permission that the server's route policy requires.
- `isReadOnly(me)` hides all mutation controls for identities that hold only `:read` permissions, such as observers.
- Every mutation also needs a reason of at least 5 characters.
- The server enforces the same permissions on its own. The UI rule only keeps controls the server would refuse off the screen.

No control exists to enable live trading, place an order, release a trading kill switch from the app, or grant an agent a prohibited operation. The server has no such route either.

## Tests

- **`SecurityApiTest`** (7 JVM tests in `core/network`):
  - `authorizeRequest` adds a bearer token, removes cookies, and adds idempotency keys only on mutations;
  - `canDo` and `isReadOnly`;
  - incident actions per permission;
  - DTO decoding for the overview, breakers (`consecutive_failures`) and audit records;
  - login error messages.
- The whole `core/network` JVM suite passes (51 tests), and so do the `domain` tests.
- `:app:assembleDebug` succeeds.
- The merged release manifest was inspected. It allows no cleartext.

**Not verified:**
- `:app:assembleRelease` did not run offline, because `androidx.core:core:1.13.1` is missing from the offline cache.
- The UI was not exercised on a device or emulator. There are no instrumented tests.
- Keystore behaviour (key invalidation, StrongBox) was not tested on hardware.
