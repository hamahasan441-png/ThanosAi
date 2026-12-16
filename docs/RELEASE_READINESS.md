# Release readiness (CP-043)

**Verdict: PARTIALLY VERIFIED. Not a verified release candidate.** CP-055 adds Master Plan v1.0 WP0–WP10 in the working tree; the verdict is unchanged until the Android Gradle line, CI and the unavailable environment checks run (see CHECKPOINTS CP-055).

The prompt allows "VERIFIED RELEASE CANDIDATE" only when all fourteen acceptance criteria hold. They do not. Each is listed with its evidence or its exact blocker.

| # | Criterion | State | Evidence or blocker |
| --- | --- | --- | --- |
| 1 | Critical repository inconsistencies resolved | Met | Stale migration head, stale current line, stale README and Module 01 corrected; `check_docs_consistency.py` in CI |
| 2 | All required CI jobs pass | Met on `0bcc0cc` | 7/7 `success`, run https://github.com/hamahasan441-png/ThanosAi/actions/runs/49016112179 (`android-release` needs a manual dispatch). That run exposed 3 Redis tests skipped on the runner; on `ad5504e` (run https://github.com/hamahasan441-png/ThanosAi/actions/runs/49017543199) the job installs `redis-server`: `860 passed, 1 skipped` (Docker sandbox only), 7/7 `success` |
| 3 | No critical or high security vulnerability unresolved | Met for what was scanned | bandit (baseline), isolated pip-audit clean, secret scan clean, route policy complete. Android dependencies have no vulnerability scanner |
| 4 | Database migrations verified | Met | Single head `0013_test_reports`; upgrade/downgrade on PostgreSQL 16 (CI and local); Alembic head equals the ORM models (`test_schema_integrity`); additive phone upgrade tested for all seven stores |
| 5 | Embedded and Remote builds reproducible | Met in CI | `assembleRemoteDebug` and `assembleEmbeddedDebug` on every PR, both checked by `verify_apk.py`. Not built locally in this session (no Android SDK here) |
| 6 | Core quant research workflows pass | Met (automated, plus earlier real-data runs) | Full backend suite; real cycles CP-033–CP-039 |
| 7 | Data provenance and cross-source checks work | Met for covered instruments | Raw-file hashes, provenance, `POST /quant/crosscheck` (CP-041). Crypto and USDJPY have one source |
| 8 | Strategy lifecycle reproducible | Met in tests | Phase 13 ladder, versioned and graded once; Strategy DNA records hashed. No real strategy has passed the M15 gate |
| 9 | Paper trading independently validated | **Not met** | No paper run on fresh data by an independent check. Blocker: no strategy reaches `paper_eligible` on real data |
| 10 | Checkpoint recovery verified | Partly | Feed resume after a real timeout (CP-032); workflow lease recovery and backup restore tests. Not observed after Android process death |
| 11 | Android tested to the level reported | Met as reported | JVM, Robolectric, CI assemble, emulator smoke test. **Not run on a real phone**, and it is reported so |
| 12 | Documentation matches the implementation | Met for checked facts | `check_docs_consistency.py`; audit and status corrected |
| 13 | Known limitations documented | Met | `KNOWN_ISSUES.md`, `docs/INFINITY_KNOWN_LIMITATIONS.md`, `docs/MASTER_AUDIT_2026.md` |
| 14 | Release artefacts integrity-checked | **Partly** | Debug APKs checked in CI. The signed release APK 0.28.0 was verified locally with `apksigner` (CP-042, SHA-256 recorded there); the CI `android-release` job has never run. Blocker: repository secrets `THANOS_KEYSTORE_BASE64`, `THANOS_KEYSTORE_PASSWORD`, `THANOS_KEY_ALIAS`, `THANOS_KEY_PASSWORD` and a manual dispatch, both the owner's to do |

## APK artefacts

| Build | How it is produced | Where | Integrity |
| --- | --- | --- | --- |
| Remote debug | CI `android-assemble` | Runner only (not uploaded) | `verify_apk.py --debug --package ai.thanos.app` |
| Embedded debug | CI `android-embedded` | Artifact `thanos-phone-debug-apk` (`android/app/build/outputs/apk/embedded/debug/app-embedded-debug.apk`), 14 days | `verify_apk.py --embedded --debug --package ai.thanos.app.phone`, SHA-256 printed in the job log |
| Embedded release 0.28.0 (signed) | Local, owner's key (CP-042) | Delivered privately to the owner; never committed or published | `apksigner verify` (v2), file SHA-256 `d932b5c6938f3abc12817c53bd9e9e39b6f4a1c9f8528acbb84902bcf0517e63` (CP-042) |
| Embedded release (CI) | CI `android-release`, manual | Not uploaded (public repository) | `apksigner` + `verify_apk.py --release` |

No APK was built in this session: the container has no Android SDK, and the signing key is not here (it must not be).

## What would move the verdict

1. The owner adds the four signing secrets and dispatches `android-release` once; the job must pass.
2. The signed APK runs on a real phone: setup, target, acquisition, one cycle, kill the app mid-cycle, reopen; the result is recorded in a checkpoint.
3. A strategy reaches `paper_eligible` on real data and a paper run on bars newer than its holdout is checked independently. If none does, criterion 9 stays open, honestly.
