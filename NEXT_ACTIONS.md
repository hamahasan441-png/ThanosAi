# Next actions

**CP-057 (Visual Universe: one dark Command Desk theme, AI core and shared primitives, adaptive shell, command access bar, restyled Command Center and secondary screens) is done in code on branch `visual-universe-cp057`; the newest checkpoint is CP-057.** Scope, the 30-screen audit, screenshots and limits are in `docs/VISUAL_UNIVERSE_AUDIT.md` and CHECKPOINTS CP-057. Verified locally with JDK 17 / Gradle 8.11.1 / Android SDK 35: 325 JVM/Robolectric tests passed and `:app:assembleRemoteDebug` built. **Next:** restyle the remaining raw screens (Market Intelligence, Quant Lab, Trading Center, Security Center); add the missing screens (AI Reasoning Center, Knowledge documents, Risk Center, Walk-forward Lab, Experiment Archive, System Diagnostics, watchlist, instrument detail, full chart); run CI, `assembleEmbeddedDebug`, and a real-phone pass including TalkBack, large font scale and the expanded rail layout (NOT RUN here).

**CP-056 (market-science knowledge, point-in-time fundamentals gate, 11-section reasoning engine, extended indicators and backtest metrics) is done in code.** Scope and limits are in CHECKPOINTS CP-056, `docs/MARKET_SCIENCE_KNOWLEDGE.md` and `docs/MASTER_INTELLIGENCE_GAP_REPORT.md` (`MI-*` tasks in `docs/EXECUTION_JOURNAL.json`). **Next:** Android screens for AI reasoning, learning, risk, walk-forward and data health (still missing after CP-057); fundamental/macro and behavioural data feeds; connecting the file-backed knowledge base to AMQI X, Infinity memory and Android; CI, Docker/PostgreSQL/Redis tests and a real-phone run (NOT RUN here).

**Master Plan v1.0 (THANOS Command) WP1–WP10 is implemented in code on top of PR #55 WP0; checkpoint CP-055.** WP1–WP10 and their backend tests are in this branch; see CHECKPOINTS CP-045 … CP-055 and `docs/EXECUTION_JOURNAL.json` (`MP1-WP*`). **Next:** run the Android Gradle line and CI on a machine with the Android SDK (NOT RUN here), run the Docker/PostgreSQL/Redis tests, then try the app on a real phone. The owner's original is `docs/MASTER_PLAN_V1.md`.

**CP-044 (Pillar 1: surviving Android, export and import, app 0.29.0) is done in code; the real-phone run is the owner's.** The plan after the release track is `docs/NEXT_LEVEL_PLAN.md`.

**CP-043 (master audit and release hardening) is done.** The short, prioritised release track is `docs/NEXT_ACTIONS.md`; progress is machine-readable in `docs/EXECUTION_JOURNAL.json`. The verdict is PARTIALLY VERIFIED (`docs/RELEASE_READINESS.md`). The milestone history below is kept as written.

THANOS Infinity M1–M16 is merged (PRs #32–#41), with CI fixes in PR #40; all sixteen milestones of `docs/INFINITY_MASTER_PLAN.md` are built. M17, the Live Cognition Observatory (CP-029, beyond the original plan, at the user's request), is on `claude/infinity-m17-1796936655`. See `docs/INFINITY_OBSERVATORY.md` and `docs/INFINITY_NEXT_ACTIONS.md`. Next for Infinity:

- Confirm CI on the M17 commit. The last main run (`f2a42f2`) failed only `android-assemble`, on HTTP 429 from Maven Central while downloading Robolectric, not on the code.
- Observatory follow-ups: open the Live section on a device against a backend with a running worker, and run several clients at once. See `docs/INFINITY_NEXT_ACTIONS.md` item 10.
- M18, THANOS on the phone alone (CP-030, merged as PR #43; emulator run CP-031): install the CI artifact `thanos-phone-debug-apk` on the phone and run it. On an x86_64 emulator the backend started inside the app and the owner was created; sign-in, a cycle and the Live screen on Android have not run yet. See `docs/INFINITY_PHONE.md` and `docs/INFINITY_NEXT_ACTIONS.md` item 11.
- M19, live market data (CP-032, branch `claude/m19-market-data-1796975530`): Dukascopy tick bars with a measured spread, and feeds that record closed bars with checkpoints, a gap ledger and snapshots. Next:
  - follow a feed on the phone build for a day and record what Android allows while the app is in the background;
  - re-fetch `no_data` hours that Dukascopy publishes late (today they stay gaps);
  - Binance `bookTicker` quotes for crypto spreads;
  - use a feed snapshot as the fresh holdout that M9 and the Phase 13 ladder are waiting for.
  See `docs/QUANT_LAB.md` §12 and `docs/INFINITY_NEXT_ACTIONS.md` item 12.
- M20–M26, the approved plan for the thirteen-item request (one commit and one checkpoint per milestone; a new branch from main whenever the previous pull request was merged):
  - M20 (CP-033) is done and merged (PR #47, `78c4060`): extension feeds, signed flow, the catalogue and resolver, holdout retirement, and a real forward holdout.
  - M21 (CP-034) is done: market physics estimators, four physics templates and the profile route. CI passed 7/7 on `f53e0aa` (draft PR #48).
  - M22 (CP-035) is done on the same branch (CI passed 7/7 on `29b60b8`): GP-2 (Pareto front, PySR score, constant refinement) and the template verifier. The four M21 physics records are `out_of_sample_supported` on the forward holdout.
  - M23 (CP-036) is done on the same branch: order flow (Kyle λ with HAC errors, Amihud, Roll and Corwin–Schultz, VPIN), PELT and BOCPD, the regime timeline, the `structural_break` kind, two compute routes, and the Quant Lab Liquidity and Regimes sections. Kyle λ is `out_of_sample_supported` on the BTC and ETH forward holdouts (a positive control); drift regimes were rejected. See CHECKPOINTS CP-036.
  - M24 (CP-037) is done on the same branch (CI passed 7/7 on the M23 commit `71bb9b3`): tick replay from the stored raw Dukascopy files (paper only, a full rebuild check, `simulator.fill_quote`), measured costs, the Phase 08 `series` condition, Strategy DNA measured costs and context filters, five routes, and the Quant Lab Replay player. Real EURUSD replay done; Strategy DNA on real data not run (no record passes the M15 gate). See CHECKPOINTS CP-037.
  - M24 was merged with M21–M23 as PR #48 (`d69066d`); CI passed 7/7 on `b5b3458`.
  - CP-038 (user request, between M24 and M25, branch `claude/keyless-search-models-ratelimits-…`): keyless web search with fallback, changeable provider models, and HTTP 429 handling. Next for it:
    - on the phone, search once and record which provider answered;
    - add a provider key, Discover, Use one model, and send one chat; record the outcome as live only if the request succeeded;
    - watch for a real provider 429 and check that the wait shown matches the provider's hint.
  - CP-038's CI passed 7/7 on `0cacb22` (draft PR #49).
  - M25 (CP-039) is done on the same branch: research programmes bound to a feed (snapshot-driven rounds, pre-registration, a forward holdout per round, one verification per candidate; pause, resume, stop), the workflow `infinity.program`, seven routes, observatory Data and Programmes lanes, and the Android Programmes tab. Real BTCUSDT H1 programme: 1 of 3 pre-registered candidates `robust_under_stress` (a bar-range equation), 2 rejected. Next for it:
    - a person retires the real programme's holdout (reason ≥ 10 characters), and a second round runs on later bars;
    - run a programme on the phone build.
  - M25 was merged with CP-038 as PR #49 (`fc96a6a`); CI passed 7/7 on `2e3615b`.
  - M26 (CP-040) is done on `claude/m26-release-apk-…` (draft PR #50):
    - the Quant Lab Physics section;
    - the Live feed price line, with the regime band and physics gauges on request;
    - `quant/{section}` routes, home research links and the Programmes route.
    Next for it: open these screens on a device.
  - M27 (CP-041) is done in part on the same branch, at the user's request (2026-12-12):
    - a research focus: up to three targets (pair and timeframe) picked in the app. Autonomous scans need it, and work outside it is refused while it is set;
    - Kraken as a second keyless source (EURUSD, GBPUSD, USDCHF, AUDUSD, USDCAD; last 720 bars);
    - ECB reference rates and a cross-source check.
    Next for it:
    - re-run the Dukascopy probe when it answers fully, then add NZDUSD, Dukascopy history for the three new pairs and the six index CFDs, each only after a verified probe;
    - set a target and run a cycle from the picker on a device.
  - M28 (CP-042) is done: the signed release APK 0.28.0, smoke-tested on an emulator and sent to the owner only. Next for it:
    - install it on the phone (uninstall the debug build first; see `docs/INFINITY_PHONE.md`), set a target, acquire it and run a cycle;
    - keep the keystore and `keystore.properties` somewhere safe outside the phone.
  See `docs/INFINITY_MASTER_PLAN.md` and `docs/INFINITY_NEXT_ACTIONS.md` items 13 to 20.
- Self-improvement follow-ups:
  - build `thanos-sandbox-research:0.16` where Docker runs, and run one real gate on a harmless proposal;
  - a second person approves it, and a person applies the patch and runs the full suite.
  See `docs/INFINITY_NEXT_ACTIONS.md` item 9.
- Strategy DNA follow-ups:
  - a real `next_ret` finding that M9 judges `robust_under_stress`, which none is yet;
  - bars newer than each dataset M9 read, for an independent Phase 13 holdout;
  - measured costs: the observed spread is done (M24, Dukascopy tick datasets); commission and slippage are not in the data;
  - causal M10 features in a `finding` condition.
  See `docs/INFINITY_NEXT_ACTIONS.md` item 8c.
- Template follow-ups: the template verifier exists (M22, CP-035); it still needs a stress suite and a cost model before any template record could be `robust_under_stress`. M9 on the real-data OU volatility and EURUSD P-feedback equations once a fresh holdout exists; spread and signed-flow data for Glosten–Milgrom and Kyle lambda (M23). See `docs/INFINITY_NEXT_ACTIONS.md` items 8b and 15.
- Run an isolated parallel cycle on the Compose worker (`docker compose up`) and compare the reported host with the API's. Neither the worker container nor Docker was run for M13 (no Docker daemon).
- Compute hardening: a separate user and a cgroup or container per job, kernel-measured usage, and cross-worker scheduling. See `docs/INFINITY_NEXT_ACTIONS.md` item 8a.
- Live provider tests (M12): configure one provider key on a backend (environment only), run `POST /api/v1/ai/intelligence/probes`, and record the result as live only if a real request succeeded. No provider has been called for real.
- Install the debug APK on an emulator and walk the Idea Lab, the compute panel and the Improvements tab against a running backend. Nothing has been run on a device.
- Receive the rest of the directive: §12 after "LEVEL 2 — INITIAL EXPERIMENT", and the texts of §6, §9 and §10, to check M14–M16 against them.
- The master plan has no milestone after M16. Further work needs the user's direction, preferably in a new session. M14, M15 and M16 were started in the previous milestone's session only because the user asked for them explicitly.

Phase 14 security and governance (0.14.0) is on this branch. Do not start Phase 15 until the user sends that prompt.

Phase 14 follow-ups:

- **CI.** Confirm CI on the Phase 14 commits:
  - `backend-tests` now runs against a PostgreSQL service, so the Postgres tests no longer skip;
  - the new `security-scan` job runs bandit with the baseline, and pip-audit;
  - `android-jvm` with `SecurityApiTest`;
  - `android-assemble` with the Security Center.
- **Deploy.**
  1. Set `THANOS_SECRET_KEYS` (from `python -m app.security.cli generate-key`).
  2. Apply `0009_security` with `alembic upgrade head`.
  3. Run `python -m app.security.cli bootstrap-owner`.
  4. Sign in from the Android app.
  5. Create named users with the least role they need.
- **MT5.** Issue a per-terminal key (`POST /api/v1/security/mt5/keys`), put it in the EA inputs, and compile the EA. Leave `THANOS_MT5_LEGACY_V1` off.
- **Backups.** Copy the `thanos_backups` volume off the host on a schedule. Drill a real restore into a new PostgreSQL database, following `docs/PHASE14_BACKUP_RECOVERY.md`, and record it.
- **Notifier.** Connect a real incident notifier (webhook or pager) behind `Notifier.notify`.
- **Scaling out.** Before running several API replicas, move rate limits and breaker state to a shared store, or to the reverse proxy.
- **Audit anchor.** Publish the audit chain head somewhere a database owner cannot rewrite, such as a signed file or an external log.
- **Restore tool.** Add a production restore tool that targets PostgreSQL. Today a restore is a manual procedure.
- **Android.** Assemble the release APK with network access, and exercise the Security Center on a device (sign-in, read-only observer, an owner action).
- **Live trading.** Keep it disabled. Phase 14 adds the authentication and governance that an order path would need, but no order path, independent check or human decision exists.


Phase 13 follow-ups:

- Confirm CI on the Phase 13 commit:
  - `backend-tests` (`tests/test_phase13.py`; the Postgres test skips without `THANOS_TEST_POSTGRES_URL`);
  - `android-jvm` with `TradingApiTest`;
  - `android-assemble` with the Trading Center.
- Ask the user for the text of Prompt 13 after "Keep external network access disabled unless a future se". Build those parts only from that text.
- Compile `ThanosBridge.mq5` in MetaEditor and attach it to a demo account. Record the first real `hello`, account, symbols, quotes and bars, and the measured clock offset. Until then the bridge is tested only against the protocol.
- Apply `0008_trading` with `alembic upgrade head` on the deployment Postgres.
- Put the backend behind a TLS reverse proxy on port 443 for MT5 WebRequest, on a private network only.
- Run a forward paper account on MT5 bars for a strategy that reaches `paper_eligible` on real data. None does today.
- Move `evaluate` into a worker workflow if tuning grids make it slow.
- Keep live trading disabled. Adding an order path needs authentication (added in Phase 14), an independent check and a human decision; the last two do not exist.

Phase 12 AMQI X (0.12.1) follow-ups:

Phase 12 follow-ups:

- Confirm CI on the Phase 12 commit:
  - `backend-tests` (`tests/test_phase12.py`; the Postgres test skips without `THANOS_TEST_POSTGRES_URL`);
  - `android-jvm` with `AmqiApiTest`;
  - `android-assemble` with Quant Lab section F.
- Apply `0007_amqi` with `alembic upgrade head` on the deployment Postgres.
- Ask the user for the text of Prompt 12 after "15.1 Negative Knowledge Engine". It was truncated. Build those sections only from that text.
- Extend per-fold refitting in purged CV to motif, grammar and genome rules. Today only hypothesis-lab thresholds are refit.
- Move `POST /amqi/experiments/{id}/reproduce` to a worker workflow if reproductions of long studies are needed. It runs in the request today.
- Extend the adversarial challenge to direction-free (magnitude) outcomes. Until then they cannot reach `robust_under_adversarial_testing`.
- Re-test the EURUSD M1 grammar findings in CHECKPOINTS CP-016 on a longer and later Dukascopy window before reading anything into them. Run a null calibration on M1-like synthetic data with session seasonality.
- Do not expose `/api/v1/amqi` beyond a trusted network until Module 13. Do not promote a strategy candidate to paper or live trading.

Phase 11 follow-ups (still open unless noted):

- Confirm CI on the Phase 11 commit:
  - `backend-tests` (`tests/test_phase11.py`; the Postgres test skips without `THANOS_TEST_POSTGRES_URL`);
  - `android-jvm` with `QuantApiTest`;
  - `android-assemble` with the Quant Lab sections.
- Apply `0006_quant` with `alembic upgrade head` on the deployment Postgres before starting the API there.
- Import one real MT5 CSV export with spreads through `THANOS_QUANT_IMPORT_PATH`. Then run a `spread_sensitive_research` experiment. Do not claim spread-sensitive results before that.
- Acquire XAUUSD from Dukascopy through `/api/v1/quant/acquisitions` and record the quality state. Phase 09's XAUUSD run is still missing.
- Propagate workflow cancel to quant records (KNOWN_ISSUES Phase 11 item 4).
- Do not expose `/api/v1/quant` beyond a trusted network until Module 13 adds authentication.
- Do not register a partial acquisition, derive spreads or ticks from candles, or set `live_tested` without a real network success.

Phase 10 follow-ups:

- Run `docker compose up` with the `worker` service on a host with Docker. Record the `/api/v1/workflow-system` output showing queue `redis` and an active worker.
- Confirm CI on the Phase 10 commit:
  - `backend-tests`: the Phase 10 Postgres test skips without `THANOS_TEST_POSTGRES_URL`, and the Redis tests skip without `redis-server`;
  - `android-jvm` with `WorkflowApiTest`;
  - `android-assemble` with the Workflows screen.
- Apply `0005_workflows` to the deployment Postgres with `alembic upgrade head` before starting the API there.
- Do not expose `/api/v1/workflow-*` beyond a trusted network until Module 13 adds authentication. `THANOS_WORKFLOW_TRUSTED_NETWORKS` is not authentication.
- Do not register a task that declares `trading`, `order_execution`, `broker_settings`, `shell`, `code_execution`, `source_write`, `git_push` or `security_policy`. The registry refuses them; do not weaken that check.
- Propagate workflow cancel to Phase 08/09 jobs a step already submitted (KNOWN_ISSUES Phase 10 item 4).

Phase 09 follow-ups:

- Run XAUUSD (and one FX pair) on a host that Dukascopy does not rate-limit:
  1. `POST /api/v1/intelligence/acquire` for at most 400 days.
  2. Resample to H1 with `POST /api/v1/discovery/datasets/resample`.
  3. `POST /api/v1/intelligence/research` at depth `standard`.
  4. Record the report hash.

  Do not claim gold or FX findings before that.
- Re-run the BTCUSDT/ETHUSDT study on data after 2025-12-01 (the relationship is `needs_revalidation`) and see whether the London-session and volatility-precursor findings hold.
- Run `POST /api/v1/intelligence/challenge` on the validated precursor patterns before treating any of them as robust.
- Confirm CI on the Phase 09 commits: `backend-tests` (35 Phase 09 tests), `android-jvm` with `IntelligenceApiTest`, and `android-assemble` with Market Intelligence.
- Apply `0003_research` and `0004_intelligence` to a real Postgres and record it. Until then they have run on SQLite only.
- Do not expose `/api/v1/intelligence` beyond localhost until Module 13 adds authentication: pattern review takes a free-text actor.
- Do not route `research_context` into an execution path. It is advisory, and `consume(mode="live")` must keep raising.

Phase 08 follow-ups:

- CI on the Phase 08 commit `60c137b` passed (run 48172773344). PR #25 was squash-merged as `5812ef5`.
- Do not expose `/api/v1/discovery` beyond localhost until Module 13 adds authentication: promotion to `paper_candidate` takes a free-text approver.
- Do not add a `live` status or bypass `LivePromotionRefused`. Paper trading belongs to Module 12.

Earlier follow-ups:

1. Do not install Playwright, Crawl4AI, Browser Use, Qdrant, Graphiti, or LangGraph without a pin, a startup test, and a license NOTICE.
2. Do not treat a missing Brave key as a successful search. Do not call Brave live and then claim it without recording the call.
3. Do not follow redirects or fetch private addresses from `web.fetch`.
4. Do not treat `owner_id` as a user. Do not place MT5 orders.
5. CI on `0e30bb4` passed, including `android-assemble`: https://github.com/hamahasan441-png/ThanosAi/actions/runs/48121352018 . That is a debug APK, not a device test.
6. Confirm CI on the review commit, including the new Docker build step and `ResearchApiTest`, before calling it green.
7. To use reasoning, coding, or research agents with a live provider, set `THANOS_DECLARED_MODEL_TAGS`.
8. Confirm CI on the Phase 07 commit: `backend-tests` (the real Docker test skips on CI without the sandbox image), `android-jvm` with `EngineeringApiTest`, and `android-assemble` with the Engineering Center.
9. Build `infrastructure/docker/sandbox-python.Dockerfile` on a host with Docker and PyPI access, then run `pytest backend/tests/test_phase07.py -k docker` to record the real sandbox test there.
10. Before using the engine with a live model: set `THANOS_ENGINEERING_ROOTS`, a provider, and `THANOS_DECLARED_MODEL_TAGS` with a `coding` tag, then run one small workflow C task and record the result. Do not claim the engine was live-tested before that.
11. Do not expose `/api/v1/engineering` beyond localhost until Module 13 adds authentication for approvals.
12. Do not mount the Docker socket into the backend container to make the sandbox "work" in Compose. A separate runner service needs its own design.
