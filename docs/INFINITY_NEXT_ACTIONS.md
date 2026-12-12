# THANOS Infinity: next actions

In priority order. Repository-wide actions remain in `NEXT_ACTIONS.md`. M16 is done (CP-028); M1–M16 of the master plan are all done. M17, the live observatory, is done (CP-029). Nothing below has been started.

0. **Live provider tests (M12).** Set `THANOS_ANTHROPIC_API_KEY` and `THANOS_ANTHROPIC_MODELS` (and Gemini, or an OpenAI-compatible provider) on a backend, then run `POST /api/v1/ai/intelligence/probes` once per model. Record the outcome as live in the docs only after a real request succeeds. Then run the benchmark at least three times per model before reading any ranking.
0a. **Run the Idea Lab end to end on a device** against that backend: an idea, a council review with one real provider, an approved proposal and its cycle.
0b. **Make the untestable categories testable:** a `session` question kind and a `structural_break` question kind on `regimes.cusum_volatility`. `liquidity` needs order-book or spread data first.

1. **Get the rest of the original directive.** Its text ends inside section 12, after "LEVEL 2 — INITIAL EXPERIMENT". Evidence levels above 2 are still undefined.
2. **Run the Android command center on a device or emulator against a live backend**, and add instrumented tests. M11 ran only JVM and Robolectric tests.
2a. **Backend endpoints the Android app needs to draw more:**
    - timestamped regime states (for the regime timeline). **Done in M23 (CP-036):** `POST /intelligence/regimes/timeline`;
    - the anomalous bars per feature;
    - per-alignment overlap and missing-bar counts.
3. **A new holdout for a larger verification batch.** The BTC and ETH H1 holdouts registered in CP-021 have 3 configurations left each. Most M9 and M10 candidates are unverified; bars after 2024-12-31 are needed for a fresh holdout.
4. **Regime-conditional findings need more rows.** On BTC and ETH H1 the volatility clustering inside the high-volatility regime passed every M10 gate and the holdout, but failed sample adequacy (about 1,000 effective rows in the regime). Longer history or a finer timeframe would decide it.
5. **Separate bid-ask bounce from genuine reversal.** Needs quotes or mid prices, which no stored dataset has.
6. **Market-wide factors.** M10 cross-asset findings use one partner instrument. A factor built from several instruments, and conditioning directional findings on it and on the session, is the next alternative explanation to test.
7. **Structural-break questions.** **Done in M23 (CP-036):** the `structural_break` question kind asks `statistics.drift_regimes` (PELT on prewhitened standardised returns). Variance breaks are described by the timeline but are not a claim.
8. **Parallel verification.** Verification stages still run serially in one worker. M13 isolates and parallelises only discovery experiments; the next step is to run the verifier's stages through the same `ai/compute` pool.
8a. **Compute hardening (M13 follow-ups):**
    - run jobs under a separate user and a cgroup or container, so memory and CPU are measured by the kernel and the network is closed;
    - schedule jobs across workers by their free capacity;
    - refund a charge from the measured CPU of a job that finished;
    - add GPU detection and GPU jobs only when a GPU host exists.
8b. **Template follow-ups (M14):**
    - a template-specific verifier for `model_test` records (scaling, events, tails, levels, nested PI), with its own holdout stage;
    - run M9 on the real-data OU volatility and EURUSD P-feedback equations once a fresh holdout exists (the P-feedback result needs quotes to rule out bid-ask bounce);
    - acquire spread and signed-flow data, so Glosten–Milgrom and Kyle lambda can run on real bars;
    - get the text of directive section 9 and check the catalogue against it.
8c. **Strategy DNA follow-ups (M15):**
    - find a real `next_ret` finding that M9 judges `robust_under_stress` before inventing; none exists on the stored data;
    - acquire bars newer than the end of each dataset M9 read, so a survivor's Phase 13 package can be evaluated on an independent holdout;
    - measure costs (spread and slippage) per instrument instead of the 5 bp assumption. **Done for the spread in CP-037** (`cost_source: "measured"`, Dukascopy tick datasets only); slippage and commission are not in the stored data;
    - allow causal M10 features in a `finding` condition, with a truncation test;
    - get the text of directive section 10 and check M15 against it.
9. **Self-improvement follow-ups (M16):**
    - build `thanos-sandbox-research:0.16` on a host with Docker and run one real gate on a harmless proposal (a new `test_infinity_*` file), recording the outcome as it is;
    - a second person approves it, and a person applies the patch and runs the full suite;
    - agent-drafted proposals once a provider is configured, still through the same gate and approval;
    - get the text of directive section 6 and check M16 against it.
10. **Observatory follow-ups (M17):**
    - open the Live section on a device against a backend with a running worker, start a cycle and watch it move;
    - run several clients at once and check the stream limits;
    - consider PostgreSQL `LISTEN/NOTIFY` if polling becomes a cost.
11. **M18 follow-ups (THANOS on the phone alone, CP-030):**
    - install the `thanos-phone-debug-apk` artifact on the user's phone: start, create the owner, sign in, run one Infinity cycle and watch it in Live;
    - on an x86_64 emulator (CP-031) the backend started and the owner was created; repeat sign-in, a cycle and Live there or on the phone;
    - measure start time, memory and battery during a cycle on a real phone;
    - a release-signed APK, with the keystore kept by the owner and never in the repository;
    - numpy 2 and cryptography 43+ for Android, when Chaquopy publishes them or by building them like pydantic-core.
12. **M19 follow-ups (live market data, CP-032):**
    - follow one feed on the phone build for a day; record how Android treats the app's process in the background and what the feed did;
    - re-fetch `no_data` Dukascopy hours once they are published, instead of leaving them as gaps;
    - Binance `bookTicker` quotes, so crypto feeds carry a spread;
    - take a feed snapshot newer than every dataset M9 read and use it as the independent holdout for M9 and the Phase 13 ladder (see item 8c). **Done for M9 in CP-033** (BTC and ETH H1, 2025-01 to 2026-11); the Phase 13 ladder still has to use it;
    - make Dukascopy candles and MT5 exports followable, if a closed-bar boundary can be defined for them.
13. **M20 follow-ups (forward validation, CP-033):**
    - the Phase 13 ladder and M15 invention on the extended versions. The forward holdouts have 12 of 20 configurations left each; spend them only on pre-declared configurations;
    - the M14 P-feedback equation on the EURUSD extension. It is an equation record, so M9 verifies it, not the M22 template verifier; it waits for a EURUSD version without the weekend flat bars (item 14);
    - back-fill taker-buy volume for the 2023–2024 rows by re-fetching them, as a new version, not by editing the stored one;
    - M21–M26 as planned: market physics (done in CP-034), symbolic regression and law validation, liquidity and regimes, tick replay, the research programme, and the signed release APK.
14. **M21 follow-ups (market physics, CP-034):**
    - verify the physics `model_test` records (multifractality and nonlinear dependence on BTC and ETH H1) on the forward holdout with the M22 template verifier. **Done in CP-035:** all four `out_of_sample_supported`; each holdout has 10 of 20 configurations left;
    - drop or mark closed-session zero-volume bars in Dukascopy candle datasets (as a new version), then run the physics templates on EURUSD M1;
    - re-run the CP-026 EURUSD M1 template results on that cleaned version: they were computed with the weekend flat bars in the series;
    - a physics condition for M15 invention (M24), only for a template that passed verification;
    - the Physics screen on Android. **Done in M26 (CP-040):** the Quant Lab Physics section.
15. **M22 follow-ups (symbolic regression and law validation, CP-035):**
    - a stress suite and a cost model for template records, before any of them could be `robust_under_stress`. Until then the M15 gate stays closed to them, by design;
    - verify the other template families (scaling, events, tails, levels, spread) on real forward holdouts. Only the physics family has met real data in the verifier so far; the others are tested on synthetic series;
    - propose features from GP subtrees (discovery-engine item 16), and run GP-2 on EURUSD once the flat bars are handled;
    - GP is still bounded by wall-clock time, so its front can differ on the phone; record the generations reached in each result.
16. **M23 follow-ups (liquidity, order flow and regimes, CP-036):**
    - run Glosten–Milgrom on a real Dukascopy tick dataset with a forward holdout; the M23 tick acquisition was descriptive only;
    - a *lagged* flow question (does net taker buying in one bar say anything about the next?), which would be a forecast claim and needs the full M9 treatment;
    - re-express Kyle's λ per unit of quote volume, or per unit of contemporaneous volatility, and test whether its size, not only its sign, carries over (ETH's holdout R² fell from 0.31 to 0.07 with the 2024 scale);
    - regime-conditional findings from the timeline lanes (M10 conditions on PELT or BOCPD states), with the causal lanes only.
18. **M25 follow-ups (research programmes, CP-039):**
    - the Live price stream from feed snapshots, the regime band and physics gauges. **Done in M26 (CP-040)** for the newest snapshot, drawn when the feed is opened; not a continuous stream;
    - a second round on the real programme after a person retires its holdout, to see whether the range equation holds again on later bars;
    - a programme on a phone (the embedded backend has the workflow and the routes; NOT RUN on a device);
    - a per-programme choice of which candidates to pre-register (today the cycle's first *n* in its order);
    - an Android picker for the feed instead of a typed id.
20. **M27 follow-ups (research focus, Kraken and the cross-source check, CP-041):**
    - re-run the paced Dukascopy probe when it answers fully; then add NZDUSD, Dukascopy history for USDCHF, AUDUSD and USDCAD, and the six index CFDs with the measured `index_cfd` daily break, each only after its scale check;
    - acquire one week of US 500 to measure the session break;
    - set a target and run a cycle from the picker on a device;
    - M28 (CP-042) is done: the signed release APK; next, run it on the phone.
19. **M26 follow-ups (market views and navigation, CP-040):**
    - open the Physics section, the Live feed view and the home links on a device;
    - redraw the Live view when a feed records a new snapshot, instead of only when the feed is opened;
    - M27 (CP-041): the instrument universe, Kraken and ECB, a cross-source check and the research focus; then M28 (CP-042): the signed release APK.
17. **M24 follow-ups (tick replay, measured costs and strategy conditions, CP-037):**
    - run Strategy DNA with measured costs once a `next_ret` finding on a Dukascopy tick dataset reaches `robust_under_stress`: acquire a longer EURUSD tick history (weeks, not days), run cycles on its research rows, register a forward holdout and verify;
    - a context-filter invention on real data: it needs the seed finding and the `out_of_sample_supported` context record on the same dataset version and store;
    - replay a Phase 13 package (its rule and sizing) from the `/trading` registry, not only a Phase 08 rule;
    - bar replay for Binance with the M23 spread estimates is not built: those estimates are not spreads at H1 (QUANT_LAB §14), so it would replay an assumption;
    - frames over several days at once for the phone (today one page is at most 7 days and 2,000 frames).
