# Next actions

Phase 08 discovery and intelligence engine (0.8.0) is on this branch. Do not start Phase 09 until the user sends that prompt.

Phase 08 follow-ups:

- Run one real-market cycle. Steps:
  1. Import Dukascopy minute data for one symbol and a few months (`decode_bi5_bars` → CSV or `DatasetStore.save`) on a host that is not rate-limited.
  2. Run `POST /api/v1/discovery/cycles` and record the report hash.

  Do not claim real-market findings before that.
- Confirm CI on the Phase 08 commit: `backend-tests` (41 new tests), the `research/` lint, and `android-jvm` with `DiscoveryApiTest`.
- Apply `0003_research` to a real Postgres and record it. Until then it has run on SQLite only.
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
