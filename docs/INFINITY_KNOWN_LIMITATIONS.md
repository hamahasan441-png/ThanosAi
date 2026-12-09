# THANOS Infinity: known limitations

Repository-wide issues are kept in `KNOWN_ISSUES.md`. This file lists only what applies to Infinity, and each item says whether it is a design limit or unfinished work.

## Statistics and science

1. **Dependence is not causation.** Transfer entropy is predictive dependence given one past value of the target. Records say "information about", never "causes". *(design)*
2. **Magnitude versus direction.** MI or TE with `next_ret` mostly detects volatility dependence. Direction is tested only through `next_up`. *(design; noted in each record)*
3. **Volatility clustering is well known.** Relations between current and next-bar magnitude are expected. A cycle that confirms them is working as a positive control, not finding something new. Novelty is relative to this store only. *(design)*
4. **The resolution of p-values** depends on the number of null runs. The Gaussian-tail refinement assumes an approximately normal null near its upper tail. *(design; stated in method descriptions)*
5. **GP is bounded by wall-clock time.** Results can differ across machines. *(design)*
6. **Equations are in-sample for the choice of target and variables.** The test split is honest for the coefficients and structure, not for the question. *(design; stated as a failure condition)*
7. **No section-12 suite on Infinity candidates.** Adversarial review, sensitivity, leakage audit beyond causal construction, purged CV and an untouched holdout are missing. *(unfinished)*
8. **Evidence levels above 2 are undefined**, because the directive was truncated. *(blocked on the user's text)*
9. **No economic relevance.** No transaction-cost model and no backtest of any Infinity relation. Nothing is tradable. *(unfinished; by policy any strategy work goes through Phases 11–13)*

## Engineering

10. **Questions come from templates.** There is no open grammar of research designs and no LLM proposer. *(unfinished)*
11. **Cycles run serially in one worker call.** There is no parallel job universe with per-job CPU or RAM quotas (section 8). *(unfinished)*
12. **Contradiction lookup scans payload text.** It needs an indexed subject column, and so a migration, at large scale. *(scale limit)*
13. **The meta-experiment calibration suite is not served by the API.** Only the tests exercise it. *(unfinished)*
14. **The allocation recommendation is never applied automatically.** *(design: human decision)*
15. **No Android screen for Infinity.** The API exists; the client does not. *(unfinished)*
16. **PostgreSQL.** Infinity adds no tables. It was exercised on SQLite in tests and in the real-data run. The AMQI X tables on PostgreSQL come from migration `0007_amqi`, which earlier phases tested. Infinity records were not written to PostgreSQL in this session. *(not run)*
17. **Sections 6, 8, 9, 10 and 11 of the directive are not built as Infinity components.** These are controlled self-improvement, the compute universe, the cross-disciplinary adapter, strategy invention and the 22 agents. See `INFINITY_MASTER_PLAN.md`. *(unfinished)*
18. **The directive itself is incomplete.** Its text ends inside section 12. *(blocked on the user's text)*
