# Project memory

Current state (CP-057, 2026-12-16): Master Plan v1.0 (THANOS Command) WP0–WP10, market-science knowledge/reasoning (CP-056) and the Visual Universe Android pass (CP-057) are in the working tree on branch `visual-universe-cp057` from `main` `4ff67ac`; app and backend version 0.33.0 (versionCode 7); migration head is `0013_test_reports`. CP-057 verified locally with JDK 17, Gradle 8.11.1 and Android SDK 35: 325 JVM/Robolectric tests passed and `:app:assembleRemoteDebug` built; screenshots are in `docs/visual/`, audit in `docs/VISUAL_UNIVERSE_AUDIT.md`. A real phone/emulator, instrumented tests, `assembleEmbeddedDebug`, TalkBack/font scale, the expanded rail layout view, CI, Docker, PostgreSQL and Redis were NOT RUN in this container. Raw screen bodies (Market Intelligence, Quant Lab, Trading Center, Security Center) and several screens (AI Reasoning Center, Knowledge documents, Risk Center, Walk-forward Lab, Experiment Archive, System Diagnostics, watchlist, instrument detail, full chart) are not done; there is no light theme.

THANOS AI is the product in `hamahasan441-png/ThanosAi`. Phase 09 adds chart intelligence and market learning (`research/intelligence/`, `/api/v1/intelligence`, Android Market Intelligence). Phase 08 adds the offline discovery engine (`research/discovery/`, `/api/v1/discovery`, Android Quant Lab). Phase 07 adds the software engineering engine (`ai/engineering/`, `/api/v1/engineering`). Phase 06 is a public HTTP read path; Playwright is not installed. Phase 13 adds paper trading and the read-only MT5 bridge (`research/trading/`, `/api/v1/trading`, Android Trading Center). Phase 14 adds zero-trust security and governance (`backend/app/security/`, six security APIs, Android Security Center). THANOS Infinity adds bounded scientific-discovery cycles over the AMQI X knowledge store (`research/infinity/`, `/api/v1/infinity`); its directive was truncated in section 12. Do not start Phase 15 until the user sends that prompt.

## Identity

- Repository: https://github.com/hamahasan441-png/ThanosAi
- Default branch: `main`
- Public repository. No license file yet. The owner must choose one before accepting external contributions.
- Original tree was a 19-byte README (`# ThanosAi` / `Trading`) at commit `42b6e3b90358fa5ddc4bf8f846b8f967d80e1a84`. No application code existed.
- Trading remains Modules 10–12. It is not the whole system.

## Decisions that later phases must keep

- FastAPI settings use the `THANOS_` environment prefix and do not open a dotenv file.
- `live_trading_enabled` cannot be true in this build. Removing that check requires the risk and authorization design, not a flag flip.
- Market-science catalogue entries state their required data source and never mark order-book/order-flow or macro analysis as inferable from OHLCV. Behavioural entries are hypotheses only. Correlated indicators share a `correlation_group` and are not independent evidence.
- Knowledge documents (`research/knowledge/documents.py`) are append-only; a correction is a new version of the same `doc_id`. Storage is the JSONL file at `THANOS_KNOWLEDGE_PATH`; without it document routes answer 503 `knowledge_not_configured`.
- A fundamental observation is usable only when `available_at <= decision_time`; publication time alone is not enough.
- Structured reasoning (`POST /api/v1/reasoning/analyze`) is stateless. Its decisions are research states, never BUY/SELL/HOLD; `trading_instruction` is false and `live_execution` is `"refused"`. A calibrated probability needs a prior and sourced likelihood ratios; evidence known after the cut is excluded.
- AI calls go through the Phase 03 gateway. `IMPLEMENTED_PROVIDERS` is `openai_compatible` only. That adapter is not live-tested. Do not add a fake success client.
- Qdrant is the planned vector store. It is not deployed. Keyword memory does not replace it.
- Chat streaming uses SSE on `POST /api/v1/ai/chat/stream`. It is not verified against a live provider. WebSockets are not used for tokens.
- JSON logs on stdout are the only observability surface. There is no tracer.
- Android HTTP is refused unless the URL is HTTPS or HTTP to localhost, 127.0.0.1, or 10.0.2.2, and it must not contain userinfo.
- Cleartext is allowed only by the debug manifest.
- LangGraph is not the orchestrator. Phase 04 keeps it uninstalled. THANOS plans and authorizes; the model gateway only speaks when a provider is configured.
- `mt5.orders` is a denied reserved tool. Agent instructions name the slot. They do not contain a server or a secret.
- Agent consensus is not a vote. The engine does not emit `agreed`.
- Qdrant and Graphiti stay uninstalled. Memory persistence is `THANOS_MEMORY_URL`. Embeddings are not generated here.
- `owner_id` does not authenticate a person.
- `web.fetch` connects to the vetted IP and ignores `HTTPS_PROXY`. Do not hand the fetch to a client that resolves the name again.
- The backend image must copy `ai/` and `research/`. CI imports `app.main` inside the image.
- Reasoning, coding, and research routing need `THANOS_DECLARED_MODEL_TAGS`.
- Generated code runs only in Docker (`--network none`, no capabilities, read-only root, uid 65534). Without Docker, execution is `blocked` and tests are `not_run`. Never relabel a subprocess as a sandbox.
- A workspace's git directory stays outside the sandbox mount. Host git calls pass `--git-dir`/`--work-tree`. Checkpoints stage only reviewed paths.
- The engine never commits, pushes, or rewrites the source. `apply_to_source` needs an approval, a clean tree, and an unmoved HEAD.
- `confirmed_root_cause` is never emitted. Engineering memory is written as `untested`.
- Engineering agents name no provider. Model calls go through `GatewayCaller`.
- Discovery research rules:
  - **Data:** research reads only stored, quality-accepted datasets. Rejected versions stay stored but cannot be loaded. Never repair data silently.
  - **Look-ahead:** pattern evidence is measured from the confirmation bar. Higher timeframes use only closed bars (`align_closed`). Backtest fills happen at the next open or later, and the stop is assumed first when a bar touches both stop and target.
  - **Claims:** causal claims stop at `causal_candidate`. Multiple testing uses BH, and deflated Sharpe uses effective trials.
  - **Records:** experiments, negative knowledge, strategy DNA, patterns and audit rows are append-only (ORM hooks).
  - **Promotion:** the top status is `paper_candidate`, set by a human after `adversarial_survived`. `live` raises `LivePromotionRefused`.
  - **Charts:** markers come only from `BacktestResult.trades`, and every `/backtests` response carries `chart_matches_records`.
- Chart intelligence rules (Phase 09):
  - **Point in time:** every event has `index`, `confirm` and `known_at`. Consumers act on `confirm`. `annotations.consistency_check` (truncated re-detection) must keep passing for every detector.
  - **Evidence:** `out_of_sample_validated` and hypothesis acceptance need a combined one-sided holdout p < alpha, not only sign agreement. A finding on more than half of all bars stays at `statistically_supported`. Only `challenge.challenge` sets `robust_under_adversarial_testing`.
  - **Records:** findings are append-only, with a `record_hash`; jobs and schedules are mutable. A re-study is new history, and lists use the latest study per pair.
  - **Lineage:** a strategy may not link to a pattern below `out_of_sample_validated`.
  - **Trading boundary:** `research_context` is advisory. `live` raises `LivePromotionRefused`. A human approval permits only an integration review.
  - **Limits:** no research job is unlimited: workers, RSS, wall time, bars, instruments (≤ 50), schedule interval (≥ 300 s).
- Workflow engine rules (Phase 10):
  - **Definitions are data:** steps name registered task ids. Never import a module, evaluate code, or run shell from a definition. Conditions use the fixed operator table.
  - **Forbidden permissions:** the registry refuses `trading`, `order_execution`, `broker_settings`, `shell`, `code_execution`, `source_write`, `git_push` and `security_policy`.
  - **Authority:** PostgreSQL is authoritative and Redis is only a delivery channel. Work goes through the outbox. Handlers must stay idempotent.
  - **Uncertain outcomes:** a non-idempotent task with a lost lease is never retried silently. The run goes to `recovery_required` for an operator.
  - **Approvals:** bound to `action_hash`. Decisions only from loopback or trusted networks. Recorded as unauthenticated until Module 13.
  - **Scheduler:** unique `(schedule_id, due_at)` claims. DST gap skipped, overlap fired once. A new schedule owes no past runs.
  - **Versions:** immutable; a run keeps its version.
- Quantitative research lab rules (Phase 11):
  - **Reuse:** extend Phase 08 datasets, backtests and statistics, Phase 09 cross-market code, and Phase 10 workflows. Do not add a second queue, scheduler, backtester or statistics module.
  - **Providers:** state comes from recorded events. `live_tested` only after a real network success. Never derive spreads or ticks from OHLC.
  - **Partial data:** an acquisition that is not `completed` registers no dataset, and its workflow task fails (`data_incomplete` or `rate_limit_exhausted`).
  - **Records:** raw files are write-once and hash-verified. Provenance is immutable. Anomalous records are reported, never deleted. Synthetic series are never research-eligible.
  - **Evidence:** a dataset must pass its eligibility gate before an experiment uses it. Repeats (same config hash) are not independent evidence. Tradability stays `not_assessed`. Significance is not profitability.
  - **Controls:** acquisition and run controls accept loopback or trusted networks only, until Module 13.
- AMQI X rules (Phase 12):
  - **Provider independence:** `research/amqi_x/` never imports a provider or the gateway. A model may only narrate a stored record through the selected registry route, which is checked before and after the call. No provider is ever required.
  - **Reuse:** Phase 08 datasets, backtester, statistics and negative knowledge; Phase 09 detectors, ladder and challenge; Phase 10 workflows; Phase 11 acquisition. Do not add a second store, backtester or detector set.
  - **Rigor:** discovery sees the training split only. The sealed 15% holdout confirms findings and its reads are registered. The BH family is max(batch, effective ledger trials), so repeats never raise a grade.
    - Events are thinned to one per horizon.
    - Inactive (flat, zero-volume) bars are not events.
    - The magnitude baseline is per volatility state and UTC hour.
  - **Gates (0.12.1):** purged k-fold of the selection procedure gates `out_of_sample_validated`. Frozen-rule embargoed walk-forward after the training split, plus a holdout confirmation, gate `walk_forward_validated`. A new configuration past the 25-configuration holdout budget is refused without reading the holdout.
  - **Registry:** every study run, failed ones included, is a Phase 08 experiment (`amqi_x.study`) with a bar digest and a result hash. `director.reproduce` replays it on a snapshot of the knowledge state at its start. Do not add a second experiment table.
  - **Grades:** synthetic data is capped at `experimental`. Signed findings at `statistically_supported` or above are adversarially challenged before they are stored. `robust` needs the challenge.
  - **Calibration:** null scenarios must give no out-of-sample finding, and the positive control must be found. Re-run calibration after changing an engine.
  - **Records:** immutable, hashed, with lineage. Strategy results are candidates and never promoted.
  - Migration head was `0007_amqi` after Phase 12.
- Trading rules (Phase 13):
  - **Paper only:** no broker order path anywhere. The EA is read-only. The ladder's top state is `human_review_required`. The workflow permission `paper_trading` covers simulated fills; `trading`, `order_execution` and `broker_settings` stay forbidden.
  - **No LLM:** `research/trading/` imports no provider. MT5 telemetry, risk and execution never call a model.
  - **Reuse:** Phase 08 datasets and backtester, Phase 09 adversarial battery, AMQI X rigor, Phase 10 workflows, the Phase 08 experiment ledger. Do not add a second store, queue, backtester or ledger.
  - **Ladder:** each version is graded once. A change is a new version. The holdout is reserved per dataset with a 5-read budget and an access log, and a failed structure cannot retry on it.
  - **Risk:** 16 required limits, fail closed. Profiles are immutable versions written only through the trusted API with a reason. Unknown correlation counts as full.
  - **Bridge:** HMAC push from the EA, operator pairing, a per-field quality, no zero for a missing value, the login only as a hash, and a recorded time basis.
  - **Paper:** deterministic and causal, with a look-ahead guard. Recovery replays from saved state; never reconcile by inventing positions.
  - Migration head was `0008_trading` after Phase 13.
- Security rules (Phase 14):
  - **Every route has a policy.** Add a route only together with its entry in `backend/app/security/route_policy.py`. A missing entry is refused, and `test_route_inventory_equals_the_policy_table` fails.
  - **Enforced by default.** `THANOS_AUTH_MODE=disabled` is for local development and the earlier-phase behaviour tests only. Production refuses it. Do not weaken the settings validator.
  - **Agents.** Agents never gain a prohibited operation (`ai/core/governance.py`). Policies only narrow. Grants come from humans and expire. Engines call the governor before model calls and at workflow claims.
  - **Secrets.** Never log passwords, tokens, keys or recovery codes. Store tokens as hashes and secrets in the SecretBox. Never store a one-time secret in an idempotency record.
  - **Self-healing.** Only allowlisted, idempotent, bounded recovery actions may run, and none may change security, permissions, audit, code, trading rules or evidence. A real database restore stays manual.
  - **Backups.** Encrypted, verified, and restore-tested in a temporary database. Retention never removes the newest verified backup.
  - Migration head was `0009_security` after Phase 14.
- THANOS Infinity rules (after Phase 14, from the "THANOS ∞" directive):
  - **Reuse:** Infinity (`research/infinity/`, `/api/v1/infinity`, workflow `infinity.cycle`) writes to the AMQI X `KnowledgeStore`. New kinds and relations go into `KINDS` and `LINEAGE_RELATIONS`. Infinity has no tables and no migration of its own.
  - **Evidence:** levels 0–2 only; the directive was truncated after LEVEL 2, so do not invent higher levels. A positive classification needs the method's own validation, cycle-wide BH, no passing negative control, and (for `reproduced` or `independently_validated`) a fixed-structure replication on another dataset. A cycle never assigns `robust_under_stress` or `economically_relevant`, and never writes `fact`.
  - **Records:** a contradiction adds a record linking both claims; no conclusion is overwritten. "Novel" means novel to this store.
  - **Meta-research:** may tune only registered search parameters. Validation thresholds are protected. Every adoption is a version; rollback adds a version. The allocation is a recommendation and is never applied automatically.
  - **Boundaries:** no import of trading, broker, provider or security-policy code from `research/infinity/`.

- Release hardening rules (CP-043, MASTER PROMPT 29):
  - **Schema parity:** Migration head is `0013_test_reports`. A server builds its schema from Alembic and the phone from the ORM models; `backend/tests/test_schema_integrity.py` fails if they disagree on a table, column or nullability. A new column needs both a migration and the model change in the same commit.
  - **Phone upgrades:** every SQLite store opens through `ai.core.schema_upgrade.create_and_upgrade`, which adds only new nullable columns. A required column, a type change or a drop is refused by design: ship a reviewed migration and a phone data export first.
  - **Docs gate:** `scripts/check_docs_consistency.py` (CI) checks the head claims, the newest checkpoint, the app version and `docs/EXECUTION_JOURNAL.json`. Update them in the same commit as a checkpoint.
  - **APK gate:** `scripts/verify_apk.py` runs on every CI APK before it is kept.
  - **Lifecycle:** the strategy lifecycle is the Phase 13 ladder (`research/trading/validation.py`); `docs/MASTER_AUDIT_2026.md` maps the requested states onto it. Do not add a second ladder.

- Visual Universe rules (CP-057, `docs/VISUAL_UNIVERSE_AUDIT.md`):
  - **One theme:** `ThanosTheme` delegates to `InfinityTheme` (dark Command Desk palette). Do not add a second palette or hex colours in feature modules; use `Infinity.colors`, spacing, shapes and motion tokens. There is no light theme.
  - **AI core honesty:** `ThanosCore` shows an active state only from real backend/job/workflow state (`deriveAiCoreState`, `deriveAiCoreStateForRuns`); history returns Idle. Animate only when active, lifecycle STARTED and reduced motion off. Determinate rings need a real progress value.
  - **Command access:** the global sheet opens screens from `AppCommands` and sends free text to `POST /api/v1/ai/chat`; it is read-only, keeps input on error, and never trades, changes settings or runs shell commands.
  - **Shell:** `ThanosApp` uses a rail at 600 dp+ and bottom bar below; keep the existing NavHost routes and testTags when restyling.
  - **Screenshots:** `VisualUniverseScreenshotTest` renders fixture-state images to `docs/visual/` through Robolectric native graphics and `decorView.draw` (not device captures; `captureToImage()` times out).
- Pillar 1 rules (CP-044, `docs/NEXT_LEVEL_PLAN.md`):
  - **Fresh-process recovery:** only the first backend start in a new Python process may call `WorkflowEngine.release_dead_process_leases(live_worker)`. It reuses `_lease_lost`; a non-idempotent step is never retried, it becomes `outcome_uncertain`. Do not call it while another worker may share the database (Compose workers).
  - **Export format** `thanos.phone-data.v1` (`backend/app/phone_data.py`): never weaken scrypt parameters, the 12-character minimum, the position-bound nonces, the manifest checks or the `data/` path rule. Import never deletes the replaced data. Provider keys are never exported.
  - **Service:** `EmbeddedService` is sticky and starts the backend on a null intent; the Stop action is the owner's way out. Keep both.

## Validation remembered from Phase 01

- Local, Python 3.10.22: `29 passed, 2 warnings in 0.72s` from `backend` pytest. Ruff clean.
- Health probe: `200` with `status=ok`, service `thanos-ai`, version `0.1.0`.
- Readiness probe without a database URL: `200`, database `not_configured`.
- Docker, Gradle, and the Android SDK were not installed locally.
- GitHub Actions on `e3da94b` passed backend tests, secret scan, Compose config, Android JVM tests, and `assembleDebug`: https://github.com/hamahasan441-png/ThanosAi/actions/runs/48092009391
- GitHub Actions on `5bf797c` failed only `android-assemble`: https://github.com/hamahasan441-png/ThanosAi/actions/runs/48116350607 . The app could not see `okhttp3.OkHttpClient`. That type must stay inside `:core:network`.
- Ruleset `main CI required` (id 29028986) requires those five checks.

## Where to resume

`NEXT_ACTIONS.md` and `docs/IMPLEMENTATION_ROADMAP.md`.
