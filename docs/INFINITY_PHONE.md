# THANOS on the phone alone (Infinity M18)

The user has no server, no Windows computer and does not want Termux. They have an Android phone and provider API keys. M18 puts the whole backend inside the APK: the API, the workflow worker, the research engines and every store run in the app's own process.

## How it is built

| Part | Where | What it does |
| --- | --- | --- |
| In-process runtime | `backend/app/embedded.py` | Production settings rooted in the app's private directory. The API (uvicorn), the workflow worker and self-healing run as threads of one process. SQLite stores; no Redis (the worker reads the outbox table). |
| Bridge | `app.embedded.Bridge`, `android/embedded/src/main/python/thanos_phone.py` | `start`, `stop`, `status`, `has_owner`, `create_owner`, `local_session` (WP0: the owner's session with no typed password), export/import. Plain arguments in, JSON text out, no exception crosses into Kotlin; the session token is never logged. |
| Python in the APK | `android/embedded` (Chaquopy 17.2, Python 3.13) | Packages `android/embedded/requirements.txt` and copies `backend/app`, `ai` and `research` at build time (tests and caches excluded). arm64-v8a only. |
| pydantic-core | `scripts/android/build_pydantic_core_wheel.sh` | Compiled from the PyPI source release with the NDK against Chaquopy's Python. Both downloads are pinned by SHA-256. Nothing built is committed. |
| Phone logic and setup screen | `android/feature/embedded` | `EmbeddedController` reports what Python said and signs the owner in (WP0); `ProviderKeyVault` keeps keys sealed; `EmbeddedSetupScreen` is the WP0 gate (backend status only, no login) and `EmbeddedSettingsScreen` holds the keys and the data export/import inside the app. |
| Android pieces | `android/embedded` | `ChaquopyBridge`, `KeystoreSecretBox` (AES-256-GCM, key in the Android Keystore), `EmbeddedService` (foreground service while the backend runs). |
| App flavors | `android/app` | `remote` is the previous app, unchanged. `embedded` (`ai.thanos.app.phone`) talks to `http://127.0.0.1:8765/api/v1/` and opens on the setup screen. |

## What stays exactly as strict as on a server

- **Production settings.** `THANOS_APP_ENV=production`, enforced authentication and AES keys required. The same validator refuses live trading, and nothing on the phone can set it: the app passes provider keys only, from an allowlist (`PROVIDER_KEYS`), and any other name is refused.
- **Loopback still needs a session.** The API listens on `127.0.0.1` only (`EmbeddedServer` refuses any other host). Other apps on the same phone can reach loopback, so every route still needs a session, exactly as on a server. An unauthenticated call to loopback is 401.
- **Cleartext.** The `embedded` flavor allows cleartext to `127.0.0.1` only. Every other host is HTTPS with system trust anchors.
- **Owner.** Created once and refused once any user exists. On a fresh phone the owner is created automatically (see *No login* below); the `create_owner` call and its audit entry are unchanged and still used as the two-factor fallback.

## No login on the phone (Master plan v1 WP0, 0.30.0)

The phone has one user — the person holding it — so it has no login screen, yet HTTP stays authenticated.

- **The backend signs the owner in, in process.** On first use the Chaquopy bridge calls `embedded.local_session`, which bootstraps the sole owner through `IdentityService.bootstrap_local_owner` (username `owner`, a random `secrets.token_urlsafe(48)` password that is hashed and immediately discarded — never stored, shown or logged) and then mints a normal `SecSession` through `issue_local_session`. That method shares the private `_new_session` with `login`, so the session is in every way an ordinary one; `login` itself is unchanged.
- **The token lives in the Keystore.** `Bridge.local_session` returns the token once as JSON (and never writes it to a log); Kotlin stores it in `KeystoreTokenStore`. On a 401 the client re-mints once through the bridge and retries the request (`TokenSource.refresh` + `AuthInterceptor`). The remote flavour has no bridge, so it still sends the user to sign in.
- **Nothing is weakened.** The settings validator is untouched (`auth_mode` stays `enforced`); there is **no** HTTP route that mints a session without credentials — only the in-process bridge can. If the owner has two-factor sign-in, or an imported install has more than one account, the local session is refused (`mfa_enabled` / `not_single_owner`) and the app falls back to the in-app Security Center sign-in.

## Secrets on the phone

| Secret | Where it is | Never |
| --- | --- | --- |
| AES key ring (`THANOS_SECRET_KEYS`) | `files/thanos/secret_keys`, mode 0600, generated once with `secrets`; a damaged or empty file stops the start rather than being replaced | in source, logs or BuildConfig |
| Provider keys | private preferences, each sealed with AES-256-GCM under a Keystore key (`thanos_provider_keys`) | shown again after saving, returned by the bridge, or put in the environment, a file or a log |
| Session token | the existing `KeystoreTokenStore` | — |

The app excludes all of its data from cloud backup and device transfer (`data_extraction_rules.xml`, `allowBackup=false`). Anyone with root on the phone can read the app's files; the threat model is the same as a server's disk.

## What does not work on a phone, and says so

- **Process isolation (M13).** Android apps cannot start a Python interpreter as a child process. `isolation.available()` reports this, so `isolation=process` is refused with `isolation_unavailable` instead of failing job by job. Cycles run in-process.
- **Docker gates.** The engineering sandbox and the M16 regression gate are `not_configured` (`sandbox_runtime=disabled`).
- **Package versions.** Chaquopy publishes numpy 1.26.2 and cryptography 42.0.8 for Android; the server uses numpy 2 and cryptography 43+. The backend suite was run with the phone versions (see CP-030). The only difference was the M13 test that expects a 128 MB child process to fail: with numpy 1.26 a job fits in 128 MB. That test covers child processes, which the phone does not have.
- **Emulators.** The released APK is arm64 only. For an x86_64 emulator, build it with the x86_64 wheel and `-Pthanos.abis=x86_64` (below). Without KVM the emulator emulates the CPU in software: the backend took about 7–8 minutes to start there (CP-031), which says nothing about a phone.
- **Battery and memory.** Long research cycles use the CPU. A foreground notification keeps the process alive while the backend runs; Android may still stop it under memory pressure. The app then shows the setup screen again with the reason.

## Getting the APK without a computer

CI job `android-embedded` builds the wheel, then `:app:assembleEmbeddedDebug`, and keeps `app-embedded-debug.apk` as the artifact `thanos-phone-debug-apk` for 14 days.

1. Open the repository's **Actions** tab in a phone browser (signed in to GitHub), choose a green **CI** run, and download **thanos-phone-debug-apk**.
2. Unzip it (Android's Files app can), open `app-embedded-debug.apk`, and allow installing from that source.
3. Open **THANOS**. Wait for **Backend: running**; from 0.30.0 the app signs you in and opens straight to THANOS Command — there is no login. Add provider keys in **Settings**. (On a build before 0.30.0, you create the owner on the setup screen and sign in.)

It is a debug-signed build. A release-signed APK needs a keystore that this repository must never contain; that stays with the owner.

## The signed release APK (M28)

From version 0.28.0 (versionCode 2) the app has a release build type, signed with the owner's key:

- **Where the key comes from.** Environment variables `THANOS_KEYSTORE_FILE`, `THANOS_KEYSTORE_PASSWORD`, `THANOS_KEY_ALIAS`, `THANOS_KEY_PASSWORD`, or an ignored `android/keystore.properties` (`storeFile`, `storePassword`, `keyAlias`, `keyPassword`). Neither is ever committed; `.gitignore` covers `*.jks`, `*.keystore` and `keystore.properties`. Without them the release APK is built **unsigned** and cannot be installed.
- **Build:** `gradle :app:assembleEmbeddedRelease -Pthanos.buildPython=$(which python3.13)`. R8 is off (no tested keep rules yet for Hilt, kotlinx.serialization and the Python bridge).
- **CI:** the job `android-release` runs only on a manual dispatch and needs the repository secrets `THANOS_KEYSTORE_BASE64`, `THANOS_KEYSTORE_PASSWORD`, `THANOS_KEY_ALIAS`, `THANOS_KEY_PASSWORD`; without them it fails and names the missing ones. The repository is public, so the job does **not** upload the APK: it verifies the signature and prints the certificate digest.
- **Keep the keystore.** Every later release must be signed with the same key, or Android refuses to install it over the old one. A lost key means uninstalling, which deletes the app's data.

### Moving from a debug install to the release APK

The debug APK and the release APK are signed with different keys, so Android will not update one with the other:

1. Note what you need again: the owner name and password, and any provider keys. The app keeps no copy outside its private storage (`allowBackup=false`), so **uninstalling deletes the owner, keys, datasets and research records**. Builds up to 0.28.0 have no export. From 0.29.0, export first (see *Your data: export and import* below) and import after reinstalling; provider keys still have to be entered again.
2. Uninstall the debug THANOS.
3. Install `thanos-0.28.0-phone-arm64-release.apk`.
4. Open THANOS, wait for **Backend: running**, create the owner again, add the provider keys, and set the research target.

Later release versions signed with the same key install over this one and keep the data.

## Surviving Android (Pillar 1, 0.29.0)

Android may stop the app's process at any time, even with the foreground notification. What happens then:

- **The service is sticky.** Android restarts it after a kill; with no intent from the app, the service starts the backend itself. The notification has a **Stop** action, which stops the backend and the service.
- **Leased steps come back at once.** The first start in a new process hands every running step whose lease belonged to the killed process back to the workflow engine (`WorkflowEngine.release_dead_process_leases`), instead of waiting up to 60 s for leases to expire. An idempotent step runs again from its checkpoint; a step that may already have acted (non-idempotent) is marked `outcome_uncertain` and its run waits in **Workflows** for the owner's review. Nothing is retried that could act twice.
- **The setup screen says so:** "Android stopped THANOS while it worked; it has resumed", with how many steps run again and how many wait for review.
- **Measured resources:** while the setup screen shows, the Backend panel lists the process's memory (VmRSS), CPU time, the data directory's size and free space, polled every 5 s. A value the phone does not expose is left out, never shown as zero.

Not run on a real phone: the sticky restart, the Stop action and the numbers. Some vendors (aggressive battery savers) never restart sticky services; then THANOS resumes the next time the app is opened.

## Your data: export and import (Pillar 1, 0.29.0)

On the setup screen, **Your data**:

- **Export…** asks for a passphrase twice (12 characters or more), then where to save the file. The backend is stopped for the copy so the databases are consistent (SQLite backup API), then started again. The file holds the whole private data directory: research, datasets, the owner account, sessions and the backend's own secret keys.
- **Import…** asks for the export's passphrase and the file. Every file is checked (SHA-256 and size against the manifest) before anything is replaced; the data it replaces is moved aside to `files/thanos.before-import`, not deleted. A wrong passphrase, a damaged or truncated file, or a file that names a path outside the data directory is refused and nothing changes.
- **Provider keys are never exported.** They are sealed by this phone's Android Keystore and cannot leave it; enter them again after an import on a new phone.
- **Format** `thanos.phone-data.v1`: magic `THANOSX1`, key from scrypt (N=2^15, r=8, p=1, random salt), AES-256-GCM in 1 MiB chunks whose nonce binds the chunk's position and the last chunk, so reordered, dropped or appended chunks fail. Inside: a tar stream with `manifest.json` first. `backend/app/phone_data.py`.
- **Keep the passphrase.** It is not stored anywhere; without it the file cannot be opened.

## Build it yourself (where a computer exists)

```bash
ANDROID_NDK_HOME=$ANDROID_HOME/ndk/27.2.12479018 scripts/android/build_pydantic_core_wheel.sh android/build/android-wheels
cd android && gradle :app:assembleEmbeddedDebug -Pthanos.buildPython=$(which python3.13)
```

Needs Python 3.13, the NDK and Rust with the `aarch64-linux-android` target.

For an x86_64 emulator (Rust target `x86_64-linux-android`):

```bash
ANDROID_NDK_HOME=$ANDROID_HOME/ndk/27.2.12479018 scripts/android/build_pydantic_core_wheel.sh android/build/android-wheels x86_64
cd android && gradle :app:assembleEmbeddedDebug -Pthanos.buildPython=$(which python3.13) -Pthanos.abis=x86_64
```

## What has run on Android

On an x86_64 emulator, API 30, with software CPU emulation (CP-031):
- Chaquopy started Python 3.13 and the backend inside the app;
- uvicorn listened on 127.0.0.1:8765 and the worker started in direct mode;
- `/health` answered through `adb forward`;
- the setup screen showed **Backend: running**, refused mismatched passwords, and created the owner.

The signed release APK 0.28.0 on the same emulator, x86_64 build of the same code and key (CP-042):
- installed and started; the backend answered `/health` 11 min 39 s after launch (software emulation);
- the owner was created on the setup screen, and **sign-in in the app** worked ("emuowner (owner), no MFA");
- Quant Lab showed the research target picker against the phone's own backend, with the sources per target, and **Set target** through the pair and timeframe menus answered "Target USDJPY H1 set";
- the autonomous scan without a target was refused (`no_research_focus`);
- installing a rebuilt APK over it with the same key **kept the owner, the session and the targets**.

Not yet run on Android: data acquisition (the emulator here has no internet: the acquisition failed honestly, "3 consecutive chunk failures", nothing registered), an Infinity cycle, the Live screen, provider keys through the Keystore, and anything on a real phone.

## THANOS Command WP1–WP10 (CP-055, Master Plan v1)

- **Five-tab Command shell (PR #55 WP0, extended here):** Cmd, Data, Lab, Graph, Improve; start tab Cmd (route `home`). `CommandApi`/`CommandViewModels` call the real routes; the report screen renders server-computed charts and trades; Share PNG uses the non-exported FileProvider (`share_paths.xml`).
- **Settings and embedded panels:** provider keys, backend status and export/import stay in PR #55 `EmbeddedSettingsScreen` behind the Settings route; the Command home screen adds focus, counts and the one-tap focus run; models CTA and rate-limit retry reuse CP-038 components.
- **NOT RUN here:** no Android SDK/Gradle/JDK in the container, so the APK was not compiled and Android tests did not run. The assumed JSON shapes are listed in `KNOWN_ISSUES.md` under "Master Plan v1 (CP-055)".
