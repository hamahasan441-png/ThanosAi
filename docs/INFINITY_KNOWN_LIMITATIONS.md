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
11. **Cycles run serially in one worker call.** There is no parallel job universe with per-job CPU or RAM quotas (section 8). *(unfinished)*
12. **Contradiction lookup scans payload text.** It needs an indexed subject column, and so a migration, at large scale. *(scale limit)*
13. **The meta-experiment calibration suite is not served by the API.** Only the tests exercise it. (The M9 adversarial calibration battery is served: `POST /infinity/calibrations`.) *(unfinished)*
14. **The allocation recommendation is never applied automatically.** *(design: human decision)*
15. ~~No Android screen for Infinity.~~ Resolved in M11 (CP-023) and extended in M12 (CP-024); see the Android sections below.
16. **PostgreSQL.** Infinity adds no tables. Since M9 a test writes verification, stage, holdout and reproduction records to real PostgreSQL 16 (`test_verification_and_holdout_records_on_postgresql`). Discovery cycles themselves still ran on SQLite only. *(partly run)*
17. **Sections 6, 8, 9, 10 and 11 of the directive are not built as Infinity components.** These are controlled self-improvement, the compute universe, the cross-disciplinary adapter and strategy invention. The 22 agents (section 11) were built in M12. See `INFINITY_MASTER_PLAN.md`. *(unfinished)*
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
