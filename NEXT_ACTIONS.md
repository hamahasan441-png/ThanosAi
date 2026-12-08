# Next actions

Do not start these until the user sends `PROMPT 02/15 — ANDROID APPLICATION FOUNDATION`.

1. Read `AGENTS.md`, this file, `PROJECT_MEMORY.md`, and the Android modules before editing.
2. Do not treat the green `assembleDebug` as a finished app. Phase 02 deepens the existing client. Keep the dashboard honest: no fake connected backend.
3. Dependabot opened dependency pull requests after the first push. Review them separately. Do not merge the Android Gradle Plugin 9 or Retrofit 3 bumps without a compile on that branch.
4. Do not add Room, a chat UI, or a provider SDK unless Phase 02 asks for them.
5. After Phase 02, stop again. The following prompt is not authorized by this file.

The owner bypasses ruleset `main CI required`. Other contributors need a pull request and the five green checks: `backend-tests`, `secret-scan`, `compose-config`, `android-jvm`, `android-assemble`.
