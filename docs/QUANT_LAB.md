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
| `dukascopy_ticks` (M19) | `.bi5` hourly tick files, built into M1 bars | BID bars; spread = ask − bid at each minute's first quote; volume = quote count | `datafeed.dukascopy.com` |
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

`dukascopy_ticks` (M19) reads Dukascopy's hourly tick files (20-byte records: milliseconds, ask, bid, ask and bid volume). It builds M1 bars from the bid, keeps the measured spread of each minute's first quote, and counts quotes as volume. Records that are impossible (time outside the hour, non-positive prices, ask below bid) are dropped and counted. A minute without quotes has no bar. The provider serves M1 only, at most 31 days per acquisition, at one request per second.

Spreads are never derived from OHLC. A dataset without observed spreads is not eligible for `spread_sensitive_research`. Tick-derived bars are spread-eligible. No dataset is eligible for `tick_execution_research`: datasets hold bars, not quotes, so fills between quotes cannot be simulated, and candles are never converted to ticks.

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
| `POST /feeds` (201), `GET /feeds[?status]`, `GET /feeds/{id}` | M19: create a feed (idempotent per provider, instrument and timeframe), its schedule and a first poll; list; detail with segments, gaps, gap summary, snapshots, in-flight segment and `places_orders: false` |
| `POST /feeds/{id}/pause`, `…/resume` (202), `…/stop`, `…/snapshot` (202) | M19: switch the feed and its schedule; request a snapshot |
| `POST /comparisons` (201), `GET /comparisons/{id}` | compatibility and rows |
| `POST /multimarket` | profiles, pairs and statement |
| `POST /microstructure` | M23: signed flow, Kyle's λ, Amihud, Roll and Corwin–Schultz against the measured spread, VPIN on a dataset's research rows (§14) |
| `POST /replays` (201), `GET /replays`, `GET /replays/{id}`, `GET /replays/{id}/frames` | M24: tick replay of a Phase 08 rule on a Dukascopy tick dataset's stored quotes; list; detail; one page of thinned quote frames with the trade events (§15) |
| `POST /costs` | M24: measured spread and latency drift from stored quotes, or a bar dataset's spread column (§15) |

Error codes:

| Status | Codes |
| --- | --- |
| 503 | `quant_not_configured` (no `THANOS_RESEARCH_DATA_PATH`), `workflows_not_configured` |
| 404 | `unknown_provider`, `unknown_instrument`, `unknown_acquisition`, `unknown_dataset`, `unknown_experiment`, `unknown_run`, `unknown_comparison`, `unknown_feed` |
| 409 | `provider_not_configured`, `not_cancellable`, `not_resumable`; feeds: `not_pausable`, `not_resumable`, `not_stoppable`, `feed_empty`, `nothing_new` |
| 429 | `too_many_acquisitions`, `too_many_runs`, `too_many_feeds` |
| 413 | `range_too_large` from `/multimarket` |
| 400 or 422 | `unsupported_instrument`, `unsupported_timeframe`, `invalid_range`, `range_too_large`, `too_many_units`, `too_many_variants`, `dataset_gate_failed` (with `details.items`), `invalid_*` spec errors; feeds: `provider_not_followable`, `invalid_request` |

## 8. Workflow tasks

| Task | Permissions | Timeout | Retry |
| --- | --- | --- | --- |
| `market_data.acquire` | `network_read`, `research_compute` | 6 h total | transient categories; idempotent |
| `market_data.validate` | `research_compute` | 600 s | idempotent |
| `quant.experiment.run` | `research_compute` | 12 h total | transient categories; idempotent |
| `market_data.follow` (M19) | `network_read`, `research_compute` | 6 h total; each step is one time-budgeted poll | transient categories; idempotent |

Each task declares input and output schemas. A non-completed acquisition fails as `data_incomplete` or `rate_limit_exhausted` (code `acquisition_<status>`), so a workflow never treats partial data as success. A failed run fails as `research_failed`.

Events `quant.dataset.registered`, `quant.experiment.completed` and `quant.feed.snapshot` (M19) are typed in `ai/workflows/events.py`. An Infinity research programme (M25, `docs/INFINITY_VALIDATION_STANDARD.md`) subscribes to its feed's `quant.feed.snapshot` events and runs a round on each new snapshot.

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

Alembic `0010_quant_feeds` (M19) adds 4 tables: `quant_feeds` (versioned rows), and the append-only `quant_feed_segments`, `quant_feed_gaps` and `quant_feed_snapshots`. It creates only new tables, and its downgrade drops only them.

The tables live in the research database (`THANOS_RESEARCH_URL`, or SQLite under the research data path). PostgreSQL is authoritative when configured. Raw and dataset files live under `THANOS_RESEARCH_DATA_PATH`.

## 10. Android

The existing Quant Lab screen has a section selector. There is no new route.

- **Backtest:** the Phase 08 screen, unchanged.
- **Data (A):** status, providers with state and `live_tested`, instruments.
- **Datasets (B):** quality and lineage per dataset.
- **Acquire (C):** a form, plus a list with cancel and resume.
- **Live (C2, M19):** a follow form (followable providers only, backfill days, poll minutes), the feeds with pause, resume, stop and snapshot as the server state allows, and a detail with segments, gaps by kind, snapshots and "Places no orders".
- **Experiments (D):** choose datasets, kind and spread; create, run (polled) and report.
- **Reports (E):** the report lines and comparisons.
- **Liquidity and Regimes (M23):** see §14.
- **Physics (M26):** pick a stored dataset version and compute its physics profile (`POST /infinity/physics/profile`, 19 surrogates by default; the client waits up to 300 s). Each measurement is a gauge with its z against surrogates. An undefined value has no marker; a measurement the backend marks unreliable is grey, with "not reliable on this series".
- **Live market view (M26):** opening a feed loads its newest snapshot and draws its last 500 closes. The chart request is bars only: no families, no outcomes, at most 3,000 bars, and no holdout read. "Regime band" and "Physics gauges" compute those results for that snapshot. Each result is drawn only when it was computed for that snapshot's dataset label.
- **Direct routes (M26):** `quant/{section}` opens a section by name. The home screen's "Market research" card links to Data, Physics, Liquidity, Regimes and Replay, and to Infinity's Programmes tab.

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

## 12. Live market data feeds (M19)

`research/quant/feeds.py` keeps a dataset current from closed bars. A feed follows one instrument and timeframe from one followable provider. It has no path to a broker and places no orders.

**Followable providers.** A provider is followable when it publishes closed bars, or complete files, on a fixed boundary:

| Provider | Boundary | Settle time |
| --- | --- | --- |
| `binance` | the timeframe | 60 s |
| `dukascopy_ticks` | the hour (one tick file per hour) | 3600 s |

`dukascopy` candles and `mt5_export` are not followable. Creating a feed for them returns 400 `provider_not_followable`.

**Polling.** A feed has a Phase 10 interval schedule (60 s to 24 h, `missed_policy` skip) that starts the workflow `quant.follow` (task `market_data.follow`). Each poll:

1. takes a lease on the feed (300 s), so two polls never record at once;
2. computes the range from the cursor to the newest boundary that closed at least the settle time ago (at most 7 days, or the provider's maximum);
3. fetches the range as an ordinary acquisition, stepped with `register=False`: the same chunk ledger, raw store, retries, pacing and provider health as any acquisition, but no dataset per poll;
4. records the segment, then moves the cursor.

There is no fetching outside acquisitions, and no WebSocket. Nothing is "live" faster than the provider publishes closed bars.

**Checkpoints and restarts.** The cursor moves only when a segment is recorded. An interrupted segment is an acquisition with a ledger. The next poll steps or resumes it, so a crash or restart loses no fetched chunk. A segment that is still incomplete after 3 polls is recorded with its unfetched chunks as gaps.

**Gaps.** Four kinds go to the gap ledger: `no_data` (the provider had no file or no bars), `invalid_file`, `unfetched` (failed after 3 polls) and `missing_bars` (timeframe slots inside fetched chunks that have no bar). The ledger does not apply the session calendar, so a closed market (an FX weekend, a quiet minute without quotes) shows as gaps there; the snapshot's quality assessment applies the calendar. Touching gaps of the same kind are merged. A segment keeps at most 500; the rest are summarised in one entry that points to the acquisition ledger. Nothing fills a gap.

**Snapshots.** A snapshot turns the rows up to the cursor into an immutable dataset version (`feed_<provider>_<symbol>_<tf>_<id>`). Each snapshot:

- extends the previous one and names it as its parent (provenance relation `extends`);
- has a raw manifest listing every segment's raw hash;
- has a Phase 11 quality assessment.

The first snapshot is taken once the feed has caught up; later ones every `snapshot_every_s` (1 h to 30 days, default 1 day) or on request. A snapshot request with no new rows returns 409 `nothing_new`.

**Controls.**

- Pause and stop switch the schedule off; resume switches it on and polls at once.
- Stop cancels the in-flight acquisition. Its fetched chunks stay in the raw store.
- A stopped feed keeps its segments, gaps and snapshots.
- Creating a feed that already exists returns it (`created: false`).
- At most 8 feeds may be active or paused (`429 too_many_feeds`).
- Feeds share the acquisition concurrency limit. A poll that finds no free slot records `deferred` and tries at its next run.

**Security.** POST routes need `data:acquire` and are audited (`write`, `heavy` rate class); GET routes need `research:read`. The route policy has 389 entries.

### Real-data run (2026-12-11)

Run against the real provider hosts through `FeedService`, with the live HTTP client, a SQLite store and the real clock. No mocked client was used. The response bodies in `android/core/network/src/test/resources/quant/` were then served by the API over a copy of that data, and are unedited.

| Feed | Result |
| --- | --- |
| Binance BTCUSDT M1, backfill 0.25 day | Poll 1 (08:09 UTC): `recorded, up_to_date, snapshot`: 360 bars with open times 02:08 to 08:07, no gaps, snapshot 0 `accepted` (score 100). After 150 s, poll 2: `recorded, up_to_date`: 5 bars. A snapshot request: snapshot 1, 365 bars, parent snapshot 0, `accepted`. Last close 46421.14. Not spread-eligible (Binance klines have no quotes). |
| Dukascopy EURUSD ticks → M1, backfill 0.25 day | Poll 1: chunk 0 (01:00) failed 4 times with `timeout: ConnectTimeout`; the acquisition ended `partial` and the feed answered `retry_later` without moving its cursor. Poll 2: the same acquisition resumed, fetched only chunk 0, and completed 6/6: `recorded, up_to_date, snapshot`. 360 bars with open times 01:00 to 06:59, no gaps, snapshot `accepted` (score 100), `spread_sensitive_research` eligible. Measured spread: median 0.00003, maximum 0.00006 (0.3 and 0.6 pips). |

Both providers were then `live_tested`.

The snapshots of this run were assessed before the `dukascopy_ticks` volume meaning was added to the quality rules, so their stored assessment reads `volume_semantics: unknown`. Later assessments name it as the quote count.

This run was on a cloud container, not a phone. On a phone, the embedded backend runs the same worker and scheduler, but only while the app's process lives.

## 13. Extension feeds, signed flow and the data catalogue (M20)

**Extension feeds.** A feed created with `extends: "<dataset_id>@<version>"` continues that stored version exactly, instead of starting a new dataset. With `until: <epoch>` it records history to that bound once and stops; it gets no schedule.

- The base must be a historical, accepted, non-empty version.
  - Its provider, instrument, timeframe, price side and provider symbol must match the request, or the request is refused with 409 `extension_mismatch`. The provider comes from its provenance or, when it has none (data imported before provenance existed), from its manifest.
  - A base that is not accepted is refused with 409 `base_rejected`; an unknown base with 404 `unknown_dataset`.
- The feed starts at the base's last bar plus one timeframe.
- `until` must be on the timeframe grid, after the start, and no later than now minus the provider's settle time.
  - Without `until`, the provider must be followable.
  - With `until`, any provider whose chunks plan without request options may be used. That includes `dukascopy` candles, whose day files are read only after the day is over (`feed_align_s` and `feed_settle_s` are 86 400 s). `mt5_export` is refused (`provider_not_followable`).
- The base rows plus the new rows must stay within `max_bars` (`range_too_large`).
- An until-feed takes segments of up to 31 days and one snapshot when it reaches `until`. Its status is then `stopped`, with the note `reached_until`.
- The snapshot is saved under the base's dataset id, with the base as its parent (provenance relation `extends`).
- Every snapshot is checked to be an exact prefix-extension of its parent: the parent's rows must come back unchanged, NaN for NaN. Otherwise it is refused with 409 `snapshot_prefix_broken` and nothing is registered.
- The same request again returns the existing feed (`created: false`), so a finished extension is not fetched twice. A different `until` is a different feed.

**Storage.** `quant_feeds` gains two nullable columns, `extends` and `until`: Alembic `0011_feed_extends` on PostgreSQL. On SQLite (the phone), `QuantStore` adds a missing nullable column at start-up with `ALTER TABLE … ADD COLUMN`. A missing non-nullable column stops the start with an error instead of guessing.

**Signed order flow.**
- Binance klines carry taker-buy base volume (field 9). It is now kept as `Bars.buy_volume`; a missing or unreadable value is NaN, never zero.
- The column is optional, like `spread`. A version's content hash includes it only when present, so every earlier version keeps its hash.
- Quality rules:
  - `Q.buy_volume_out_of_range` (critical): taker-buy volume below 0 or above the bar's volume.
  - `Q.buy_volume_unobserved` (info): a count of unobserved bars.
- Eligibility: the task `order_flow_research` needs an accepted, non-synthetic series from a source that publishes taker-buy volume, with at least 95% of bars observed.
- An extension of an older Binance version keeps NaN on the base rows: that history was stored before the field was kept, and it is not back-filled.

**Catalogue and resolver** (`research/quant/engine.py`, read-only):
- `GET /quant/catalogue?instrument=` lists, per instrument and timeframe:
  - every source that serves it, with what it publishes (spread, flow, ticks, follow), whether it is configured, and whether it is live-tested;
  - every stored version, with its quality state and whether it carries spread or flow;
  - the feeds;
  - the freshest accepted historical version.
- `GET /quant/resolve?instrument=&timeframe=&needs=spread,flow,ticks,follow&start=&end=` chooses one source and says why, or names what each candidate lacks. Sources are ordered live-tested first, then followable, then in the instrument registry's order; that order is documented, not a quality score. The answer also lists the stored versions that already cover the range.
- Both need `research:read`. The route policy has 392 entries.

**Android.** The Quant Lab **Live** section has Extends and Until fields, and a feed's detail shows the base it continues and the bound. **Data** adds the catalogue (only what is stored or followed) and a resolve form. Tests decode unedited bodies from the capture run below.

### Real-data run (2026-12-11)

Live HTTP client, real clock, SQLite; `FeedService` driven directly over a copy of the CP-021 evidence folder (the CP-021 originals are unchanged).

| Base | Extension | Result |
| --- | --- | --- |
| `binance_btcusdt_h1@6c553938382664886415` (17,543 bars, 2023-01-01 to 2024-12-31) | until 2026-12-01 00:00 UTC | `stopped` (`reached_until`) in 37 s: 16,776 new bars, 2025-01-01 00:00 to 2026-11-30 23:00, no missing bar, taker-buy volume observed on all new bars. Version `4ae0df5a69d75452c9b7`, 34,319 bars; the base rows are identical (checked column by column). |
| `binance_ethusdt_h1@d7ed9c6d23c83405187d` | until 2026-12-01 00:00 UTC | `stopped` in 36 s: 16,776 new bars, no missing bar; 34,319 bars; the base rows are identical. |
| `dukascopy_eurusd_m1@e2a59b6d24136254879b` (17,280 bars, 2024-03-04 to 2024-03-15; no provenance record, so the provider came from its manifest) | until 2024-03-23 00:00 UTC, through `dukascopy` candles (not followable, so bounded only) | Poll 1 answered `retry_later` (a real transient failure); poll 2 `recorded, up_to_date, snapshot, reached_until`, 121 s in all. 10,080 new bars (2024-03-16 00:00 to 2024-03-22 23:59), no gaps in the ledger; 27,360 bars, `accepted_with_warnings`; the base rows are identical; provenance `extends`, provider `dukascopy`. |

A separate capture run served the Android fixtures through the API and the workflow worker. A one-week BTCUSDT H1 base (168 bars) was extended by a bounded feed to 2026-12-01, giving 720 bars: one snapshot, parent = the base, `accepted`, and no schedule created. An extension request for ETHUSDT on that base was refused with `extension_mismatch`.

These versions are the fresh data the CP-021 holdout lacked. See `INFINITY_VALIDATION_STANDARD.md` ("Retirement and forward holdouts") and CHECKPOINTS CP-033 for the forward-holdout verification.

## 14. Liquidity, order flow and the regime timeline (M23)

**Microstructure** (`research/quant/microstructure.py`, `microstructure-1`, numpy only). Every measure names the input it used, or why it was not computed.

| Measure | Input | Notes |
| --- | --- | --- |
| Signed flow | taker-buy volume (Binance, M20) | `2·buy − volume` per bar; imbalance in [−1, 1]; coverage of observed bars |
| Kyle's λ (Kyle 1985) | signed flow in units of the median bar volume | OLS of the bar's log return on its signed flow with Newey–West (Bartlett) errors, `floor(4(n/100)^(2/9))` lags. **Contemporaneous:** it measures impact within the bar and forecasts nothing |
| Amihud illiquidity (2002) | traded volume | mean \|log return\| per unit of quote volume; refused for Dukascopy, whose volume counts quotes |
| Roll (1984), Corwin–Schultz (2012) | close; high and low | Roll is undefined when the return autocovariance is not negative; negative Corwin–Schultz estimates are set to 0 |
| Spread validation | the measured spread (Dukascopy ticks, M19) | Roll and Corwin–Schultz against the measured relative spread per window (1,440 bars on M1): median ratio, correlation, and how many windows each estimator left undefined |
| VPIN (Easley, López de Prado, O'Hara 2012) | taker-buy volume | volume buckets (50 per day of average volume), split pro rata across bars; 50-bucket window. Without taker flow, bulk volume classification is used and the result says `bvc_estimate`; with quote counts it is refused |

**Routes** (both `research:read`, compute, heavy bucket, audited; 395 policy entries):

| Route | Result |
| --- | --- |
| `POST /quant/microstructure` `{dataset_id, version, start?, end?}` | the measures above on one window of at most 200,000 bars. Omitting `start` reads the latest rows. 413 `range_too_large`, 400 below 200 rows |
| `POST /intelligence/regimes/timeline` `{dataset_id, version, start?, end?, seed}` | timestamped regime lanes on one window of at most 20,000 bars. Omitting `start` reads the latest 20,000 research rows |

Both cut the dataset at the earliest active Infinity holdout (`backend/app/services/holdout_view.py`) before anything is computed. The response carries `holdout_cut` and `research_rows`, and a window that starts at or after the cut is refused with 400. Nothing is stored.

**Timeline lanes** (`research/intelligence/regimes.py`, version 9.3):
- `trend`, `volatility`: the Phase 09 rule states (past bars only);
- `hmm`: the filtered three-state Gaussian HMM (calm, normal, turbulent), fitted on its training rows;
- `pelt_volatility`: PELT (Killick et al. 2012) on a robust log-volatility series, segments labelled low, mid or high by tercile of their return standard deviation. **Retrospective:** it reads the whole window;
- `pelt_drift`: PELT on the EWMA-standardised returns, segments of at least 100 bars, up or down. Retrospective;
- `bocpd`: Bayesian online change points (Adams and MacKay 2007) on 20-bar means of the log-volatility series, Normal–Inverse-Gamma model, hazard 1/50 per block, an absorbing last run-length bin, and the posterior median run length. A change is confirmed after 10 blocks; each point carries the bar at which it was known (`detected_at`) and the delay.

Each causal lane says so. States describe the bars; none is a forecast. ruptures (BSD-2) and changepy (MIT) were algorithm references for PELT; Adams and MacKay's paper for BOCPD. Nothing was copied, and no dependency was added.

**Android.** Quant Lab gains **Liquidity** and **Regimes** sections after Datasets. Each lists the datasets, computes on a tap (a later tap cancels an earlier request), and shows the lines above. Liquidity draws the VPIN series on a fixed 0–1 scale. Regimes draws one coloured band per lane, with black marks at change points, a text legend, and a spoken description of each band (states by share, number of changes). The calls use their own client with a 300 s timeout. Tests decode unedited bodies from the capture below.

### Real-data run (2026-12-11)

Fresh Binance acquisitions, so that every bar carries taker-buy volume (the CP-033 versions carry it only from 2025-01-01, inside their forward holdout):

| Dataset | Bars | Research rows (before the 2025-01-01 forward holdout) |
| --- | --- | --- |
| `binance_btcusdt_h1@2e32634d63c152767641` (2023-12-01 to 2026-11-30, `accepted_with_warnings`, taker flow on 100% of bars) | 26,304 | 9,528 |
| `binance_ethusdt_h1@1e26f43df7c041419c22` (same range) | 26,304 | 9,528 |

Research rows only:

| | BTCUSDT H1 | ETHUSDT H1 |
| --- | --- | --- |
| Mean imbalance; lag-1 autocorrelation; correlation with the bar's return | −0.017; 0.147; 0.486 | −0.0004; 0.178; 0.468 |
| Kyle's λ per median bar volume (HAC se, t, lags; R²) | 0.0170 (0.00053, 32.3, 11; 0.443) | 0.0213 (0.00068, 31.4, 11; 0.434) |
| Amihud, \|log return\| per million of quote volume | 4.6e-5 | 1.1e-4 |
| VPIN mean, 95th percentile (19,847 buckets) | 0.083, 0.119 | 0.080, 0.118 |
| Roll; Corwin–Schultz (no measured spread to check them against) | 13.4 bp; 18.8 bp | 17.0 bp; 23.2 bp |

On hourly crypto bars Roll and Corwin–Schultz are not spread measurements. Their assumptions (a constant spread, bounce as the only negative autocovariance, an intraday range made of spread and variance) do not hold at this frequency, and these bars carry no measured spread to check them against. They are reported only as what the formulas give.

Timeline on the 9,528 research rows (2.1 s for BTC, 2.0 s for ETH, on this machine):
- PELT volatility: 24 segments (BTC) and 23 (ETH).
- BOCPD: 3 confirmed changes on each, known 199 bars (BTC median) and 99 bars (ETH) after they began.
- PELT drift: one segment on each, with no drift change.
- The trend rules call 96% (BTC) and 98% (ETH) of the bars `range`.

**EURUSD ticks: not run in CP-036.** A Dukascopy tick dataset is the only kind that carries a measured spread, so it is where Roll and Corwin–Schultz can be checked. Dukascopy serves one hour per request and answered HTTP 503 often (13 to 90 seconds per hour, some hours failing four times), so the five-day acquisition had not finished when M23 was committed. Its descriptive results, with the two estimators read against the measured spread, are recorded with M24 (CHECKPOINTS CP-037).

The Kyle and drift-regime templates on these research rows and their verification on the forward holdout are in `INFINITY_TEMPLATES.md` ("M23") and CHECKPOINTS CP-036.

## 15. Tick replay and measured costs (M24)

**Replay** (`research/trading/replay.py`, `replay-1`, numpy only). Paper only: nothing is downloaded, nothing is ordered and nothing is promoted.

- **Quotes.** A `dukascopy_ticks` dataset version names its acquisition in its provenance (a feed snapshot names those of its segments and its parent). The acquisition ledger names one raw `.bi5` object per UTC hour; the content-addressed raw store (`AcquisitionService.raw`) returns its bytes after a SHA-256 check. The hours are decoded into bid and ask quotes. Other datasets are refused with 409 `not_tick_data` (or `no_provenance`).
- **Rebuild check.** The quotes are turned back into minute bars with the function that built the dataset (`providers.ticks_to_minutes`, rounded to the instrument's digits). Every bar in the window must match field for field, or the replay is refused (409 `quotes_do_not_rebuild`). A window with a missing hour is refused (409 `quotes_incomplete`).
- **Signals and sizing** are those of the Phase 08 backtester: the rule's signals at each bar's close, computed on bars up to the window's end only; the ATR of the signal bar; `risk_per_trade` of equity per stop distance; one position at a time; both sides at once skipped.
- **Execution, quote by quote.** The entry is `simulator.fill_quote` at the first quote at or after the bar's close plus the latency (buy at the ask, sell at the bid, then adverse slippage). If that quote is older than `max_quote_age_ms` after the target time, the order expires. A long exits at the bid, a short at the ask. A stop fills at the quote that crossed it, so a gap fills worse than the stop. A target is a limit and fills at its price. The time exit is the first quote after the close of the `max_bars`-th bar. There is no intrabar ordering assumption.
- **What it still lacks:** an order book, queue position, partial fills and broker rejections.
- **Comparison.** The same rule runs through the Phase 08 bar backtester on the same window. Trades are matched by signal bar, and the entry difference and exit reason are reported per trade.
- **Result.** It is deterministic. `result_hash` covers the configuration, the rule, the data and quotes digests, the trades and the order counts, and the replay id is its first 24 hex digits. Results are stored as JSON files under `quant/replays/`. A replay of a few days describes execution; it is not evidence that a rule works. No statistic is computed.

**Measured costs** (`POST /quant/costs`):
- On a tick dataset: the quoted spread in points (overall and median by UTC hour), and the latency drift, which is how far the mid moved between a bar's close and the first quote after 0, 100, 250, 500 and 1000 ms (a quote more than 5 s late is dropped). Latency drift is price movement while an order travels, not broker slippage, which these data cannot show. There is no commission in the data.
- On a bar dataset: the spread column, when it has one. Otherwise it is refused with 400 `no_measured_spread`. Only Dukascopy tick datasets carry one.

**Strategy DNA** (M15, version 15.1) gains two options (see `INFINITY_STRATEGY_DNA.md`):
- `cost_source: "measured"` replaces the assumed commission with each bar's observed spread. It needs a measured spread on at least 95% of the research rows.
- `context: <record id>` adds a per-bar condition from a template record whose latest verdict is `out_of_sample_supported`.

**Routes** (400 policy entries):

| Route | Policy | Result |
| --- | --- | --- |
| `POST /quant/replays` `{dataset_id, version, strategy, start?, end?, latency_ms, slippage_points, commission_rate, risk_per_trade, initial_equity, max_quote_age_ms}` (201) | `research:write`, write, heavy, audited | a replay on one window of at most 50,000 bars (413 `range_too_large`) and 4,000,000 quotes, cut at the earliest active holdout |
| `GET /quant/replays` | `research:read` | stored replays, newest first; a summary is withheld when an active holdout now overlaps its window |
| `GET /quant/replays/{id}` | `research:read` | the replay with trades and the comparison; 409 `holdout_overlap` |
| `GET /quant/replays/{id}/frames?from_ms&span_ms&max_frames` | `research:read`, heavy | one page (at most 7 days, 2,000 frames) of `[t_ms, bid, ask, low_bid, high_ask, quotes]` frames, each the last quote of its slice with the slice's extremes, and the trade events in the page. The quotes are read again; 409 `quotes_changed` if their digest differs from the replay's |
| `POST /quant/costs` `{dataset_id, version, start?, end?}` | `research:read`, compute, heavy, audited | measured costs as above |

**Android.** Quant Lab gains a **Replay** section after Regimes. It lists the datasets and takes a latency. A tap replays the rule in the Strategy field on that dataset, opens the hour of the first trade, and asks for its costs. The player draws the bid and ask lines with entry and exit marks on a Canvas, with a text legend and a spoken description of the frame under the cursor. It offers Play and Pause, a speed (1×, 2×, 4×, 8× or 16×), the previous and next hour, and a slider to scrub. Tests decode unedited bodies from the capture below.

### Real-data run (2026-12-11)

The M23 EURUSD tick acquisition (`qa_76686a9aa2299be3f9e3215601916`, completed after one resume: 118 hours done, 2 with no data) built `dukascopy_ticks_eurusd_m1@99c6df10cfcceb7972de`: 7,053 minute bars from 2024-03-04 to 2024-03-08, `accepted_with_warnings`, no holdout.

**Microstructure on these bars** (the check CP-036 could not run):
- measured relative spread: mean 1.99e-5, median 1.83e-5;
- Corwin–Schultz: mean 2.18e-5. Against the measured spread over four 1,440-bar windows, median ratio 0.98 and correlation −0.77;
- Roll: undefined over the whole window. Defined in 3 of 4 windows, median ratio 1.35, correlation −0.90;
- Kyle, Amihud and VPIN are refused: Dukascopy volume counts quotes;
- timeline: PELT volatility 20 segments; BOCPD 8 changes, known a median 99 bars after they began; PELT drift one segment; the trend rules call most bars `range`.

So on five days of EURUSD minute bars, Corwin–Schultz got the level of the spread about right and Roll overstated it, and neither tracked how the spread changed from day to day (negative correlation over four windows).

**Replay** through the API, with an illustrative RSI fade (`rsi14 < 25` long, `> 75` short, stop and target 2 ATR, 30 bars). This rule was not pre-declared and is not a finding:

| | Value |
| --- | --- |
| Quotes | 358,169 from 118 raw objects, 0 invalid records; the rebuild matched all 7,053 bars |
| Time | 0.41 s for the first replay (quotes loaded); 0.06 s for each later one |
| Trades (latency 250 ms) | 65: 38 target, 26 stop, 1 time; mean R 0.153; 14 orders expired |
| Execution | median entry spread 2 points; median latency drift −0.5 points; median stop overshoot 0.65 points |
| Bar backtester on the same window | 72 trades, 57 matched by signal, median entry difference 0 points, 56 with the same exit; mean R 0.201 |
| Latency 0 ms; 1000 ms | 66 trades, mean R 0.217; 63 trades, mean R 0.196 |
| Frames for the hour of the first trade | 218 frames, 1,558 quotes, 2 events, 0.02 s |

**Costs** on the same window: spread median 2, mean 2.40, p90 3, p99 14 points. Absolute latency drift, median 0.5 points at 0, 100 and 250 ms and 1.0 at 500 and 1000 ms (p90 1.5, 2.0, 2.0, 2.5 and 3.0).

**Refusals:** costs on `binance_btcusdt_h1` → 400 `no_measured_spread`; a replay on it → 409 `not_tick_data`.

**Strategy DNA with measured costs: not run on real data.** No record in the real M22 store passes the M15 gate (none is `robust_under_stress`). The M9 robust findings exist only on the Binance BTC and ETH H1 datasets, which carry no spread column, and the verified Kyle record is on another dataset version in another store. The measured-cost and context paths are covered by tests on synthetic data (CHECKPOINTS CP-037).

## 16. Research focus, Kraken and the cross-source check (M27)

### Research focus: the target pair and timeframe

The owner chooses what THANOS researches: up to three **targets**, each one registered instrument and one timeframe, for example EURUSD H1. In the app, Quant Lab opens with a **Research target** picker. **Pair** offers the instruments of `GET /quant/focus/options`, and **Timeframe** offers only the timeframes some source serves for that pair, natively or by resampling a lower one. **Set target** sends `PUT /quant/focus` (`research:write`, audited). The table `quant_focus` keeps every change (Alembic `0012_quant_focus`; append-only, never updated).

A dataset **serves** a target when it is the target's instrument and its timeframe divides the target's. M1 data serves an H1 target: research resamples it. H4 data does not serve an H1 target.

What the focus changes:

| Request | No focus | Focus set |
| --- | --- | --- |
| Autonomous scan (`/intelligence/autonomous/scan`) and its schedules, empty `include` | refused `no_research_focus` (409) | one dataset per target: the target's own timeframe, else the highest stored timeframe that divides it, resampled to the target |
| Scan with `include` | as before M27 | allowed only inside the focus (`outside_research_focus`, 409) |
| Infinity cycle | as before | every researched dataset must serve the focus; `cross_sources` may name other instruments (context only) |
| Infinity programme (M25) | as before | the feed must serve the focus |
| AMQI programme | as before | named datasets must serve the focus; an empty list means the focus datasets (`no_focus_data` when none is stored) |
| Multi-market comparison | as before | at least one series must serve the focus; the others are context |

A scheduled scan reads the focus each time it fires. With no focus at that moment it waits, and queues nothing.

`POST /quant/focus/{symbol}/acquire` (`research:write`, audited) is for focus pairs only. It starts **data acquisition only, never research** (`research_started: false`):
- history from Dukascopy minutes when the archive has the pair, otherwise from the first source that serves the timeframe natively; the result says which timeframe research resamples to;
- with `follow`, a feed on a followable source (Kraken H1 for the pairs it lists).

### Kraken (second intraday source)

`KrakenProvider` reads `api.kraken.com/0/public/OHLC` without a key: M1, M5, M15, M30, H1, H4 and D1.

- It serves **only the most recent 720 bars** of each interval (H1: about 30 days). A range older than that is refused with the first bar Kraken still serves. No history is invented.
- The prices are **trades** on Kraken spot, not bid/ask, and carry no spread. Bars with no trade, and the current uncommitted bar, are not stored. The counts are reported.
- Kraken's `{"error": [...]}` bodies map to `invalid` (unknown pair), `rate_limited` (rate limit) or `failed` (service down). Pacing is 1.5 s.
- Mappings: EURUSD `ZEURZUSD`, GBPUSD `ZGBPZUSD`, USDCHF `USDCHF`, AUDUSD `AUDUSD`, USDCAD `ZUSDZCAD`. **USDJPY has no Kraken mapping.** On 2026-12-12, Kraken's `ZUSDZJPY` had no trade in 286 of 701 H1 bars and sat a median 96 bp from the ECB reference. **NZDUSD is not listed on Kraken.**

### ECB reference rates (check only)

`research/quant/reference.py` reads the ECB daily reference rates (`data-api.ecb.europa.eu`, SDMX CSV, no key). Each is one fixing per day at 14:15 Frankfurt time. USD pairs come from two EUR fixings and are labelled **derived from two ECB fixings; check only**. A fixing has no range, so nothing is stored as bars.

### Cross-source check

`POST /quant/crosscheck` (`research:read`, compute, heavy bucket, audited) compares 1–4 stored datasets of one instrument from **different sources**. It reads their research rows (before any active Infinity holdout), at their common timeframe:
- **pairs of sources:** common bars, bars present in only one source, |Δclose| median, p95 and max in bp and pips with the time of the max, the mean signed difference, and the return correlation. The verdict is `agree` when the median ≤ 5 bp and the correlation ≥ 0.8, `insufficient_overlap` below 30 common bars, otherwise `disagree` with the reasons;
- **against the ECB:** each fixing against the bar that contains 14:15 Frankfurt time. The verdict is `consistent` when the median difference ≤ 15 bp and ≥ 60 % of fixings lie inside the bar's range (± 5 bp).

No source is blended with, filled from or corrected by another. Dukascopy BID quotes and Kraken last trades differ by about half a spread by construction. ECB rates are cached for an hour.

### Android

The Quant Lab screen has:
- the **Research target** picker above every section, which also pre-fills the Acquire, Live and Find-a-source forms;
- in **Data**, per target: the sources that serve it (native or resampled, which prices, followable), **Acquire target** and **Cross-check**. Cross-check takes the newest stored version from each source.

Refusals (`no_research_focus`, `outside_research_focus`, `no_focus_data`) are shown with their code.

### Real run (2026-12-12, CHECKPOINTS CP-041)

- Focus set to EURUSD H1 and USDJPY H1. With no focus, the scan had been refused (`no_research_focus`).
- Kraken EURUSD H1: 718 bars. Against 21 ECB fixings: median 6.56 bp, max 27.5 bp, every fixing inside its bar's range → `consistent`. Kraken GBPUSD, USDCHF, AUDUSD and USDCAD were also consistent (median 4.7–7.9 bp); Kraken USDJPY was not (96 bp; 286 of 701 bars without a trade), so it is not mapped.
- The scan with the focus researched EURUSD H1 only, and reported USDJPY H1 as a target without data. GBPUSD was refused with `outside_research_focus`, both for the scan and for target acquisition, as was a cycle on EURUSD once the focus moved to USDJPY.
- Dukascopy answered slowly and with 503s. The 30-day target acquisitions first ended `partial` and were not registered; three `resume` passes completed both (43,200 M1 rows each).
- Dukascopy against Kraken, EURUSD H1: `agree` — 705 common bars, median 3.89 bp, p95 32.1 bp, return correlation 0.948. Dukascopy against the ECB: EURUSD median 6.29 bp, USDJPY 1.46 bp, both consistent.


## 17. THANOS Command test bench (Master Plan v1 WP2/WP3/WP5)

The test bench reuses the existing pipeline; it adds no second backtester. One request names an instrument, timeframe, window (`1y | 6m | 30d` or `{"from", "to"}`) and optionally a strategy reference:

- `{"spec": <Phase 08 rule>}` — validated by `research.discovery.strategy.validate`;
- `{"dna_id": "kr_..."}` — a Strategy DNA record with a survivor; its Phase 08 rule is loaded by `research.strategy(version)` from the discovery store;
- `{"idea_candidate_id": "kr_..."}` — an Idea Lab candidate formalized to a hypothesis that carries a Phase 08 spec; otherwise 409 `formalize_first`. The bench never invents a strategy.

Flow: source ranker (`research/quant/ranker.py`) -> `AcquisitionService` (partial acquisitions resume at most 3 times, then the test ends `data_partial` with no report) -> derived dataset/resample if needed -> quality view -> Phase 08 `run_backtest` -> canonical immutable report. A request with no strategy writes a **data report** (`kind = "data"`, `outcome = "data"`) with no PnL keys.

Routes: `POST /quant/tests` (202; requires a research focus), `GET /quant/tests`, `GET /quant/tests/{id}`, `GET /quant/tests/{id}/report`, `GET /quant/tests/{id}/trades?offset&limit`, `POST /quant/tests/{id}/reproduce`, `GET /quant/command/summary` (focus, stored counts `running/rejected/robust/reports`, newest reports). Workflow `quant.test` / task `quant.test.run` advances a test in the worker.

Report (`schema = thanos.test_report.v1`): request and strategy hashes, data section (sources, datasets, quality, lineage, raw hashes, single-source label, crosscheck when a second stored source exists), costs (measured / fixed assumption / unavailable), performance metrics (gross and net PnL, total commission, spread cost, average trade/win/loss, max drawdown duration, time in market, plus existing keys), Phase 13 risk replay `limit_hits` (report only), report-only bootstrap stress, chart series computed by the server, trades, and the verdict. The verdict is read from the Phase 13 ladder only: `HISTORICAL ONLY` unless a ladder record says paper eligible or above; `NOT LIVE` is always present. Reports are write-once in `quant_test_report`.

Metrics extension (WP3): `metrics(..., periods_per_year=None)` keeps the old default annualisation; new optional argument changes only annualised keys. Trade `spread_cost` is 0.0 when spread is unavailable and the report labels `spread: unavailable` instead of inventing a spread.

## 18. Command counts, graph and improve loop (WP6/WP7/WP8)

- Programmes require a focus: `POST /infinity/programs` answers 409 `no_research_focus` with `details.cta = set_focus` when no focus is set (deliberate change from M27 rule 5). `POST /infinity/focus-run` is one idempotent composite for all focus targets: source ranker (acquire-best, same engine as WP1), feed creation/scheduling from the existing feed service, and programme creation on the new feed. Repeated calls reuse the same acquisitions, feed and programme; it starts no research immediately (`research_started = false`).
- `test_report` is a knowledge kind. Each finished report writes one append-only record linked to a Strategy DNA or hypothesis parent when the reference has one; identical `deterministic_hash` is idempotent (no duplicate record). A rejected report is also mirrored into Phase 08 negative knowledge (`kind = test_bench`).
- `GET /infinity/graph?filter=robust|rejected|user|system&limit=…` (limit ≤ 300): deterministic order (nodes by `created_at`, `record_id`; edges by source/target/relation), nodes include `id/kind/label/verdict/origin`, edges carry `relation`, contradiction records are included with their edges. `robust` = completed test report or robust evidence grade; `rejected` = rejected outcome or grade; `user`/`system` by origin.
- `GET /infinity/improve/summary`: failures with reasons, negative knowledge, eligible parents (M15 `robust_under_stress` gate; honest empty list when none), open M16 proposals, and `mutation = {allowed, reason}` — allowed only with an eligible parent. It applies no patch and promotes nothing.
