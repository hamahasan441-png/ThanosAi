# Android testing

Phase 02 did not run Gradle. The environment that prepared this commit has no Android SDK.

Existing unit tests from Phase 01 (`SystemSnapshotTest`, `HealthApiTest`) were not re-executed here.

CI on `e3da94b` assembled a debug APK for the Phase 01 tree. That result does not cover the new `:feature:command` module. The next CI run is the first check.
