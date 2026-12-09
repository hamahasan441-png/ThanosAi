# Quantitative Research Lab (Phase 11)

Module 10 in `docs/MODULE_REGISTRY.md`. Code: `research/quant/`, `backend/app/api/v1/quant.py`, `backend/app/services/quant_runtime.py`, the workflow tasks in `ai/workflows/adapters.py`, Alembic `0006_quant`, and the Android Quant Lab sections.

The lab is a layer over engines that already existed. It does not re-implement any of them:

| Reused | From |
| --- | --- |
| Versioned datasets, Phase 08 quality gate, candle backtester, adversarial tests, BH/Holm and deflated Sharpe, portfolio research, the research ledger | `research/discovery/` (Phase 08) |
| Cross-market alignment, correlation, rolling correlation, lead/lag, sessions and regimes | `research/intelligence/` (Phase 09) |
| Long-running work, retries, timeouts, idempotency, events | `ai/workflows/` (Phase 10) |

There is no new queue, scheduler, worker or event bus. Acquisitions and experiment runs are Phase 10 workflow executions.

## 1. Instruments and providers

`research/quant/instruments.py` holds the instrument registry. It covers seven instruments: XAUUSD, XAGUSD, EURUSD, GBPUSD, USDJPY, BTCUSDT and ETHUSDT. Each records:

- asset class and tick size;
- session calendar and contract size, where known;
- supported timeframes;
- the provider symbol and price side for each provider.

The registry content has a metadata version, which is a hash. Each acquisition records the version it used in `quant_instrument_versions`.

`research/quant/providers.py` declares each provider's capabilities: asset classes, data types, timeframes, historical coverage, authentication, rate limit and network hosts.

| Provider | Data | Price side | Host |
| --- | --- | --- | --- |
| `binance` | public spot klines (OHLCV, trade count) | trade | `data-api.binance.vision` |
| `dukascopy` | `.bi5` minute candles | BID only | `datafeed.dukascopy.com` |
| `mt5_export` | CSV exports in `THANOS_QUANT_IMPORT_PATH` | as exported; spread when the export has it | none (local files only) |

`mt5_export` is an import interface for files a person exported. It is not an MT5 terminal connection and has no order path.

Provider state is derived from recorded events, never from the existence of an adapter:

| State | When |
| --- | --- |
| `not_configured` | no import path for `mt5_export` |
| `rate_limited` | the last failure was HTTP 429 within one hour |
| `unavailable` | a failure within 24 hours, with no success after it |
| `partially_available` | both successes and recent failures |
| `available` | a completed acquisition over the real network |
| `unverified` | nothing recorded yet |

`live_tested` is true only after a success event with `live=true`. Test transports and injected clients record `live=false`.

Hosts come from the provider declaration. Request URLs are built from fixed templates. A caller cannot supply a URL, so the acquisition path has no arbitrary fetching or SSRF surface. The MT5 import reads only files directly inside the configured folder: no path components and no symlinks.

No provider in this build serves bid/ask quotes or ticks. Spreads are never derived from OHLC. A dataset without observed spreads is not eligible for `spread_sensitive_research`, and no dataset is eligible for `tick_execution_research`.

## 2. Acquisition

`research/quant/acquisition.py` handles acquisition. `POST /api/v1/quant/acquisitions` validates the request and returns 202 with the acquisition record. It then starts the built-in workflow `quant.acquire`, which runs the task `market_data.acquire`.

Validation:

- the provider must be known and configured;
- the instrument and timeframe must be supported by that provider;
- the range must be in the past, with start before end;
- the range is limited by `THANOS_QUANT_MAX_BARS`.

Properties:

- **Chunked.** A range is split into provider-sized chunks, and each chunk's status is stored.
- **Idempotent.** The acquisition id is derived from provider, instrument, timeframe, range and options. Repeating the same request returns the existing record (`created: false`).
- **Resumable.** `POST …/resume` resets failed and rate-limited chunks to pending. Completed chunks are not fetched again.
- **Retries and rate limits.** Failed chunks retry with exponential backoff and honour `Retry-After`, capped at 120 s. A 429 that outlasts the retries stops the run with stop reason `rate_limited`: `partial` if some chunks were stored, otherwise `failed`. Three consecutive chunk failures also stop the run.
- **Raw data.** Raw bytes are stored content-addressed (`raw/<provider>/<sha[:2]>/<sha>.bin`), written once and verified by hash on every read. A tampered file fails as `raw_corrupt`. A raw manifest lists the chunks.
- **Limits.** Limits cover concurrent acquisitions, total bars, total raw megabytes and time per batch (`THANOS_QUANT_*`).
- **Cancel.** `POST …/cancel` sets `cancel_requested`. The next batch stops, and a queued acquisition is cancelled at once.
- **Normalisation.** Raw data is re-parsed and sorted. Out-of-order rows are counted. Identical duplicates are removed and counted. Conflicting duplicates are kept, and the quality report flags them.

Only a `completed` acquisition registers a dataset. That uses the Phase 08 `DatasetStore` with the previous version as parent, plus a provenance row and a quality assessment.

`partial`, `failed`, `cancelled` and `no_data` acquisitions register nothing. Their report says what is missing and gives `quality_state_if_registered`, so nobody mistakes partial data for a dataset.

**Phase 10 interaction.** The task returns `Pending` between time-budgeted batches. Phase 10 re-polls a pending step only in `reconcile`, which a worker runs every `reconcile_every_s` (15 s by default). A long acquisition therefore advances about one batch per batch time plus up to 15 s.

Cancelling the workflow execution does not cancel the acquisition record. Use the quant cancel route. This is the same limitation as Phase 10 known issue 4.

## 3. Quality and lineage

`research/quant/quality.py` runs the Phase 08 gate and adds Phase 11 rules. Each finding has:

- a rule id, dimension and method;
- the interval affected, a severity and a count;
- evidence;
- its research impact;
- a suggested investigation.

The seven dimensions are completeness, structural validity, timestamp integrity, continuity, statistical consistency, source reliability and metadata completeness.

Coverage counts expected open bars from the session calendar. It excludes closed bars and fixed-date holidays, and reports gaps.

Assessment states: `accepted`, `accepted_with_warnings`, `quarantined`, `rejected`, `incomplete`, `unavailable`.

Anomalous records are never deleted. They stay in the dataset and are reported.

Eligibility is computed per research type:

- `candle_research`
- `spread_sensitive_research` (needs observed spreads)
- `tick_execution_research` (needs tick data; never true in this build)
- `volume_research` (needs a declared volume meaning)
- `multi_market_research`

Synthetic series are never eligible for any of them.

Experiments run the gate before they are created. A dataset that fails returns `422 dataset_gate_failed` with the reason for each dataset. A Phase 08 dataset with no Phase 11 assessment is assessed when first used.

Lineage tables:

- `quant_dataset_provenance` records the provider, acquisition, raw hash, normalized hash, code, normalization and validation versions, and parent. Rows are immutable: an update raises.
- `quant_experiment_dependencies` records which experiments used which dataset versions.

## 4. Experiments

`research/quant/experiments.py` defines nine kinds:

- `single`, `multi_instrument`, `multi_timeframe`
- `strategy_comparison`, `parameter_sensitivity`
- `walk_forward`, `out_of_sample`, `robustness`, `portfolio`

A spec names:

- datasets (id and version);
- strategies (Phase 08 strategy specs);
- parameter grids;
- execution assumptions (spread, slippage, commission rate, entry delay, initial equity, risk per trade);
- `walk_forward_windows` and the out-of-sample split;
- a seed.

Limits: datasets, strategies, units, bars per dataset, grid variants, Monte Carlo runs, and concurrent runs.

The config hash is SHA-256 over:

- the resolved dataset versions and their content hashes;
- the strategies, parameters and execution assumptions;
- the windows and seed;
- the code version.

Creating an experiment whose hash equals an earlier one stores it with `repeat_of`. Repeats are reported as "not independent evidence", and the effective trial count is the number of distinct configs.

A run starts the workflow `quant.experiment` (task `quant.experiment.run`). The run executes units in time-budgeted batches.

Each backtest unit is a Phase 08 backtest with costs, plus a zero-cost gross backtest, so the report separates gross from net. It also computes performance, risk and a trade p-value. Each unit is recorded in the Phase 08 research ledger.

`finalize` then:

1. corrects p-values across units (Benjamini–Hochberg and Holm);
2. applies the deflated Sharpe with effective trials;
3. checks out-of-sample and walk-forward consistency;
4. assigns evidence labels and collects warnings;
5. computes a deterministic result hash and checks reproducibility (`first_run`, `reproduced`, `not_reproduced`) against earlier runs with the same config hash.

## 5. Analytics and evidence

`research/quant/analytics.py` computes three groups of metrics.

- **Performance:** net and gross return, CAGR, profit factor, win rate, expectancy, Sharpe, Sortino, Calmar, recovery factor, trades per 30 days, exposure and holding time. CAGR is `null` under one year, with a note.
- **Risk:** drawdown and return distributions, trade R quantiles, VaR and ES at 95/99, annualised volatility, top-5 concentration, consecutive losses.
- **Validity:** the statistical checks behind the evidence labels below.

Annualisation uses 365 days for crypto and 260 for FX and metals.

Evidence labels, weakest to strongest:

1. `insufficient_evidence` (fewer than 30 trades)
2. `exploratory`
3. `statistically_supported` (BH q < 0.05 and deflated Sharpe probability > 0.95)
4. `out_of_sample_validated`
5. `robust_under_adversarial_testing`

Tradability is always `not_assessed`. Paper trading is Module 12.

The trade p-value is two-sided. A strategy that loses reliably can have a small p-value, but the deflated Sharpe requirement keeps it at `exploratory`. Read the sign of the return, not only the p-value.

Significance is not profitability, and no result is a causal claim.

## 6. Multi-market analytics and comparisons

`POST /api/v1/quant/multimarket` is synchronous and bounded to six series and 100,000 bars after conversion; a larger request returns 413. Each dataset must pass `multi_market_research` eligibility.

Timeframes are converted explicitly with closed buckets, and an incomplete last bucket is dropped. Pairs use an inner join on open time, and gaps are excluded, never filled. Lead/lag is selected on the first 70% and confirmed on the rest. Results are never causal.

`POST /api/v1/quant/comparisons` checks compatibility before showing numbers. It flags differences in:

- instruments and timeframes;
- dataset versions;
- execution assumptions;
- evaluation windows;
- kind;
- code version (a warning).

`GET /api/v1/quant/experiments/{id}/report` returns:

- sources, each with its dataset hash, provider, raw hash and quality warnings;
- the code version, config hash and parameters;
- statistics, units and warnings;
- reproducibility, the environment, and whether the result hash verified;
- limitations.

## 7. API

Prefix `/api/v1/quant`. Mutating controls accept requests only from loopback or `THANOS_WORKFLOW_TRUSTED_NETWORKS` (403 `untrusted_client`): acquisition create, cancel and resume; experiment run; run cancel. That restriction is not authentication. Module 13 adds authentication and RBAC.

| Route | Result |
| --- | --- |
| `GET /status` | `configured` or `not_configured` with a reason, execution mode, providers, MT5 import state, limits, metadata version |
| `GET /instruments`, `GET /instruments/{symbol}`, `GET /instruments/{symbol}/coverage` | registry, metadata history, datasets per instrument |
| `GET /providers`, `GET /providers/{id}`, `GET /providers/{id}/health` | capabilities, derived state, `live_tested`, event history |
| `POST /acquisitions` (202), `GET /acquisitions`, `GET /acquisitions/{id}` | create and start the workflow; list; detail with chunk status, problem chunks, progress and report |
| `POST /acquisitions/{id}/cancel`, `POST /acquisitions/{id}/resume` (202) | trusted only |
| `GET /datasets[?instrument]`, `GET /datasets/{id}/{v}`, `…/quality`, `…/lineage`, `…/coverage` | datasets with quality state and provenance flag |
| `POST /experiments` (201), `GET /experiments`, `GET /experiments/{id}` | create (gate runs here); list; detail with runs |
| `POST /experiments/{id}/run` (202) | trusted only; reuses an active run |
| `GET /experiments/{id}/results`, `…/reproducibility`, `…/report` | stored results, reproducibility status, full report |
| `GET /runs/{id}`, `POST /runs/{id}/cancel` | run with result; cancel is trusted only |
| `POST /comparisons` (201), `GET /comparisons/{id}` | compatibility and rows |
| `POST /multimarket` | profiles, pairs and statement |

Error codes:

| Status | Codes |
| --- | --- |
| 503 | `quant_not_configured` (no `THANOS_RESEARCH_DATA_PATH`), `workflows_not_configured` |
| 404 | `unknown_provider`, `unknown_instrument`, `unknown_acquisition`, `unknown_dataset`, `unknown_experiment`, `unknown_run`, `unknown_comparison` |
| 409 | `provider_not_configured`, `not_cancellable`, `not_resumable` |
| 429 | `too_many_acquisitions`, `too_many_runs` |
| 413 | `range_too_large` from `/multimarket` |
| 400 or 422 | `unsupported_instrument`, `unsupported_timeframe`, `invalid_range`, `range_too_large`, `too_many_units`, `too_many_variants`, `dataset_gate_failed` (with `details.items`), `invalid_*` spec errors |

## 8. Workflow tasks

| Task | Permissions | Timeout | Retry |
| --- | --- | --- | --- |
| `market_data.acquire` | `network_read`, `research_compute` | 6 h total | transient categories; idempotent |
| `market_data.validate` | `research_compute` | 600 s | idempotent |
| `quant.experiment.run` | `research_compute` | 12 h total | transient categories; idempotent |

Each task declares input and output schemas. A non-completed acquisition fails as `data_incomplete` or `rate_limit_exhausted` (code `acquisition_<status>`), so a workflow never treats partial data as success. A failed run fails as `research_failed`.

Events `quant.dataset.registered` and `quant.experiment.completed` are typed in `ai/workflows/events.py`.

`market_data.register`, `quant.experiment.prepare`, `quant.experiment.compare` and `quant.report.generate` are not separate tasks:

- registration happens inside a completed acquisition;
- preparation happens at experiment creation;
- comparisons and reports are synchronous and bounded.

## 9. Storage

Alembic `0006_quant` adds 12 tables:

- `quant_provider_events`
- `quant_instrument_versions`
- `quant_acquisitions`
- `quant_acquisition_chunks`
- `quant_raw_objects`
- `quant_dataset_provenance`
- `quant_quality_assessments`
- `quant_experiments`
- `quant_experiment_dependencies`
- `quant_runs`
- `quant_results`
- `quant_comparisons`

The tables live in the research database (`THANOS_RESEARCH_URL`, or SQLite under the research data path). PostgreSQL is authoritative when configured. Raw and dataset files live under `THANOS_RESEARCH_DATA_PATH`.

## 10. Android

The existing Quant Lab screen has a section selector. There is no new route.

- **Backtest:** the Phase 08 screen, unchanged.
- **Data (A):** status, providers with state and `live_tested`, instruments.
- **Datasets (B):** quality and lineage per dataset.
- **Acquire (C):** a form, plus a list with cancel and resume.
- **Experiments (D):** choose datasets, kind and spread; create, run (polled) and report.
- **Reports (E):** the report lines and comparisons.

Each list distinguishes loading, empty, offline, error and partial. Backend error codes are shown as sent. JSON parsing stays in `:core:network`, and `:feature:command` receives strings.

## 11. Real-data run (2026-12-09)

Run through the API and a Phase 10 worker against the real provider hosts. No mocked client was used.

| Acquisition | Result |
| --- | --- |
| Binance BTCUSDT H1, 2024-01-01 to 2024-07-01 | completed, 5/5 chunks, 4368 bars, `accepted_with_warnings` 98.57 (1 price jump) |
| Binance ETHUSDT H1, same range | completed, 5/5 chunks, 4368 bars, `accepted_with_warnings` 97.14 (3 price jumps, 2 extreme returns) |
| Dukascopy EURUSD M1, 2024-03-04 to 2024-03-06 | completed, 2/2 chunks, 2880 bars, `accepted_with_warnings` 94.29. Not spread-eligible (BID only). |

Both providers were then `available` with `live_tested: true`. Earlier phases saw Dukascopy return HTTP 429, so its availability changes over time.

Experiments with an RSI band strategy and a fixed spread of 5.0 price units:

- `single` (BTCUSDT): net −30.6%.
- `multi_instrument`: BTCUSDT net −30.6%; ETHUSDT net −54.8% (two-sided p 0.0003, a reliable loss).
- `walk_forward` (4 windows).
- `out_of_sample`.

Every unit was labelled `exploratory`, with tradability `not_assessed`.

Multi-market H4 BTCUSDT/ETHUSDT: correlation 0.83 (95% CI 0.81–0.85), with rolling correlation between 0.61 and 0.94. Lead/lag claim: `none`.

These numbers describe one strategy over one half-year. They are not a finding about either market.
