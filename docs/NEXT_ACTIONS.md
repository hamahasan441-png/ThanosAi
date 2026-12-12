# Next actions — release track (CP-043)

The authoritative, prioritised queue toward a verified release candidate. The root `NEXT_ACTIONS.md` keeps the full per-milestone history and follow-ups; this file is the short list. Machine-readable progress is in `docs/EXECUTION_JOURNAL.json`. Do not repeat a task the journal marks `done`.

## Owner actions (cannot be done by an agent)

1. **Run the signed APK on the real phone.** Uninstall the debug build, install `thanos-0.28.0-phone-arm64-release.apk`, create the owner, set one target, acquire it, run one cycle. Then force-stop the app during a cycle, reopen it, and note what resumed. This closes acceptance criteria 10 and 11 at the device level.
2. **Add the four signing secrets** (`THANOS_KEYSTORE_BASE64`, `THANOS_KEYSTORE_PASSWORD`, `THANOS_KEY_ALIAS`, `THANOS_KEY_PASSWORD`) and dispatch CI once, so `android-release` builds, signs and verifies in CI (criterion 14).
3. **Keep the keystore safe** off the phone. Losing it forces an uninstall on every later update.
4. **Choose a licence** before accepting outside contributions (KNOWN_ISSUES item 7).

## Agent actions, in priority order

1. **Phone data export and import** of the app's private data directory, so an update that needs an uninstall (key change or non-additive schema change) does not lose research. Required before any non-additive SQLite change (`ai/core/schema_upgrade.py` refuses those by design).
2. **A second keyless crypto source with history** (Bitstamp or Coinbase public candles), mapped as USD markets, compared with Binance USDT only through an explicit, recorded quote-currency normalisation; then the cross-source check for BTC and ETH. Add only after a verified probe from a real network.
3. **Long jobs on Android:** a foreground service (or WorkManager) for research cycles, with the job checkpoint written before the service yields; measure memory and CPU on the emulator and record them.
4. **Risk stress module:** Monte Carlo of portfolio paths and fixed scenarios read against the same immutable risk profile; reports only, never relaxes a limit.
5. **Strategy version retirement:** an append-only `retired` event with a reason, and automatic degradation flags on paper results.
6. **Android dependency audit** in CI (OWASP dependency-check or the GitHub dependency graph), recorded as a job, not a claim.
7. **One version source:** tie the backend `APP_VERSION` to the app version or document why they differ.
8. Remaining items from the root `NEXT_ACTIONS.md` (Dukascopy re-probe for NZDUSD, crosses and index CFDs; MT5 EA compile and a demo terminal; one live provider call; the M16 Docker gate).

## Rules that stay

Do not lower a validation threshold, a holdout budget or a risk limit to make anything pass. Do not mark a phone, MT5 or provider run as done without a recorded real run. Do not start Phase 15 without its prompt.
