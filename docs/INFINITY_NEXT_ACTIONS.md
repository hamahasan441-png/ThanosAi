# THANOS Infinity: next actions

In priority order. Repository-wide actions remain in `NEXT_ACTIONS.md`. M9 is done (CP-021); nothing below has been started.

1. **Get the rest of the original directive.** Its text ends inside section 12, after "LEVEL 2 — INITIAL EXPERIMENT". Evidence levels above 2 are still undefined.
2. **Separate bid-ask bounce from genuine reversal.** On BTC and ETH H1 the `logret` → `next_ret`/`next_up` direction is negative and survives every M9 stage, but its sign reversal sits in small moves, so M9 holds it at `supported_not_robust`. Distinguishing the two needs quotes (bid/ask) or mid prices, which no stored dataset has.
3. **Verify the rest of the CP-020 candidates.** 16 headline candidates were verified; about 90 more are stored. The holdouts registered in CP-021 have 4 configurations left each, so a new holdout (bars after 2024-12-31) is needed for a larger batch.
4. **M10: more question kinds.** Cross-asset predictors with time alignment checked, regime and structural-break engines, and a novelty-driven GP objective. Each new kind must pass through the M9 verifier.
5. **Alternative explanations beyond volatility.** Condition directional findings on session and on a market-wide factor.
6. **Parallel verification.** Stages run serially in one worker; a large batch needs several workers or the compute universe (M13).
7. **M11: an Android Infinity screen**, including verification reports, holdouts and contradictions.
8. **M12–M16** as in `INFINITY_MASTER_PLAN.md`, each inside the boundaries of `INFINITY_SECURITY_GOVERNANCE.md`.
