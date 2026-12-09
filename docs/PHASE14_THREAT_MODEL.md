# Phase 14 threat model

Scope: the THANOS backend (API and worker), the Android client, the MT5 bridge EA, agent and workflow engines, and the data stores, as built at the end of Phase 14. Live trading does not exist in this build, so the model treats any route to an order as a defect in itself.

## Assets

| Asset | Why it matters |
| --- | --- |
| Session and service tokens | They grant API access. Only SHA-256 hashes are stored. |
| `THANOS_SECRET_KEYS` | Decrypts TOTP secrets, MT5 key secrets and backups. Held in the environment only. |
| MT5 terminal keys | Sign telemetry. A stolen key can forge market data for one terminal until it is revoked. |
| Audit chain and incident evidence | Accountability. Tampering must be detectable. |
| Strategy packages, risk profiles, eligibility history, trading journal | Decide what a paper account may do. Later, they gate any live decision. |
| Agent policies, grants and kill switches | Bound what models and tasks can do. |
| Backups | Hold the above. Encrypted at rest. |
| Research data and memories | Integrity matters more than secrecy, but memory export is gated. |

## Actors

1. An unauthenticated network client.
2. An authenticated user acting beyond their role, such as an observer trying to mutate or an administrator trying to self-promote.
3. A stolen service token.
4. A compromised or spoofed MT5 terminal on the network.
5. A model provider returning hostile output, or a web page or document carrying prompt injection.
6. A misbehaving agent or workflow task: a loop, an over-budget run, or a prohibited operation.
7. An attacker with read access to the database.
8. An attacker with write access to the database. This includes the database owner, who is partly out of scope (see below).
9. A lost or rooted Android device.

## Threats and controls

| # | Threat | Control | Evidence (test) |
| --- | --- | --- | --- |
| T1 | Calling any route without credentials | The route policy plus the enforcement dependency. A route without a policy is 403. Without a security DB the answer is 503, never open. | `test_every_non_public_route_refuses_requests_without_a_valid_token`, `test_a_route_without_a_policy_is_denied`, `test_enforced_without_a_security_database_fails_closed` |
| T2 | Credential guessing | scrypt hashing, lockout after N failures, an auth-bucket rate limit per IP, and a dummy hash for unknown users | `test_failed_logins_lock_the_account_and_unknown_users_look_the_same`, `test_unknown_users_cost_a_password_hash_too`, `test_wrong_passwords_never_log_in` |
| T3 | Token forgery or reuse of another kind | 256-bit random tokens, hashed. The prefix binds the token kind. Sessions have TTL, idle timeout and revocation. | `test_no_forged_token_ever_authenticates`, `test_session_tokens_are_bound_to_their_kind`, `test_login_sessions_expire_idle_out_and_revoke` |
| T4 | Privilege escalation | RBAC least privilege. ABAC rules: no self role change, no grant at or above one's own rank (except by the owner), last owner protected. Escalation attempts open incidents and revoke the target's sessions on a role change. | `test_abac_blocks_escalation_and_cross_owner_access`, `test_role_change_by_api_records_escalation_and_revokes_sessions`, `test_role_matrix_denies_every_route_the_role_lacks` |
| T5 | Stolen service token | Scopes are limited to the issuer's own permissions, `SERVICE_FORBIDDEN` permissions are never held, tokens expire and can be revoked | `test_service_tokens_are_scoped_expiring_and_cannot_exceed_their_issuer`, `test_service_tokens_follow_their_scope` |
| T6 | Replayed or duplicated mutations | `Idempotency-Key` on admin routes, bound to the body hash. One-time secrets are never replayed. | `test_idempotency_is_required_replayed_and_bound_to_the_body` |
| T7 | Oversized or malformed bodies | 413 for both content-length and chunked bodies. Pydantic validation. Fuzzing never yields a 500. | `test_body_size_limits`, `test_raw_body_fuzz_never_errors`, `test_login_fuzz_never_errors`, `test_injection_and_traversal_payloads` |
| T8 | Forged or replayed MT5 messages | Signature v2 with per-terminal key, terminal binding, ±window timestamp, a single-use nonce, revocation, v1 off, and a trusted-network check | `test_bridge_v2_signature_replay_staleness_revocation_and_binding`, `test_bridge_header_fuzz_only_ever_refuses`, `test_any_change_to_a_signed_body_is_refused` |
| T9 | Prompt injection asking for tools, grants or secrets | Model output is data. Tool proposals are validated against the agent allowlist and the tool schema. Prohibited operations cannot be granted. Outbound prompts are redacted. | `test_tool_proposals_from_models_are_untrusted_data`, `test_injected_text_cannot_grant_or_reach_secrets`, `test_tool_proposal_fuzz_is_refused_or_cleaned` |
| T10 | Runaway agent or task | Per-agent daily call and run-time budgets, global and per-agent kill switches, a check at every model call and at every workflow claim | `test_kill_switches_and_daily_budgets`, `test_orchestrator_asks_the_governor_before_every_model_call`, `test_workflow_steps_are_governed_at_claim_time` |
| T11 | An agent enabling live trading or placing orders | `trading.live`, `mt5.orders` and related operations are in `PROHIBITED_OPERATIONS`. No permission, role, route or task provides them. There is no order code, and the settings validator refuses the flag. | `test_live_trading_cannot_be_enabled_by_configuration`, `test_no_identity_route_or_role_holds_a_live_trading_permission`, `test_no_agent_task_or_bridge_message_can_place_an_order`, `test_source_tree_has_no_order_execution_path` |
| T12 | DB writer edits a risk profile, package, eligibility record or journal | The trading governance engine re-derives hashes before every paper action and blocks on a mismatch | `test_database_manipulation_is_detected` |
| T13 | DB writer edits audit or evidence | Hash chain with sequence numbers. PostgreSQL triggers refuse UPDATE and DELETE. Scheduled `audit.verify` runs every 15 minutes, and a failure opens a critical incident. | `test_audit_chain_detects_edits_gaps_duplicates_and_reordering`, `test_any_audit_field_change_breaks_the_hash`, Postgres trigger test |
| T14 | DB writer edits an agent policy | Each policy row carries the hash of its body. A mismatch fails closed (`policy_integrity`) and opens an incident. | `test_a_tampered_policy_row_fails_closed_and_opens_an_incident` |
| T15 | DB reader steals secrets | Tokens are stored as hashes. TOTP and MT5 secrets are encrypted with keys that are not in the DB. | `test_secret_box_rotates_and_detects_tampering`, backup plaintext scan |
| T16 | Secret leakage through logs, audit or prompts | Redaction on the JSON log formatter, audit summaries, evidence and outbound prompts | `test_no_secret_reaches_the_logs`, `test_credentials_never_survive_redaction`, `test_json_log_formatter_redacts` |
| T17 | Backup theft or tampering | AES-256-GCM encryption, a SHA-256 manifest, verification before trust, and isolated restore tests. Pruning keeps the newest verified backup. | `test_backup_is_encrypted_verified_and_restore_tested`, `test_tampered_or_foreign_backups_fail_verification`, `test_pruning_never_removes_the_newest_verified_backup` |
| T18 | Self-healing that does damage | Allowlisted, idempotent recovery actions only. `FORBIDDEN_EFFECTS` covers security, permissions, auth, audit, code, installs, shell, trading rules and evidence. Runs are bounded per hour. A hung action reports `outcome_uncertain`. | `test_recovery_actions_must_be_idempotent_and_harmless`, `test_recovery_runs_are_bounded_audited_and_failures_open_incidents`, `test_a_hung_action_is_reported_as_uncertain_not_success` |
| T19 | Provider outage cascading | One circuit breaker per provider, with fallback to the next closed candidate | `test_circuit_breakers_open_and_recover` |
| T20 | Lost device | Session token encrypted with an AndroidKeyStore key, no secrets in BuildConfig, backups excluded, `FLAG_SECURE`, no cleartext in release, 401 clears the token. The server can revoke the session. | `SecurityApiTest` (JVM) for header and cookie handling. Not tested on a device. |
| T21 | Browser-based CSRF | No cookies are accepted. Bearer tokens only. CORS is exact-origin. | `test_cors_allowlist_and_security_headers`, cookie variant in the 401 test |

## Residual risks and out of scope

- **A database owner with DDL rights** can drop the append-only triggers, then rewrite a record together with its hash, and every later record, consistently. The chain detects partial edits, not a full consistent rewrite. Mitigation: verified, encrypted off-host backups. An external anchor (for example, a periodic signed head published elsewhere) is future work.
- **A truncated audit tail** is not detectable from the chain alone. It is listed in KNOWN_ISSUES.
- **Rate limits and the breaker state are per process.** Several API replicas each hold their own counters.
- **Synchronous handlers have no request timeout.** A slow handler holds a worker thread.
- **The incident notifier writes to the log only.** There is no pager or email integration.
- **A rooted Android device** can read process memory while a session is active. The server-side session TTL and revocation bound the exposure.
- **A real MT5 terminal was never connected.** The bridge is tested with signed HTTP requests only.
