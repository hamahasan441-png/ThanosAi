# THANOS Infinity: known limitations

Repository-wide issues are kept in `KNOWN_ISSUES.md`. This file lists only what applies to Infinity, and each item says whether it is a design limit or unfinished work.

## Statistics and science

1. **Dependence is not causation.** Transfer entropy is predictive dependence given one past value of the target. Records say "information about", never "causes". *(design)*
2. **Magnitude versus direction.** MI or TE with `next_ret` mostly detects volatility dependence. Since M9 a direction is claimed only by the sign stage (`sign.py`), which requires evidence beyond magnitude. *(design)*
3. **Volatility clustering is well known.** Relations between current and next-bar magnitude are expected. A cycle that confirms them is working as a positive control, not finding something new. Novelty is relative to this store only. *(design)*
4. **The resolution of p-values** depends on the number of null runs. The Gaussian-tail refinement assumes an approximately normal null near its upper tail. *(design; stated in method descriptions)*
5. **GP is bounded by wall-clock time.** Results can differ across machines. *(design)*
6. **Equations are in-sample for the choice of target and variables.** The test split is honest for the coefficients and structure, not for the question. *(design; stated as a failure condition)*
7. **The M9 verifier covers one candidate at a time.** In CP-021, 16 headline candidates were verified; the rest of the CP-020 candidates were not. *(unfinished)*
8. **Evidence levels above 2 are undefined**, because the directive was truncated. *(blocked on the user's text)*
9. **No economic relevance.** No transaction-cost model and no backtest of any Infinity relation. Nothing is tradable. *(unfinished; by policy any strategy work goes through Phases 11–13)*

19. **Bounce or reversal cannot be told apart from OHLC data.** A negative lag-1 direction with significant sign reversal of price changes is flagged and held at `supported_not_robust`. Quotes would be needed to decide. *(data limit)*
20. **Calibration power depends on sample size.** With the planted effect sizes, AR(1) ±0.15 direction reached power 0.7 at 3,000 rows (below the 0.8 floor) and 1.0 at 6,000 and 10,000. Small datasets therefore get `inconclusive` more often, as intended. *(design)*
21. **Candidate controls can fire by chance.** Each of the three adversarial controls is tested at α/3; a control fired on a true planted finding in 1 of 20 seeds. That makes a true finding `rejected` now and then, never the reverse. *(design)*
22. **Sensitivity at one α.** Variants are BH-adjusted within the grid, and the grid is fixed; it does not explore every combination of dimensions. *(design)*

23. **Cross-asset alignment is by shared open time only.** B is used on the bars both instruments have; nothing is filled forward; a coarser partner is refused. Instruments that close at different wall-clock times (an exchange session versus 24/7 crypto) are not adjusted for. The clock check catches a one- or two-bar offset, not a sub-bar one. *(design)*
24. **Model-based features need long series.** The HMM state and the isolation-forest score start at bar 1,000 and purge their whole fit window (≈ 2,500 rows) in purged CV, so on series under about 10,000 rows they rarely pass purged CV. *(design)*
25. **The `regime_planted` calibration sits at the power floor** (8 of 10 seeds at 6,000 rows during development). Regime-conditional findings are harder to confirm than unconditional ones. *(design)*
26. **One partner per cross-asset finding.** A finding uses one other instrument; market-wide factors from several instruments are not built. *(unfinished)*

## Engineering

10. **Questions come from templates.** There is no open grammar of research designs. Since M12 a human idea can become a question through the Idea Lab, and four council roles may consult a model, but no model proposes cycle questions on its own. *(unfinished)*
11. ~~Cycles run serially in one worker call.~~ Since M13 (CP-025) a cycle can run its experiments as isolated parallel jobs under per-job limits and per-principal quotas; see the compute section below.
12. **Contradiction lookup scans payload text.** It needs an indexed subject column, and so a migration, at large scale. *(scale limit)*
13. **The meta-experiment calibration suite is not served by the API.** Only the tests exercise it. (The M9 adversarial calibration battery is served: `POST /infinity/calibrations`.) *(unfinished)*
14. **The allocation recommendation is never applied automatically.** *(design: human decision)*
15. ~~No Android screen for Infinity.~~ Resolved in M11 (CP-023) and extended in M12 (CP-024); see the Android sections below.
16. **PostgreSQL.** Infinity adds no tables. Since M9 a test writes verification, stage, holdout and reproduction records to real PostgreSQL 16 (`test_verification_and_holdout_records_on_postgresql`). Discovery cycles themselves still ran on SQLite only. *(partly run)*
17. ~~Section 6 of the directive is not built.~~ M16 (CP-028) built controlled self-improvement as proposals only, from the one-line definition (the section text was not received); see the M16 section below. The 22 agents (section 11) were built in M12, the compute universe (section 8) in M13, the cross-disciplinary adapter (section 9) in M14 and strategy invention (section 10) in M15.
18. **The directive itself is incomplete.** Its text ends inside section 12. *(blocked on the user's text)*

## Android (M11)

- **Not run on a device or emulator.** Only JVM unit tests and Compose UI tests under Robolectric were executed.
- **No regime timeline, anomaly event list or aligned price chart.** The backend exposes none of them, so the screens say so rather than drawing.
- **State is not persisted across process death;** the app reloads from the backend.
- **Not exposed on Android:** holdout registration, calibration start and meta-research allocation.
- **Stale hypothesis links.** Hypothesis records written before CP-023 can link a regime-conditional finding to the hypothesis of the other level. The finding page warns, but the stored records are not rewritten.


## Idea Lab and providers (M12)

- **No provider was live-tested.** No credential exists in the build environment, so every provider is `not_configured` there and every provider test uses a mocked transport. *(blocked on credentials)*
- **The interpreter is deterministic and English-only.** It recognises a fixed vocabulary of state variables, directions and vague terms. Anything else becomes a clarification question, so unusual wording produces more questions, not wrong guesses. *(design)*
- **Three candidate categories cannot be tested yet.** `liquidity` (no order-book data), `session` (no session question kind) and `structural_break` (CUSUM exists but is not a question kind) are stored with the reason. *(unfinished)*
- **One idea → one cycle.** An approved proposal starts one `infinity.cycle` on the proposal's datasets. It does not restrict the cycle to the hypothesis's single relation; the cycle asks its own questions of the chosen kinds, and the proposal links to its report. *(design limit of reusing the cycle unchanged)*
- **Council roles are mostly rule-based.** 18 of 22 roles are deterministic checks; only four may consult a model, within a call and cost budget. Their positions are heuristics, not verification. *(design)*
- **Health and latency are per process.** Telemetry and the circuit state live in the API process and reset on restart. Several API replicas do not share them. *(design; no new store)*
- **The benchmark is small.** It has 17 items with deterministic scorers, and no ranking under three runs per model. No run against a real model exists. *(unfinished)*
- **AI suggestions come from the graph only.** They draw on open questions and contradictions in the knowledge graph. With an empty graph there is nothing to suggest, and the API says so. *(design)*

## Android (M12)

- **Not run on a device, against a live backend, or with a real provider.** Only JVM and Robolectric tests were executed.
- **No benchmark or compare screen.** Those routes exist but have no Android view yet. The app shows no score.
- **Probe and discovery buttons** appear for any signed-in user. The backend enforces `ai:invoke` and returns 403 to observers; the button is not hidden by role.

## Compute (M13)

- **Containment, not a sandbox.** A job runs THANOS's own registered research code in a child process with rlimits and a stripped environment. There is no network namespace, cgroup, seccomp filter or separate user. The socket block only covers Python's `socket` module, and a child can read files the worker's user can read. *(design; kernel isolation not built)*
- **No GPU.** A request for a GPU is refused with `gpu_unavailable`. GPU detection is not attempted and is reported as unknown. *(unfinished)*
- **CPU and memory are reported by the child.** A child killed by a limit or a timeout reports nothing; the cycle counts such jobs as `cpu_s_unreported_jobs`. *(design)*
- **Charges are upper bounds and never refunded.** A cycle that finishes early still uses its whole charge for 24 hours. *(design: a killed child cannot report what it used)*
- **The ledger is the last 500 cycle executions.** Older executions are not counted toward the 24-hour window, so more than 500 cycles a day would under-count. *(scale limit; no table added)*
- **One pool per worker process.** Several worker processes each enforce their own limits; nothing schedules jobs across them by free memory or CPU. *(unfinished)*
- **Host capacity is measured by the API process.** The worker that runs a job may be on another host; the response says so. *(design)*
- **Only discovery experiments are isolated.** Selection, the multiple-testing family, replication, verification and calibration still run in the worker process. *(unfinished)*
- **Address-space limits are coarse.** `RLIMIT_AS` counts virtual memory, so libraries that reserve large address ranges can fail below the configured megabytes; the default 1,024 MB was enough for every real-data job (peak RSS 90.6 MB). *(design)*
- **Parallel equals serial only for seeded methods within their time budgets.** GP is bounded by wall-clock time and may differ under load. *(design)*

## Model templates (M14)

- **A template is an analogy.** Mapping a market variable onto a physical or game-theoretic quantity says nothing about the market's mechanism. A pass means the data behave as the model predicts on that test, nothing more. *(design)*
- **Known stylised facts pass.** Volatility persistence, clustering of large moves and heavy tails passed on BTC, ETH and EURUSD. They act as positive controls, not discoveries. *(design)*
- **Only two templates reach M9.** OU volatility and P feedback are single linear equations that M9 rebuilds. PI feedback (a nested claim) and the non-linear templates are `model_test` records, which M9 refuses; their evidence stops at the cycle's test, placebo and replication. *(unfinished)*
- **Two templates cannot run on stored data.** Kyle lambda needs signed order flow; Glosten–Milgrom needs quoted spreads (it is calibrated on synthetic spreads only). *(data limit)*
- **Short-horizon feedback can be microstructure.** A negative P-feedback coefficient on one-minute bars is what bid-ask bounce produces; it passed on EURUSD M1 and is not a tradable effect. *(data limit; quotes needed)*
- **Calibration is 10 seeds per scenario.** Power was 8 of 10 (Omori on Hawkes) and 9 of 10 (OU) at 6,000 rows; shorter series detect less. *(design)*
- **Focal points depend on one step size.** The round-level step is set from the median price (10^(floor(log10 median) − 2)); other scales of roundness are not tested. *(design)*
- **The templates are the nine in `templates.py`.** Directive section 9 was not received, so any further models it may name are not built. *(blocked on the user's text)*

## Strategy DNA (M15)

- **No strategy has been invented from real data.** Every real `next_ret` equation was `rejected` or `supported_not_robust` by M9, so the gate refused all of them (CP-027). The machinery is verified only on synthetic controls. *(data limit)*
- **The Phase 08 splits are not independent evidence.** They lie inside the research region where the finding was discovered and verified; they show whether the finding survives costs, exits and attacks, not that it is real. Only a Phase 13 holdout newer than every bar M9 read is independent, and the current real data has none. *(design)*
- **Costs are an assumption by default.** The default is 5 bp per side as a commission rate; the Phase 13 package turns it into a fixed spread at the research region's median close. Since M24, `cost_source: "measured"` charges each bar's observed spread instead, but only Dukascopy tick datasets carry one, and commission, broker slippage and swap are still not measured. *(data limit)*
- **Signals use the single-instrument state only.** M10 derived features (regime, anomaly) and cross-asset inputs are refused in a `finding` condition. *(unfinished)*
- **The grid is fixed.** Four entry quantiles, three exit menus and three side modes; other rule shapes (sizing by signal, time filters, multi-finding rules) are not searched. *(design)*
- **The package is not registered.** Registering it, the Phase 13 evaluation and paper trading are human actions on the `/trading` routes; promotion is a human action on `/discovery`. Live trading is disabled. *(design: human decision)*
- **Directive section 10 was not received.** M15 implements the one-line definition only. *(blocked on the user's text)*

## Self-improvement (M16)

- **The real sandbox gate has never run.** The Docker daemon is unreachable in the build environment, so every gate here ended `blocked` (`docker_daemon_unreachable`). The comparison logic is verified with a scripted runner that reads the workspace and executes nothing. No proposal has passed a real gate, and none has been approved or applied. *(NOT RUN)*
- **The research sandbox image is not built.** `infrastructure/docker/sandbox-research.Dockerfile` installs the backend dependencies plus pytest, ruff and hypothesis. It was written, not built or scanned. *(NOT RUN)*
- **A passed gate is evidence, not proof.** It runs the existing Infinity tests and a fixed-seed calibration benchmark (five scenarios, five seeds). A change can pass them and still be wrong somewhere they do not look; the human reviewer reads the diff. *(design)*
- **No agent proposes.** Proposals come from a person or a service token; agent principals are refused, and no model drafts a change. *(unfinished; needs a configured provider)*
- **The allowlist is narrow on purpose.** Only `research/infinity/*.py` modules outside the protected list, and new `test_infinity_*` files. Whole-file `create` and `replace` only; no delete, rename or partial hunk. *(design)*
- **The static ban is syntactic.** It finds forbidden imports and calls in the `ast`. Code that reaches the same effect indirectly would be caught only by the sandbox (no network, read-only root) and by the reviewer. *(design)*
- **Nothing is applied by the system.** A person applies the approved patch with `git apply` and reverts with the reverse patch. If the base commit moved, the patch may no longer apply (`applies_to_head: false`). *(design: human decision)*
- **Directive section 6 was not received.** M16 implements the one-line definition only. *(blocked on the user's text)*

## Live observatory (M17)

- **Not run on a device.** The Live section ran on the JVM and Robolectric only. *(NOT RUN)*
- **Not run under load.** The stream was tested with one client at a time, against a test worker and a demo workflow. It has not run against a real worker, with many clients or with several API replicas. *(NOT RUN)*
- **Polling, not notifications.** Each stream polls the database once a second. *(design; `LISTEN/NOTIFY` would need every writer to change)*
- **Two seconds late on purpose.** Rows newer than the settle window are held back so that none is skipped. *(design)*
- **Per-process limits.** The stream limits are kept in memory, so each API replica has its own. *(design)*
- **Only what is recorded.** Record payloads, token streams of model calls, market data and orders are not in the feed. Live market data (M19) is recorded by the quant feeds, and only their workflow runs appear here. *(design)*

## M18: THANOS on the phone alone

- **Not run on a phone.** No phone or KVM here. On an x86_64 emulator with software CPU emulation the backend started inside the app and the owner was created (CP-031); sign-in, a cycle and the Live screen have not run on Android. *(environment)*
- **Older numeric packages.** numpy 1.26.2 and cryptography 42.0.8 on the phone, numpy 2 and cryptography 43+ on a server. Results that depend on numpy's version could differ in the last digits; the backend suite passed with both. *(dependency)*
- **No isolation, no Docker.** Cycles run in-process; `isolation=process`, the engineering sandbox and the M16 gate report themselves unavailable. *(platform)*
- **One process.** Android may stop the app under memory pressure despite the foreground notification; work in progress resumes as the workflow engine allows after the next start. *(platform)*

## M19: live market data

- **Closed bars only.** A feed records a range only after its provider's settle time (60 s for Binance klines, one hour for Dukascopy tick files). Nothing faster is offered, and there is no streaming connection. *(design)*
- **Late hours stay gaps.** A Dukascopy hour not yet published when it is read is recorded as `no_data` and not fetched again. *(design; a re-fetch is next action 12)*
- **Spread only from ticks.** Binance feeds have no spread; only `dukascopy_ticks` datasets are spread-eligible. No dataset is eligible for tick execution research. *(data)*
- **Not run on a phone.** The real-data run used a cloud container. On the phone the feeds poll only while the app's process lives. *(NOT RUN)*
- **Two polls.** The real-data run followed each feed for two polls, not for days. *(NOT RUN)*

## M21: market physics

- **Positive controls only.** On real BTC and ETH H1 the physics templates found what the literature already reports: multifractality and nonlinear dependence (volatility clustering). They have not found a new law. Low-dimensional chaos and an ordinal entropy deficit were rejected. *(data)*
- **Verified on the forward holdout in M22.** The four statistically interesting physics records are `out_of_sample_supported` (CP-035). The M9 verifier cannot replay them; the template verifier does. *(resolved in M22)*
- **Multifractality needs long series.** The template refuses fewer than 10,000 bars. Its calibrated power is 0.8 at 20,000 bars: a real multifractal cascade is missed about one time in five. *(design)*
- **Lyapunov exponents do not separate chaos from noise.** Rosenstein's λ₁ is positive on white noise, so it is a necessary condition only. The chaos test rests on D2 saturation and the IAAFT null. Embedding dimensions stop at 6, the Eckmann–Ruelle limit for 1,000 points. *(method)*
- **Flat bars are refused, not repaired.** A series with more than 1% exactly-zero returns is refused by every physics template. Dukascopy EURUSD M1 candles fail this because of their weekend filler bars, so no physics result exists for EURUSD M1 until the data engine drops or marks closed-session bars. *(data)*
- **The profile is descriptive.** Its 19 default surrogates give p no smaller than 0.05, and its readings are not tested claims: nothing is recorded and no correction for multiple measurements is applied. *(design)*
- **Not run on a phone.** Timings come from a desktop container (about 1.5 s per profile; a few seconds per template). *(NOT RUN)*

## M20: extension feeds and forward validation

- **Old rows carry no flow.** Taker-buy volume is kept from M20 on. The 2023–2024 rows of the extended BTC and ETH versions are NaN in that column, and `order_flow_research` eligibility is computed on the whole version. *(data)*
- **One forward window.** The forward holdouts cover 2025-01-01 to 2026-11-30 on two instruments, at H1. A finding that held there has held on one more period, not on every market. *(design)*
- **The resolver orders sources by a documented rule** (live-tested, followable, then the registry order). It does not measure data quality between providers. *(design)*
- **Retirement keeps history.** A retired holdout's earlier accesses stay in the record. Its rows become research rows for every later run, and the report says so through the record. *(design)*

## M22: symbolic regression and law validation

- **No stress suite for template records.** The template verifier's best verdict is `out_of_sample_supported`. Without a stress suite and a cost model, no template record can be `robust_under_stress`, so none can feed M15 strategy invention. *(design)*
- **One holdout test per family.** Each family's holdout test is fixed in code. Only the physics family has been run on real holdout data; scaling, events, tails, levels and spread are tested on synthetic series. *(data)*
- **GP depends on time.** The front, and the selected equation, depend on how many generations fit in `gp_seconds`; a phone reaches fewer. *(design)*
- **Refinement is local.** Levenberg–Marquardt starts from the GP constants and finds a nearby optimum only. A constant the intercept absorbs is left as it was (the 1e-6 minimum gain), not removed from the tree. *(method)*
- **Not run on a phone.** *(NOT RUN)*

## M23: liquidity, order flow and regimes

- **Kyle's λ is contemporaneous.** Taker flow and the return are measured over the same bar, so the template confirms price impact, not a forecast. It cannot be used to trade. *(design)*
- **Flow exists only where the exchange publishes it.** Taker-buy volume is Binance's own aggressor classification. Dukascopy volume counts quotes, so Amihud and VPIN are refused there. Bulk volume classification is an estimate and is labelled so. *(data)*
- **Roll and Corwin–Schultz are daily-bar estimators.** On hourly or minute bars they measure noise as well as the spread. They are checked against the measured spread only where one exists (Dukascopy ticks). *(method)*
- **BOCPD's false-alarm rate is not zero.** On iid N(0,1) values raw BOCPD gives about one change per 3,000 values; the timeline runs it on 20-bar block means with hazard 1/50, where the tests saw 1 false change in 90,000 bars over ten seeds. Changes are known only after a delay (median 99–199 bars on the real H1 runs). *(method)*
- **PELT lanes are retrospective.** They read the whole window and are labelled so; they must not be read as what was known at the time. *(design)*
- **One window per request.** The timeline reads at most 20,000 bars and microstructure at most 200,000; longer histories need several windows. *(design)*
- **Not run on a phone.** *(NOT RUN)*

## M24: tick replay, measured costs and strategy conditions

- **The replay has no order book.** Fills are at the quoted bid or ask after a latency; there is no queue position, partial fill, market impact or broker rejection. A target fills at its price whenever a quote crosses it. *(data: Dukascopy publishes top-of-book quotes only)*
- **Dukascopy's spread is one venue's spread.** Another broker's spread, commission and swap differ. The measured costs say so. *(data)*
- **Latency drift is not slippage.** It is how far the mid moved while an order travelled; broker slippage cannot be seen in these data. *(data)*
- **Replays are descriptions.** A replay of a few days computes no statistic and is not evidence that a rule works. The real-data run used an illustrative rule that was not pre-declared. *(design)*
- **Tick datasets only.** Replay needs the raw tick files of a `dukascopy_ticks` dataset; Binance and Dukascopy candles are refused. A window with a missing hour is refused rather than filled. *(design)*
- **Context filters are new hypotheses.** The Kyle finding is contemporaneous, so filtering the next bar by this bar's flow is not something the finding showed; the Phase 08 ladder has to test it. *(design)*
- **Strategy DNA with measured costs has not run on real data.** No real record passes the M15 gate. *(data limit)*
- **Not run on a phone.** *(NOT RUN)*

## M25: autonomous research programmes

- **A verdict is about these candidates on this feed.** A programme verifies only what its own cycles found, on one instrument and timeframe; it is not a law and not a trading signal. *(design)*
- **The real run's later bars were historical.** The feed's clock started in September 2026, so the later bars already existed on Binance; they were fetched only after the pre-registration record was written. A programme left running on a live feed would wait for bars that do not exist yet. *(evidence)*
- **The first robust result is volatility mean reversion.** The bar range shrinks after a range that is large relative to ATR. It is a magnitude property and says nothing about price direction. *(evidence)*
- **One round per retired holdout.** A programme stops at `awaiting_retirement` until a person retires the round's holdout, so it does not run unattended for many rounds. *(design)*
- **Candidates are the cycle's first results.** There is no ranking beyond the cycle's own order. *(design)*
- **Live charts are not built.** The Live screen shows the Data and Programmes lanes but no price, regime or physics chart yet. *(NOT BUILT)*
- **Not run on a phone.** *(NOT RUN)*
