# Next level plan (after CP-043)

Written 2026-12-12 at the owner's request ("take the app to the next level, stronger and deeper"). It does not replace the release track in `docs/NEXT_ACTIONS.md`; it orders the work after it. Each pillar is done only when its check has run and is recorded in `CHECKPOINTS.md`. Nothing here lowers a validation threshold, a holdout budget or a risk limit, and live trading stays off.

## Pillar 1 — Make it real on the phone

The phone is the product. Long research must survive Android, and the owner's data must survive an uninstall.

| Item | State | Check |
| --- | --- | --- |
| Jobs survive Android killing the process: a new process hands the dead process's leased steps back to the engine at once (idempotent steps retry, the others wait for review) | Done (CP-044) | `backend/tests/test_pillar1_recovery.py`, including a real `SIGKILL` of a backend process mid-step |
| The foreground service is sticky: Android restarts it after a kill and it starts the backend itself; a Stop action on the notification | Done in code (CP-044) | Compiles (`:app:compileEmbeddedDebugKotlin`); no automated test of the service itself. **Not run on a real phone** |
| The setup screen says what was resumed and what waits for review | Done (CP-044) | `PhoneDataControllerTest` |
| Encrypted export and import of the whole data directory (scrypt + AES-256-GCM), with the replaced data kept, never deleted | Done (CP-044) | `backend/tests/test_pillar1_phone_data.py` (15 tests: damage, wrong passphrase, path traversal, symlinks, checksums), `DataPanelScreenTest` |
| Measured memory, CPU time, data size and free space on the setup screen | Done (CP-044) | backend and Android tests; numbers on a real phone NOT RUN |
| 24-hour run on the owner's phone with the screen off, then a forced stop mid-cycle | **Owner's job** | Write the result in `CHECKPOINTS.md` |

## Pillar 2 — Deeper data

More than one honest source per market, and the gaps said aloud.

- A second keyless crypto source with history (Bitstamp or Coinbase candles), compared with Binance only through a recorded USD/USDT normalisation.
- Dukascopy re-probe for NZDUSD, the crosses and the index CFDs; add a symbol only after a verified probe and scale check.
- A data-quality score per dataset (gaps, stale bars, cross-source disagreement) shown next to every result that uses it.

## Pillar 3 — Deeper research

- Risk stress: Monte Carlo of portfolio paths and fixed scenarios against the same immutable risk profile (reports only).
- Regime-aware validation: every candidate tested per regime, and a result that holds in one regime only is labelled so.
- More negative controls per cycle, and a record of how often each method produces a false positive on synthetic noise.

## Pillar 4 — Close the loop: research → paper → evidence

- Strategy version retirement as an append-only event with a reason.
- Automatic degradation flags when paper results drift from the research expectation.
- A per-strategy evidence page: research result, paper record, drift, open questions. Live execution stays off.

## Pillar 5 — Clear experience

- One home screen that says what THANOS is doing now, what finished, and what waits for the owner.
- Plain-language explanations on every result, with the numbers one tap away.
- Notifications only for things that need the owner (a review, a finished programme, a failure).

## Order

Pillar 1 first (it protects everything else), then 2 and 3 together, then 4, with 5 improved alongside each. Phase 15 still starts only on its own prompt.
