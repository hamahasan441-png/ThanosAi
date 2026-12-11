# THANOS Infinity M15: strategy invention with Strategy DNA

**Checkpoint:** CP-027.

**Definition.** `INFINITY_MASTER_PLAN.md` defines M15 in one line: "Strategy invention with Strategy DNA, routed through the Phase 11–13 ladders" (directive §10). The text of §10 was **not received**, so this milestone implements that one-line definition.

**When it was started.** M15 was started in the M14 session, at the user's explicit request ("M15"), after M14 merged (PR #38, `e563804`). `AGENTS.md` advises a new session for each phase, and the user was told this.

## Idea

A finding becomes candidate strategies only after M9 has judged it robust and directional. Every candidate then climbs ladders that already exist. M15 adds no backtester, validator, holdout, paper engine or trading path. It reuses:

- the Phase 08 strategy spec, backtester, adversarial suite, negative knowledge and `ResearchStore`;
- the Phase 13 package contract, with its eligibility and paper engine.

A Strategy DNA record (knowledge-store kind `strategy_dna`, no migration) holds:

- the finding and its M9 report;
- the frozen signal;
- every trial with its ladder result and reasons;
- the lineage;
- the outcome.

## The bridge: a `finding` condition (`research/discovery/strategy.py`, `research/infinity/signal.py`)

The Phase 08 spec gains one condition kind:

```json
{"finding": {"record": "...", "structure_spec": {...}, "window": 50, "center": 0.0001,
             "target": "next_ret", "version": "15.0"},
 "op": ">", "value": 0.0003}
```

**How the signal is computed.** The value at bar t is `x_t · c − center`, where:
- `x_t` is the stored structure (sparse terms, a GP tree or a linear M14 template) built from the Infinity causal state at the close of bar t;
- `c` are the stored coefficients, frozen (nothing is refitted);
- `center` is fixed at invention as the training-split median.

**What it leaves out.**
- The intercept of the original fit is not used. It is the mean drift, and a rule built on it would be buy-and-hold.
- Only the single-instrument state is supported. M10 derived features and cross-asset inputs need other datasets and are refused, so the signal depends only on the bars it is evaluated on. The original plan also proposed regime and anomaly features; they were not implemented, because they could not be shown causal with this design.

**Validation.** `check()` refuses:
- unknown keys;
- a target other than `next_ret`;
- a window outside 2–500;
- non-finite numbers;
- a template that M9 cannot verify;
- more than 12 terms.

A refusal becomes `StrategyError`, so the Phase 08 validator rejects the spec.

**Compatibility.** `strategy.py` imports the evaluator lazily, so Phase 08 has no import-time dependency on Infinity. Fingerprints and complexity of existing specs are unchanged: a regression test pins the Phase 13 test rule's fingerprint, which was computed on the code before M15. A `finding` condition adds its coefficient count to complexity.

## The gate (`strategy_dna.gate`): M9 is never bypassed

Invention needs two things:
- an `equation` record whose target is `next_ret`;
- an M9 report whose **latest** verdict is `robust_under_stress`.

Everything else is refused, the reason is stored, and the refusal itself is saved as a `strategy_dna` record graded `not_graded`:

| Finding | Reason given |
| --- | --- |
| magnitude target (`next_range`, `next_absret`, …) | "a magnitude or label without a direction; a direction strategy needs a next_ret equation" |
| information relation | "an information relation has no sign and no functional form" |
| `model_test` | "not verifiable by M9" |
| no report | "no M9 verification report: verify the finding first" |
| any verdict below `robust_under_stress` | "the latest M9 verdict is …; invention needs robust_under_stress" |

**Idempotency.** It is keyed on the finding, the M9 report id, eligibility, the reasons and the configuration. A refusal stored before verification does not block invention after M9 passes.

## Invention: a pre-declared, counted search (`strategy_dna.invent`)

1. **Research region.** Only bars before the dataset's registered Infinity holdout (`HoldoutRegistry.active_cut`) are read. They are split 60/20/20 with an embargo of 20 (`chrono_split`).
2. **Grid, fixed before any backtest.** It has at most 36 trials:
   - entry threshold at the 0.6, 0.7, 0.8 or 0.9 quantile of |signal| on the training split;
   - three exit menus (stop/target in ATR and maximum bars: 1/1/1, 1.5/2/3, 2/3/6);
   - three side modes (both, long only, short only), following the predicted sign.
3. **Each trial:**
   - it is skipped if Phase 08 negative knowledge already holds the rule for this market and data;
   - otherwise it is registered as a Phase 08 strategy version (parent: the base DNA), backtested on the training split (`backtested`), and counted in the Infinity trial ledger (family `infinity.strategy_dna`).
4. **Validation.** Validation and test splits go through the Phase 08 criteria: Sharpe > 0 on both, at least 20 out-of-sample trades, and mean R > 0, significant after BH over every trial. The result is `validated` or `rejected`, recorded as an experiment. A failure is mirrored into negative knowledge.
5. **Adversarial suite.** The best validated trials by training objective (two by default) get the Phase 08 adversarial suite with the effective trial count. The result is `adversarial_survived` or `adversarial_broken`.
6. **Stop.** Nothing is set above `adversarial_survived`. `paper_candidate` is a human decision (`ResearchStore.promote`), and that store refuses live.

**Outcomes:**

| Outcome | Grade | Meaning |
| --- | --- | --- |
| `survivor` | `experimental` | at least one trial survived the adversarial suite |
| `no_survivor` | `rejected` | no trial survived |
| `refused` | `not_graded` | the gate refused the finding |

**Independence (a stated limitation).** The Phase 08 splits lie inside the research region where the finding was discovered and verified. They measure whether the finding survives costs, exits and attacks. They are **not** new evidence that the finding is real.

**Costs.** Costs are an assumption: `cost_bps` per side, 5 by default, as a commission rate.

## Phase 13 routing (`strategy_dna.package`)

For a survivor whose Phase 08 status is `adversarial_survived` or `paper_candidate`, `GET /infinity/strategies/{dna_id}/package?version=` builds a Phase 13 strategy package and runs `validate_package` on it.

**The package:**
- the rule;
- fixed-fractional sizing of 0.5%;
- a spread of 2 × `cost_bps` of the research region's median close;
- risk limits and failure conditions;
- provenance: the finding, the report and the DNA record, the **full** dataset version with its hash, and `discovery_series`.

**Returned, not submitted.** Registering the package (`POST /api/v1/trading/strategies`), the eligibility evaluation (which reads the Phase 13 holdout once) and paper trading are separate human actions, with their existing controls.

**Consequences:**
- Because the provenance names the full dataset, the Phase 13 holdout must be newer than every bar M9 read. With the current real data that is impossible, so such a package would be `data_rejected`.
- A package built on synthetic data is `data_rejected` by Phase 13, which a test shows.

**Deviation from the plan.** The plan proposed a POST that registers the package. It was built read-only, because registration is a trading-control decision.

## API and workflow

| Route | Policy | Notes |
| --- | --- | --- |
| `POST /infinity/strategies` | `research:write`, compute, heavy, audited | 404 for an unknown finding. 400 `invention_refused` with the reasons and the stored refusal id. Otherwise 202 and workflow `infinity.strategy` (task `infinity.strategy.invent`, `research_compute`, 120 s), with idempotency per run and minute. |
| `GET /infinity/strategies` | `research:read` | Filters: `record_id`, `outcome`, `limit`. With `record_id`, it also returns the gate. Also returns the ladder, the required verdict, the "never" list and whether the research store is configured. |
| `GET /infinity/strategies/{dna_id}` | `research:read` | The record, the M9 verification and each survivor's live Phase 08 status. |
| `GET /infinity/strategies/{dna_id}/package` | `research:read` | The package, for a human to review. 404 for an unknown DNA, 409 for a non-survivor or changed data. |

- The workflow emits `infinity.strategy.finished` (`run_id`, `dna_id`, `outcome`).
- The route policy grows from 369 to 373 entries.
- Invention needs the Phase 08 research store, which is the discovery runtime's. Without it, the POST answers 400.

## Android

- **Finding page.** An equation's page has an "Invent strategies" panel (`start-invent`). It states the gate and that nothing is promoted, registered, evaluated or traded from there. The backend's refusal and its reasons are shown as returned.
- **Research → "Strategy DNA" tab.** One panel per record with:
  - the outcome and scope;
  - a synthetic-data warning;
  - DNA and finding ids, M9 verdict, dataset, trials, validated and survivor counts, assumed cost and grade;
  - each survivor's Phase 08 version and every reason;
  - "Open finding".
- **No promote, paper or live control exists.**

## Calibration (`research/infinity/controls.py`, `M15_SCENARIOS`)

Ten seeds each (`seed = 11 + 1000·s`), 8 000 synthetic bars per dataset, the holdout at 80%, and M9 with 49 permutations. Every number below was executed.

| Scenario | Required | Result |
| --- | --- | --- |
| `dna_planted_edge`: proportional feedback, edge larger than 5 bp | survivor | **10/10** survivor; M9 `robust_under_stress` 10/10 |
| `dna_costly_edge`: the same edge at 50 bp per side | no_survivor | **10/10** no_survivor; M9 robust 10/10, so the costs stop it |
| `dna_random_walk` | refused | **10/10** refused; M9 `rejected` 10/10 |
| `dna_magnitude`: an OU volatility law | refused | **10/10** refused for direction; M9 robust 8, `supported_not_robust` 2 |

**Causality.** A survivor's rule is accepted by the paper engine's prefix check (`trading.paper._not_causal`). This is a test, not a calibration scenario.

## Real data (CP-027)

**What was run.** Fresh M1/M14 cycles of the `equation` and `template` kinds, 20 candidates each, on three datasets:
- BTCUSDT H1 (`binance_btcusdt_h1@6c553938382664886415`);
- ETHUSDT H1 (`binance_ethusdt_h1@d7ed9c6d23c83405187d`);
- EURUSD M1 (`dukascopy_eurusd_m1@e2a59b6d24136254879b`).

Every `next_ret` equation was then given to M9, and every equation to the invention gate.

| Dataset | Equations | Magnitude target | `next_ret` | M9 on `next_ret` | Invented |
| --- | --- | --- | --- | --- | --- |
| BTCUSDT H1 | 8 | 5 | 3 | 3 `rejected` | 0 |
| ETHUSDT H1 | 8 | 5 | 3 | 3 `rejected` | 0 |
| EURUSD M1 | 8 | 5 | 3 | 2 `rejected`, 1 `supported_not_robust` (`control.p_feedback`) | 0 |

**All 24 were refused.**

- The 15 magnitude findings were refused for having no direction. They were not M9-verified in this run, and the refusal also says so.
- The 9 directional ones were refused for their M9 verdict.

**No strategy was invented from real data, and no package was built.** This is the result the plan expected: no directional finding on this data is robust under stress.

**How it ran.** Each dataset used a fresh, run-local SQLite store. Its holdout was registered first: before 1719792000 for BTC and ETH, and the last 20% for EURUSD, with a budget of 12. The cycle used `max_questions` 12 and seed 1.

**Holdout reads.** M9 used its defaults (99 permutations) and its holdout stage read the holdout once for each of the 9 `next_ret` findings, so there are 9 `holdout_access` records. These holdouts are **not untouched**: the BTC/ETH cut has been read since CP-021. A pass on them would not have been an independent confirmation. It did not matter here: the 8 `rejected` findings failed the base test on the research region, and the EURUSD one passed its holdout but failed reliability.

## M24: measured costs and context filters (version 15.1, CP-037)

Two options on `POST /infinity/strategies`. Both default to the M15 behaviour, so earlier requests and records are unchanged.

**`cost_source`** (`assumed` by default, or `measured`):
- `assumed` is M15: `cost_bps` per side as a commission rate, plus the dataset's spread column when it has one.
- `measured` charges each bar's observed spread (the Phase 08 backtester fills at the next open plus that bar's spread column) and **no commission**, because these data hold none. It needs a finite spread on at least 95% of the research rows. Only Dukascopy tick datasets carry one, so a Binance or Dukascopy-candle dataset is refused, and the refusal is stored. The record's `costs` field gives the source, the coverage and the median and 90th-percentile relative spread.
- A measured-cost package (`/package`) says `spread: "observed"`, requires the `OHLC` and `SPREAD` capabilities, and states "no commission in the data" in its limitations.

**`context`** (a knowledge record id, optional) adds one pre-declared per-bar condition to every trial: to `long_when` for longs and to `short_when` for shorts. The condition reads a causal market-state series (`research/discovery/series.py`, a new Phase 08 condition kind `{"series": name, "op": ">"|"<", "value": x}`; each value at bar *i* uses bars up to *i* only, which a truncation test checks):

| Context record (template) | Series | Long when | Short when |
| --- | --- | --- | --- |
| `game_theory.kyle_lambda` | `flow_imbalance`: `(2·buy − volume)/volume` from taker-buy volume | > 0 | < 0 |
| `physics.entropy_deficit` | `perm_entropy_240`: permutation entropy (order 3) of the last 240 log returns | < the training-split median | < the same median |
| `physics.anomalous_diffusion` | `dfa_alpha_512`: the DFA exponent of the last 512 log returns, recomputed every 24 bars | > 0.5 if the record's `H_train` > 0.5, otherwise < 0.5 | the same |

The context record must be a template `model_test` record about the same instrument and timeframe, and its **latest M22 template verdict must be `out_of_sample_supported`**. Anything else is refused with a reason, and the refusal is stored.

The Kyle finding is contemporaneous: flow explains the return of the same bar. Using the bar's flow as a filter for the *next* bar is a new hypothesis that the Phase 08 ladder tests. The finding did not show it.

The M9 gate is unchanged: the seed finding must still be `robust_under_stress`. A context record is a filter, not a seed, and it cannot open the gate.

**Real data: not run.** No record in the real M22 store passes the gate. The M9 robust findings exist only on the Binance BTC and ETH H1 datasets, which carry no spread column (so `measured` is refused), and the verified Kyle record is on another dataset version in another store. Tests cover both paths on synthetic data: a measured-cost invention that completes, the coverage refusal, and each context refusal.

## Not built

- §10 as written (not received).
- Derived and cross-asset features in a signal.
- Automatic Phase 13 registration or evaluation.
- Any promotion, paper or live action.
- Multi-instrument strategies.
- A cost model measured from data beyond the observed spread: commission, broker slippage and swap are not in the stored data (M24 measures the spread; see above).
