# Next actions

Phase 13 trading, MT5 bridge and paper trading (0.13.0) is on this branch. Do not start Phase 14 until the user sends that prompt.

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
- Keep live trading disabled. Adding an order path needs authentication (Module 13), an independent check and a human decision, none of which exist.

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
