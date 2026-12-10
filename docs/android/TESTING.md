# Android testing

Phase 02 did not run Gradle. The environment that prepared this commit has no Android SDK.

Existing unit tests from Phase 01 (`SystemSnapshotTest`, `HealthApiTest`) were not re-executed here.

CI on `e3da94b` assembled a debug APK for the Phase 01 tree. That result does not cover the new `:feature:command` module. The next CI run is the first check.

## Infinity (CP-023)

Executed locally with Gradle 8.14.3 and SDK platform 35:
`gradle :domain:test :core:network:test :data:test :feature:infinity:testDebugUnitTest :app:assembleDebug`, which gave BUILD SUCCESSFUL.

| Module | Tests | Failures |
| --- | --- | --- |
| `:domain` | 16 | 0 |
| `:core:network` | 61 | 0 |
| `:data` | 6 | 0 |
| `:feature:infinity` | 15 (Compose UI on Robolectric) | 0 |

- **CI.** `android-jvm` now also runs `:data:test`, and `android-assemble` runs `:feature:infinity:testDebugUnitTest`.
- **Mirror.** Maven Central answered 429 in the sandbox, so the local run resolved it through Google's Maven Central mirror. A local Gradle init script did this; nothing was committed.

