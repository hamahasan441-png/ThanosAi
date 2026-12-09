# Trading, MT5 bridge and paper trading (Phase 13, Module 12)

Status: IMPLEMENTED, not VERIFIED. **Live trading is hard-disabled**: the settings validator refuses `THANOS_LIVE_TRADING_ENABLED=true`, and there is no code path that sends an order to a broker. "Paper" here means simulated fills on stored historical bars or on closed MT5 bars received over the read-only bridge.

The Phase 13 prompt arrived truncated in §13, at "Keep external network access disabled unless a future se". Anything after that point was not built (`KNOWN_ISSUES.md`).

## 1. Layout

| Part | Where |
| --- | --- |
| Core (no FastAPI, no vendor SDK, no LLM) | `research/trading/` |
| Read-only MQL5 EA | `research/trading/mql5/ThanosBridge.mq5`; the protocol is in `docs/MT5_BRIDGE_PROTOCOL.md` |
| Runtimes | `backend/app/services/trading_runtime.py`, `mt5_runtime.py`, `risk_runtime.py` |
| HTTP API | `backend/app/api/v1/trading.py` (46 routes under `/api/v1/trading`) |
| Workflow task | `trading.paper.run` / workflow `trading.paper` / event `trading.paper.finished` (`ai/workflows/adapters.py`) |
| Tables | Alembic `0008_trading`: 12 `trading_*` tables in the same database |
| Android | Quant Lab → "Trading Center (paper only)", route `trading`, sections A–S |
| Tests | `backend/tests/test_phase13.py` (27), `android/core/network/.../TradingApiTest.kt` (11) |

Reuse, not duplication. Bars and datasets are the Phase 08 `DatasetStore`. Backtests and features are `research/discovery`, the adversarial battery is Phase 09, and the multiple-testing helpers are AMQI X `rigor`. Paper accounts advance as Phase 10 workflows. Experiments go to the Phase 08 `research_experiments` ledger. The phase adds no second database, queue, scheduler, backtester, model gateway or ledger.

The trading core imports no model provider. MT5 telemetry, risk and paper execution never call an LLM.

## 2. Strategy packages and the eligibility ladder

A strategy package is typed data (`thanos.strategy_package/1`), never code. It holds:

- a discovery rule;
- instruments and timeframes;
- sizing, costs, risk limits and failure conditions;
- required data capabilities;
- provenance: source records, discovery datasets with hashes, code and algorithm versions, seed and series;
- limitations.

The package version is the SHA-256 of its canonical body, so a changed body is a new version. `new_version` refuses a body with no material change. A version is graded once.

Ladder: `research_candidate → reproduced → purged_cv_validated → embargoed_walk_forward_validated → untouched_holdout_validated → adversarial_validated → cost_robust_validated → paper_eligible → paper_testing → paper_validated → human_review_required`. A failure at any gate gives `rejected`. **No state grants live trading.** `human_review_required` is the top state.

`POST /strategies/{version}/evaluate` checks the following, in order:

1. **Provenance.**
   - The discovery datasets must resolve and their hashes must match.
   - Synthetic discovery data is rejected.
   - A dataset with no symbol specification is `data_rejected`.
2. **Reproduced.** Two runs give the same result hash, with at least 30 research trades.
3. **Purged CV.**
   - 5 contiguous folds; trades whose information interval `[signal, exit]` touches a test fold are purged from training.
   - The embargo is max(20, max_bars + entry delay).
   - The test is one-sided at α = 0.05, Holm-corrected, with at least 60 % positive folds.
4. **Embargoed walk-forward.**
   - 6 segments, expanding and rolling.
   - The rule is frozen per window.
   - At most 50 % of the profit may come from one window.
5. **Untouched holdout.**
   - A tail reservation per dataset of at least max(300 bars, 15 %), starting after the package's discovery end.
   - The budget is 5 reads.
   - Every access is logged with its outcome. A structure that failed a holdout cannot be retried on it ("retuned"), and a reservation can be marked compromised.
   - When the research gates fail, the holdout is not read.
6. **Adversarial.** The Phase 09 attack battery on the research region (500 Monte Carlo runs) must return `survived`.
7. **Cost robust.** Expectancy and return must stay positive at 2× the declared costs; 1.5× and 3× are reported.
8. **Statistics.** A deflated Sharpe probability over every version of the strategy (trial count = versions × tuning combinations) is reported.

Every evaluation, passed or rejected, is an experiment row. It records the dataset hashes, split, costs, fold method, holdout access log, code and algorithm versions, and a result hash. `POST /experiments/{id}/replay` re-runs the evaluation and reports `reproduced`, `data_changed` or a different hash.

## 3. Paper trading (`research/trading/paper.py`)

- Accounts can be created only for `paper_eligible` or `paper_testing` packages, on a pinned risk profile version, with a non-synthetic feed whose capabilities cover the package. A symbol spec must exist, and there are at most `THANOS_TRADING_MAX_PAPER_ACCOUNTS` (4).
- **Feeds:**
  - `dataset` is a historical replay, labelled as such.
  - `mt5` is closed bars appended to `mt5.<terminal>.<symbol>.<tf>`.
  - The feed label, hash and series are stored on the account.
- **Determinism and causality:**
  - Signals at bar *i* are computed on `bars[0:i+1]` only.
  - A guard recomputes signals on prefixes and halts the account if they differ (look-ahead).
  - Rejections use `default_rng([seed, bar])`.
  - The same account gives the same trades hash for any batch size.
- **Recovery.** State is saved per batch. After a crash the engine replays from the last saved state, and trade events are idempotent. There is no "reconcile" that could invent positions.
- **Lifecycle per trade:** created → risk_check → risk_approved | risk_rejected → submitted_to_simulator → accepted → filled → position_open → exit_requested → closed, plus failure states. Every transition is an append-only event.
- **Controls:**
  - start, pause, resume and stop, all trusted-network only;
  - a halt on a failure condition or the kill switch;
  - halt and stop flatten the account;
  - a dataset feed completes at `end_of_data`.
- **Review.** `POST /paper/accounts/{id}/review` promotes to `paper_validated` only on forward evidence. Paper bars that predate the package's registration are a replay, not forward evidence, and the review refuses promotion.

## 4. Risk (`research/trading/risk.py`, `portfolio.py`)

A risk profile is versioned and immutable. All 16 limits are required and range-checked, and a missing or out-of-range limit rejects the profile. The pre-trade check reports every check and rejects on any failure:

- kill switch;
- market open;
- account state available and fresh;
- price available and fresh;
- spread non-negative and normal;
- symbol spec available;
- volume valid;
- risk per trade;
- open risk;
- daily, weekly and drawdown loss;
- positions;
- instrument and correlated exposure;
- leverage;
- margin level and free margin;
- consecutive losses;
- execution failures.

Unknown correlations count as fully correlated. A model or research agent cannot change limits: profiles are written only through the trusted API with a reason, and every decision is journalled.

The kill switch has global, account and strategy scope. Engaging it halts the affected paper accounts. Engaging and releasing need a reason, and both are journalled.

The journal is an append-only hash chain. `GET /journal` reports `intact` or `broken_at`.

## 5. Execution simulator (`simulator.py`)

The simulator is conservative by construction:

- the fill is at the next bar open plus spread and slippage, after latency;
- when the stop and the target both fall inside one candle, the stop is assumed hit;
- a gap through the stop fills at the open;
- fills are whole unless depth is supplied;
- volume is tick volume, not traded volume.

The limitations are returned with every simulation.

## 6. MT5 bridge (`research/trading/mt5.py`, `ThanosBridge.mq5`)

- **Direction and signing.** The EA pushes HMAC-SHA256-signed JSON to `POST /mt5/bridge` (`X-Thanos-Signature`). The backend never connects to the terminal and has no order call. The EA has no `OrderSend` or `CTrade`, and a test checks that.
- **Pairing and refusals.** A terminal is `awaiting_pairing` until a trusted operator calls `/mt5/connect`. The bridge refuses:
  - with no `THANOS_MT5_BRIDGE_SECRET` (`not_configured`);
  - on a bad signature (401) or an unpaired terminal (403);
  - on stale, duplicate or out-of-order messages, which are counted.
- **Telemetry:**
  - Each field carries `fresh`, `stale` or `unavailable`; a missing value is never zero.
  - The account login arrives only as an HMAC hash.
  - Quotes record their time basis (`utc_from_current_server_offset` or `unknown`). The clock offset is measured and a suspect clock is flagged.
  - Depth is labelled as one broker's displayed book.
- **Requests.** Bars, ticks, symbol and depth are requested through `/mt5/requests` and answered by the EA on its next poll. Bars are closed bars only.

## 7. API

All writes are accepted only from loopback or `THANOS_WORKFLOW_TRUSTED_NETWORKS` (not authentication). The bridge route also needs the signature. Errors use `{"error": {"code", "message"}}`. No response carries the bridge secret, a broker password, a login or a terminal path. `docs/API_CONTRACTS.md` lists the routes.

## 8. Android Trading Center

Sections A–S, as the prompt lists them:

- A–G: overview, MT5 connection, account, market watch, symbols, live bid/ask telemetry, ticks and spread;
- H–I: strategy library and eligibility;
- J–L: paper trading, open paper positions and trade history;
- M–O: risk dashboard, portfolio exposure and execution simulator;
- P–Q: experiments and journal;
- R: alerts and kill switch;
- S: system health.

Behaviour:

- **Labels.**
  - A fixed "PAPER TRADING ONLY - live trading disabled" banner is always shown.
  - Each section shows a data-source line: MT5 live telemetry, the paper engine with simulated fills, the simulator on historical data, or the research registry.
  - Every paper line carries a `[PAPER]` prefix, and simulations carry `[SIMULATION]`.
- **Warnings.** Stale quotes and terminals, clock suspicion, halted accounts, engaged kill switches, a broken journal and exposure alerts are shown in red.
- **States.** Loading, offline, error, partial and empty are told apart.
- **Connection.** The connection status is the backend's; the phone infers nothing.
- **Credentials.** The app stores no broker credential.

## 8.1 Real-data run (2026-12-09)

Four rules were declared before any result was seen: RSI(14) < 30 mean reversion, and a pullback above EMA200 with z20 < −1.5, each on BTCUSDT and ETHUSDT. The data was the Phase 12 Binance H1 datasets (13,127 bars each). Discovery used the first 60 %, and the evaluation used the full series, so the holdout is the reserved tail. The symbol specs were operator-declared. Costs were about 1 bp spread plus 0.1 % commission per side.

| Rule | Symbol | Research trades | Purged CV pooled mean R | one-sided p | Positive folds | State |
| --- | --- | --- | --- | --- | --- | --- |
| rsi_reversion | BTCUSDT | 107 | −0.420 | 0.9999 | 0 / 5 | rejected at purged CV |
| trend_pullback | BTCUSDT | 89 | +0.056 | 0.33 | 4 / 4 usable | rejected at purged CV |
| rsi_reversion | ETHUSDT | 114 | −0.120 | 0.86 | 3 / 5 | rejected at purged CV |
| trend_pullback | ETHUSDT | 87 | −0.196 | 0.94 | 1 / 5 | rejected at purged CV |

- All four reproduced, with identical result hashes.
- No strategy reached `paper_eligible`, so no real-data paper account was run. Both holdout reservations are still `untouched`, with no access entries.
- This agrees with Phase 12: these datasets show no statistically supported edge.
- EURUSD M1 was not evaluated in this run.
