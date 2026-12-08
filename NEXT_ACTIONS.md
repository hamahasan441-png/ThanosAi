# Next actions

Ready to read for PROMPT 06. Do not start that phase until the prompt arrives.

Phase 06 may begin from `ai/web/boundary.py`. `search` and `browse` raise `WebResearchNotEnabled`. `GET /api/v1/web/health` is the only web route. Playwright is not installed.

Still true, and not blockers for reading the code:

1. CI on `f9e5ad0` is green: https://github.com/hamahasan441-png/ThanosAi/actions/runs/48117730565 . All five jobs passed, including `android-assemble`. The failed run on `5bf797c` stays as history: https://github.com/hamahasan441-png/ThanosAi/actions/runs/48116350607 .
2. That assemble is a debug APK. It is not a device test and it does not make any module `VERIFIED`.
3. Do not install Playwright, Qdrant, Graphiti, or LangGraph without a pin, a startup test, and a license NOTICE.
4. Do not treat `owner_id` as a user. Do not place MT5 orders. Do not call a provider live and then claim it without recording the call.
