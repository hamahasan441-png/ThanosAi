# Phase 14 backup, disaster recovery and self-healing

## Backups

Code: `backend/app/security/backup.py`. Sources are wired in `backend/app/security/runtime.py` (`_backup_sources`).

**Format.** One file per backup: `<UTC time>-<id>.thb`.
- The content is gzip-compressed JSON lines: a manifest first, then one line per table.
- The file is encrypted with AES-256-GCM under the active `THANOS_SECRET_KEYS` key.
- The associated data binds the format and the backup id, so a file cannot be swapped under another id.

**Included:**
- **Security tables:** users, MFA ciphertexts, recovery-code hashes, agent policies, grants, kill switches, usage, the audit chain, events, incidents, evidence, MT5 key ciphertexts, recovery runs and configuration snapshots.
- **Trading tables:** packages, eligibility, holdout reservations and access, risk profiles, paper accounts, trade events, kill switches, the journal, terminals and symbol specs.
- **Dataset metadata:** instrument versions, dataset provenance and quality assessments.
- **A non-secret configuration snapshot.**
- **The audit chain head** at the time of the backup.

**Excluded:**
- session and service-token hashes (short-lived and re-issuable);
- nonces and idempotency records;
- the backup table itself;
- raw MT5 telemetry (`trading_mt5_messages`);
- market data bars and raw provider objects, which are re-acquirable and carry provenance hashes;
- every plaintext secret. Values already encrypted in the database stay encrypted inside the encrypted file.

**Rules:**
- **Never overwritten.** Each backup is written to a new temporary file opened with `x` (exclusive create), fsynced, then renamed. The folder is mode 0700, and files are 0600.
- **Verified before trust.** Verification decrypts the file, checks the SHA-256 of each table against the manifest, and re-walks the audit chain inside the backup. A backup counts as good only after it passes.
- **Restore test.** The backup is loaded into a new temporary SQLite database, never the live one. The test compares row counts with the manifest, re-verifies the audit chain there, deletes the temporary database, and reports that the database was removed.
- **Retention.** Pruning removes only verified backups beyond the newest `THANOS_BACKUP_KEEP` verified ones. It never removes the newest verified backup. Unverified and failed backups never count towards `keep`, so a bad new backup cannot push out the last good one.
- **Unconfigured.** Without `THANOS_SECRET_KEYS` and `THANOS_BACKUP_PATH`, the service answers `not_configured` (HTTP 503). It never writes plaintext.

**Operations:**

| Action | API | Permission |
| --- | --- | --- |
| List | `GET /api/v1/recovery/backups` | `recovery:read` |
| Create (then verify) | `POST /api/v1/recovery/backups` | `backup:run` (administrator, owner) |
| Verify | `POST /api/v1/recovery/backups/{id}/verify` | `backup:run` |
| Restore test | `POST /api/v1/recovery/backups/{id}/restore-test` | `backup:run` |
| CLI | `python -m app.security.cli backup` | Run inside the container |

In Compose, backups go to the `thanos_backups` named volume at `/var/lib/thanos/backups`. Copy that volume off the host on a schedule. A backup on the same disk as the database does not survive the loss of that disk.

## Restoring for real (disaster recovery)

THANOS does not restore over a live database by API. That is deliberate: an automated restore could overwrite the only good data with a bad backup. The procedure is manual and reversible:

1. Stop the API and the worker (`docker compose stop backend worker`).
2. Take a PostgreSQL dump of the current database (`pg_dump`) and keep it. This is your rollback.
3. Choose the newest backup with status `restore_tested`, or at least `verified`. Run its restore test again on the target host.
4. Create a new empty database and run `alembic upgrade head` against it.
5. Load the backup's tables into it. The restore-test code path (`BackupService.restore_test`) shows the exact decode and insert steps. A production restore tool that targets PostgreSQL is not part of Phase 14 (see NEXT_ACTIONS).
6. Run `python -m app.security.cli verify-audit` against the new database.
7. Point `THANOS_DATABASE_URL` and `THANOS_SECURITY_URL` at the new database and start the services. Every user must sign in again, because sessions are not backed up.
8. Keep the old database and the dump until the restored system has been checked.

The same keys must be present. Every key that encrypted a backup must still be listed in `THANOS_SECRET_KEYS`. A key that is removed makes its backups unreadable. Keep retired keys in an offline secret store for as long as their backups are retained.

## Self-healing: the Recovery Registry

Code: `backend/app/security/recovery.py`. Actions are registered in `backend/app/security/runtime.py`.

Only allowlisted actions can run. Every action must be idempotent, must declare a timeout, a maximum number of runs per hour and a safe failure state, and must not declare any forbidden effect: security configuration, permissions, authentication, audit disabling, code changes, software installs, shell, trading rules, or evidence deletion. Registration refuses an action that breaks any of these rules, and a test checks every registered action.

| Action | What it does | Automatic | Max per hour | Safe failure |
| --- | --- | --- | --- | --- |
| `audit.verify` | Verify the audit chain. A break opens a critical incident. | every 15 min | 30 | no change |
| `security.purge_replay_records` | Delete idempotency records older than 24 h and nonces older than 1 h. Never audit, events or evidence. | hourly | 12 | records kept |
| `backup.verify_latest` | Re-verify the newest backup (only when backups are configured) | every 6 h | 6 | no change |
| `workflow.reconcile` | Phase 10 reconcile: expire lost leases, requeue due steps, republish messages | manual | 60 | no change |
| `workflow.stuck_report` | Report steps far past their timeout and executions past their deadline. Changes nothing. | manual (`recovery:read`) | 60 | no change |
| `trading.verify_journal` | Verify the trading journal hash chain. A break opens an `audit_integrity` incident. | every 30 min | 30 | no change |
| `provider.reset_breakers` | Close open provider breakers, so the next call is a trial | manual | 12 | breakers stay open |

**Running.**
- The worker process calls `run_due` once a minute, which runs the automatic actions on their periods.
- A person runs an action with `POST /api/v1/recovery/actions/{id}/run`. This needs `recovery:run`, an `Idempotency-Key` and a reason.
- Each run is recorded in `sec_recovery_runs` and audited.
- A run that exceeds its timeout is recorded as `outcome_uncertain`, never `succeeded`.
- A failure opens a `recovery_failed` incident.
- A run beyond the hourly limit is refused (`rate_bounded`, HTTP 429).

What THANOS never does on its own:
- change security or trading rules;
- release a kill switch;
- restore a database;
- delete evidence;
- restart containers (there is no Docker socket);
- modify code.

## Reliability carried from Phase 10

The Phase 10 mechanisms remain in place:
- workflow leases with fencing and lost-lease reclaim;
- outcome-uncertain steps that wait for an operator;
- bounded and classified retries, and dead letters;
- worker heartbeats (`/security/workers` shows them);
- graceful drain;
- the outbox relay with PostgreSQL as the source of truth, and Redis as a wake-up signal only.

Phase 14 adds:
- governance at every claim;
- provider circuit breakers;
- the recovery registry above.

## Evidence

- `test_backup_is_encrypted_verified_and_restore_tested`: the file has no plaintext and mode 0600, and sessions are excluded.
- `test_tampered_or_foreign_backups_fail_verification`.
- `test_pruning_never_removes_the_newest_verified_backup`.
- `test_backups_need_a_key_and_a_path`.
- `test_runtime_backups_include_trading_records_and_dataset_metadata`.
- `test_recovery_and_backup_api`.
- `test_postgres_migration_0009_from_phase13_with_data`: backup and restore test against PostgreSQL 16.
- The recovery registry tests.

All of these ran in this session. See `PHASE14_VERIFICATION_REPORT.md`. A real disaster-recovery drill on a production host was **not** run.
