# Next actions

Phase 06 web read path and the review fixes (0.6.1) are on this branch. Do not start Phase 07 until the user sends that prompt.

1. Do not install Playwright, Crawl4AI, Browser Use, Qdrant, Graphiti, or LangGraph without a pin, a startup test, and a license NOTICE.
2. Do not treat a missing Brave key as a successful search. Do not call Brave live and then claim it without recording the call.
3. Do not follow redirects or fetch private addresses from `web.fetch`.
4. Do not treat `owner_id` as a user. Do not place MT5 orders.
5. CI on `0e30bb4` passed, including `android-assemble`: https://github.com/hamahasan441-png/ThanosAi/actions/runs/48121352018 . That is a debug APK, not a device test.
6. Confirm CI on the review commit, including the new Docker build step and `ResearchApiTest`, before calling it green.
7. To use reasoning, coding, or research agents with a live provider, set `THANOS_DECLARED_MODEL_TAGS`.
