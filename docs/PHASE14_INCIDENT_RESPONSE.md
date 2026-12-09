# Phase 14 monitoring and incident response

## Events, detectors, incidents

- **An event** (`sec_events`) is one observation: a failed login, a denied route, a bad bridge signature, an agent denial, a recovery failure. Events hold redacted details only.
- **A detector** turns events into an incident when one of two things happens:
  - enough events of a kind, with the same fingerprint, arrive within a window;
  - a single event of a serious kind arrives.
- **An incident** (`sec_incidents`) is deduplicated by fingerprint. A repeat raises the count of the open incident instead of opening a new one. Each incident links to evidence records (`sec_evidence`), which are append-only and hashed.

Detectors (`backend/app/security/monitoring.py`):

| Kind | Severity | Opens after |
| --- | --- | --- |
| `auth_failure` | medium | 5 in 5 min |
| `account_locked` | medium | 1 |
| `privilege_escalation` | high | 1 |
| `authorization_denied` | low | 20 in 5 min |
| `invalid_signature` (MT5) | high | 3 in 5 min |
| `replay` | high | 1 |
| `agent_denied` | medium | 5 in 10 min |
| `agent_prohibited` | high | 1 |
| `audit_integrity` | critical | 1 |
| `secret_exposure` | critical | 1 |
| `workflow_abnormal` | medium | 3 in 15 min |
| `unexpected_terminal` | high | 1 |
| `kill_switch_change` | medium | 1 |
| `live_trading_attempt` | critical | 1 |
| `rate_limited` | low | 10 in 5 min |
| `governance_block` | medium | 1 |
| `recovery_failed` | high | 1 |
| `backup_failed` | high | 1 |

## Lifecycle

`open`, then `acknowledged`, then `escalated`, then `resolved`.

| Transition | Who | Rule |
| --- | --- | --- |
| acknowledge | `incidents:manage` (operator, administrator, owner) | Records who acknowledged and when. |
| escalate | `incidents:manage` | Raises severity to at least `high` and notifies. |
| resolve | `incidents:manage` | A note of at least 5 characters is required. A resolved incident cannot change. A later event with the same fingerprint opens a new incident. |

APIs:
- `GET /api/v1/incidents` with filters for status and severity
- `GET /api/v1/incidents/summary`
- `GET /api/v1/incidents/{id}`, which returns the incident with its evidence
- `POST /api/v1/incidents/{id}/{acknowledge|escalate|resolve}`, which needs an `Idempotency-Key` and a note

Every transition is audited. The Android Security Center's Incidents section shows the same list. It shows the actions only to roles that hold `incidents:manage`.

## Notification

The notifier is `LogNotifier`. It writes one structured `WARNING` log line per new or escalated incident, with the id, severity, kind and count. **No pager, email or chat integration is configured in this build** (see KNOWN_ISSUES). A real notifier implements `Notifier.notify(incident)`.

## Runbooks

### Authentication failures or account locked
1. Open the incident and read the evidence: the subject (user or client address) and the counts.
2. If it is one known user, wait for the lockout to expire, or have an administrator reset the password (`POST /identity/password` by the user, or disable and re-enable the user).
3. If it is many users from one address, block the address at the reverse proxy. THANOS has no IP blocklist of its own.
4. Resolve with a note.

### Privilege escalation
1. The target's sessions were revoked automatically on a role change.
2. Check `GET /audit?actor=` for the actor's recent actions.
3. If the actor is compromised, disable the user (`POST /identity/users/{id}/status`) and revoke their sessions and service tokens.

### Invalid MT5 signatures, replay, unexpected terminal
1. `GET /security/mt5/keys` shows the key and terminal involved.
2. Revoke the key (`POST /security/mt5/keys/{kid}/revoke`), engage the trading kill switch if paper accounts consume that feed, and issue a new key to the EA.
3. Check the terminal's clock if refusals are `stale`.

### Agent prohibited or denied
1. Engage the agent kill switch (`POST /governance/kill`, scope `agent`). An operator can do this.
2. Read `GET /governance/usage` and the audit trail for the agent's operations.
3. An owner narrows the policy or revokes the grant before releasing the switch.

### Audit integrity (critical)
1. Stop writes where possible: engage the global agent kill switch and the trading kill switch.
2. Run `GET /audit/verify`, or `python -m app.security.cli verify-audit`, to find the first broken record.
3. Compare the chain with the newest verified backup (`POST /recovery/backups/{id}/restore-test` re-verifies its chain).
4. Treat the database as compromised. Rotate `THANOS_SECRET_KEYS` (add a new key, then `POST /security/keys/rewrap`), and revoke all sessions and service tokens.

### Live trading attempt (critical)
The attempt was refused: this build has no order path. Find the actor in the evidence, disable the actor, and review how the request was produced.

### Recovery or backup failed
1. Read `GET /recovery/runs` for the failing run's detail.
2. Recovery actions fail safe, to their declared `safe_failure` state. Nothing was changed beyond that.
3. For a backup, never delete the newest verified backup. Fix the cause and create a new backup.

## Health and readiness

- `GET /ready` reports each dependency. A database that was not contacted is `not_configured`, never healthy.
- `GET /recovery/health` lists the workers, breakers, last recovery runs and backups.
- `GET /security/overview` summarises sessions, the audit state, incidents and the kill switches.
