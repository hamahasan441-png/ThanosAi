# THANOS on the phone alone (Infinity M18)

The user has no server, no Windows computer and does not want Termux. They have an Android phone and provider API keys. M18 puts the whole backend inside the APK: the API, the workflow worker, the research engines and every store run in the app's own process.

## How it is built

| Part | Where | What it does |
| --- | --- | --- |
| In-process runtime | `backend/app/embedded.py` | Production settings rooted in the app's private directory. The API (uvicorn), the workflow worker and self-healing run as threads of one process. SQLite stores; no Redis (the worker reads the outbox table). |
| Bridge | `app.embedded.Bridge`, `android/embedded/src/main/python/thanos_phone.py` | `start`, `stop`, `status`, `has_owner` and `create_owner`. Plain arguments in, JSON text out, no exception crosses into Kotlin. |
| Python in the APK | `android/embedded` (Chaquopy 17.2, Python 3.13) | Packages `android/embedded/requirements.txt` and copies `backend/app`, `ai` and `research` at build time (tests and caches excluded). arm64-v8a only. |
| pydantic-core | `scripts/android/build_pydantic_core_wheel.sh` | Compiled from the PyPI source release with the NDK against Chaquopy's Python. Both downloads are pinned by SHA-256. Nothing built is committed. |
| Phone logic and setup screen | `android/feature/embedded` | `EmbeddedController` reports what Python said; `ProviderKeyVault` keeps keys sealed; `EmbeddedSetupScreen` shows the backend, the owner account and the keys. |
| Android pieces | `android/embedded` | `ChaquopyBridge`, `KeystoreSecretBox` (AES-256-GCM, key in the Android Keystore), `EmbeddedService` (foreground service while the backend runs). |
| App flavors | `android/app` | `remote` is the previous app, unchanged. `embedded` (`ai.thanos.app.phone`) talks to `http://127.0.0.1:8765/api/v1/` and opens on the setup screen. |

## What stays exactly as strict as on a server

- **Production settings.** `THANOS_APP_ENV=production`, enforced authentication and AES keys required. The same validator refuses live trading, and nothing on the phone can set it: the app passes provider keys only, from an allowlist (`PROVIDER_KEYS`), and any other name is refused.
- **Loopback still needs a session.** The API listens on `127.0.0.1` only (`EmbeddedServer` refuses any other host). Other apps on the same phone can reach loopback, so every route still needs a login, exactly as on a server.
- **Cleartext.** The `embedded` flavor allows cleartext to `127.0.0.1` only. Every other host is HTTPS with system trust anchors.
- **Owner.** Created once with `create_owner`, the same call and audit entry as `python -m app.security.cli bootstrap-owner`. It is refused once any user exists.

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
3. Open **THANOS**. Wait for **Backend: running**, create the owner, optionally add provider keys, then **Open THANOS** and sign in with the owner.

It is a debug-signed build. A release-signed APK needs a keystore that this repository must never contain; that stays with the owner.

## The signed release APK (M28)

From version 0.28.0 (versionCode 2) the app has a release build type, signed with the owner's key:

- **Where the key comes from.** Environment variables `THANOS_KEYSTORE_FILE`, `THANOS_KEYSTORE_PASSWORD`, `THANOS_KEY_ALIAS`, `THANOS_KEY_PASSWORD`, or an ignored `android/keystore.properties` (`storeFile`, `storePassword`, `keyAlias`, `keyPassword`). Neither is ever committed; `.gitignore` covers `*.jks`, `*.keystore` and `keystore.properties`. Without them the release APK is built **unsigned** and cannot be installed.
- **Build:** `gradle :app:assembleEmbeddedRelease -Pthanos.buildPython=$(which python3.13)`. R8 is off (no tested keep rules yet for Hilt, kotlinx.serialization and the Python bridge).
- **CI:** the job `android-release` runs only on a manual dispatch and needs the repository secrets `THANOS_KEYSTORE_BASE64`, `THANOS_KEYSTORE_PASSWORD`, `THANOS_KEY_ALIAS`, `THANOS_KEY_PASSWORD`; without them it fails and names the missing ones. The repository is public, so the job does **not** upload the APK: it verifies the signature and prints the certificate digest.
- **Keep the keystore.** Every later release must be signed with the same key, or Android refuses to install it over the old one. A lost key means uninstalling, which deletes the app's data.

### Moving from a debug install to the release APK

The debug APK and the release APK are signed with different keys, so Android will not update one with the other:

1. Note what you need again: the owner name and password, and any provider keys. The app keeps no copy outside its private storage (`allowBackup=false`), and there is no export to the phone's files yet, so **uninstalling deletes the owner, keys, datasets and research records**.
2. Uninstall the debug THANOS.
3. Install `thanos-0.28.0-phone-arm64-release.apk`.
4. Open THANOS, wait for **Backend: running**, create the owner again, add the provider keys, and set the research target.

Later release versions signed with the same key install over this one and keep the data.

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
