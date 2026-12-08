# Next actions

Do not start these until the user sends `PROMPT 02/15 — ANDROID APPLICATION FOUNDATION`.

1. Read `AGENTS.md`, this file, `PROJECT_MEMORY.md`, and the Android modules before editing.
2. Read the GitHub Actions run for the Phase 01 commit. If `android-jvm` or `android-assemble` failed, fix the build from the log. Do not mark Module 01 `TESTED` without a passing command.
3. If `compose-config` failed, fix `infrastructure/docker/compose.yaml` from that log. Do not claim Compose was validated until the command exits 0.
4. Phase 02 should deepen the Android app that already exists: keep Hilt, Compose, Navigation, and the unprobed dashboard honest. Do not show a fake connected backend.
5. Do not add Room, a chat UI, or a provider SDK unless that prompt asks for them.
6. After Phase 02, stop again. The following prompt is not authorized by this file.

Maintenance that is not Phase 02: choose a license, and confirm required status checks against the live check names. The owner bypasses the Phase 01 ruleset so a red first run does not lock `main`.
