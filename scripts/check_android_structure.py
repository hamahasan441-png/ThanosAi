"""Confirm the Android foundation files exist. This does not compile the app."""

from __future__ import annotations

import sys
from pathlib import Path

REQUIRED = (
    "android/settings.gradle.kts",
    "android/build.gradle.kts",
    "android/gradle/libs.versions.toml",
    "android/app/src/main/AndroidManifest.xml",
    "android/app/src/main/java/ai/thanos/app/MainActivity.kt",
    "android/domain/src/main/kotlin/ai/thanos/domain/SystemSnapshot.kt",
    "android/domain/src/test/kotlin/ai/thanos/domain/SystemSnapshotTest.kt",
    "android/data/src/main/kotlin/ai/thanos/data/UnprobedStatusRepository.kt",
    "android/core/network/src/main/kotlin/ai/thanos/core/network/HealthApi.kt",
    "android/core/network/src/test/kotlin/ai/thanos/core/network/HealthApiTest.kt",
    "android/core/design/src/main/kotlin/ai/thanos/core/design/Theme.kt",
    "android/feature/dashboard/src/main/kotlin/ai/thanos/feature/dashboard/DashboardScreen.kt",
)


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parents[1]
    missing = [relative for relative in REQUIRED if not (root / relative).is_file()]
    if missing:
        print("android structure check failed:")
        for relative in missing:
            print(f"  missing {relative}")
        return 1
    print(f"android structure present ({len(REQUIRED)} paths); compile was not run by this script")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
