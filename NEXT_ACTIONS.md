# Next actions

Ready for PROMPT 06. Do not start it until that prompt arrives.

Phase 06 may begin from `ai/web/boundary.py`. `search` and `browse` raise `WebResearchNotEnabled`. `GET /api/v1/web/health` is the only web route. Playwright is not installed.

Still true, and not blockers for reading the code:

1. This audit commit is the Phase 06 base. It is pushed to `main`. CI for it has not been seen yet.
2. CI for this commit, including Android assemble, has not been seen yet.
3. Do not install Playwright, Qdrant, Graphiti, or LangGraph without a pin, a startup test, and a license NOTICE.
4. Do not treat `owner_id` as a user. Do not place MT5 orders. Do not call a provider live and then claim it without recording the call.
