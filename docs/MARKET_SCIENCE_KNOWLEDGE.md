# Market science knowledge and reasoning (CP-056)

Date: 2026-12-16. App and backend version stay 0.33.0. No migration and no new dependency.
This increment answers the master-intelligence prompt sections 3, 4, 10 and 14, and adds the
metrics that section 6 asks for. The Phase 1 discovery record is in
`docs/MASTER_INTELLIGENCE_GAP_REPORT.md`.

Live trading stays hard-disabled. No endpoint, reasoning record or knowledge document can
place an order or enable execution.

## 1. Module map

| Area | Files | Purpose |
| --- | --- | --- |
| Catalogue | `research/knowledge/catalog.py` | Versioned nine-domain market-science catalogue |
| Documents | `research/knowledge/documents.py` | Append-only, versioned, source-aware knowledge base (JSON-lines file) |
| Fundamentals | `research/knowledge/fundamentals.py` | Point-in-time validation and availability gate for macro observations |
| Reasoning | `research/knowledge/reasoning.py` | Eleven-section structured reasoning record and observation-derived questions |
| Runtime | `backend/app/services/knowledge_runtime.py` | Builds the file-backed knowledge base from settings |
| API | `backend/app/api/v1/knowledge.py`, `reasoning.py` | `/api/v1/knowledge/*` and `/api/v1/reasoning/analyze` |
| Indicators | `research/discovery/features.py` | Added MACD, Bollinger Bands, ROC, OBV and session VWAP |
| Metrics | `research/discovery/backtest.py`, `research/quant/report.py` | Added annualised return, Calmar, consecutive wins and slippage cost |
| Tests | `backend/tests/test_knowledge_system.py` | 15 tests: catalogue, indicators, documents, fundamentals, reasoning, metrics, API, auth |

## 2. Catalogue

`GET /api/v1/knowledge/catalog` returns schema `thanos.market_science_catalog.v1`,
catalogue version `1.0`, 9 domains, 112 entries, the indicator correlation groups, the 13 data
source labels and the allowed epistemic statuses. `catalog_hash()` is a SHA-256 over the
canonical catalogue.

| Domain id | Name | Entries |
| --- | --- | --- |
| `market_structure` | Market structure | 12 |
| `price_action` | Price action | 10 |
| `liquidity_order_flow` | Liquidity and order flow | 11 |
| `technical_analysis` | Technical analysis | 12 |
| `quantitative_finance` | Quantitative finance and statistics | 19 |
| `fundamental_macro` | Fundamental and macroeconomic analysis | 14 |
| `behavioral_finance` | Behavioural finance | 9 |
| `market_microstructure` | Market microstructure | 12 |
| `risk_portfolio` | Risk management and portfolio theory | 13 |

Each entry has: `id`, `domain`, `name`, `summary`, `data_required` (subset of `DATA_SOURCES`),
`inferable_from_ohlcv` (bool), `epistemic_status` (`definition`, `method`, `assumption` or
`hypothesis`), `limitations`, `failure_conditions`, `implementation` (an existing module when
there is one, otherwise `null`; 57 entries name one, 55 are `null`) and `correlation_group`.

Honesty rules kept in the data and enforced by tests:

- Order-book depth, aggressive buying/selling, spread analysis, order-flow imbalance and
  slippage are `inferable_from_ohlcv=false` and name `order_book`, `ticks`, `quotes` or
  `execution` as required data. Ordinary candles never prove institutional order flow.
- Every `fundamental_macro` entry needs `fundamentals`, `macro_calendar`, `news` or another
  non-OHLCV source.
- Every `behavioral_finance` entry is `epistemic_status="hypothesis"`, never `definition`.
- Technical indicator entries carry a `correlation_group` (`trend`, `momentum`, `volatility`,
  `volume`). `independent_groups(indicators)` collapses indicators that share a group, so
  correlated indicators are not counted as independent evidence.
- Descriptions are method definitions and failure conditions. No entry contains a fabricated
  citation, market fact or performance claim.

Filters: `GET /knowledge/catalog?domain=&data_source=&status=`;
`GET /knowledge/catalog/{entry_id}` returns one entry, or 404 `unknown_entry`. An unknown
domain is 400 `invalid_request`.

## 3. Versioned knowledge base

Storage is one JSON-lines file. Set `THANOS_KNOWLEDGE_PATH` to the file path. Without it,
document routes answer 503 `knowledge_not_configured`; the catalogue, fundamentals gate and
reasoning engine still work because they are pure.

Input fields (`validate_document`): `doc_id` (lowercase `[a-z0-9._-]`, 3–80 chars), `title`,
`domain`, `kind`, `text`, `source`, `published_at`, `available_at`, and optional
`evidence_quality`, `evidence_quality_basis`, `market`, `timeframe`, `tags`, `claim`,
`relationships`, `supersedes`, `review_after`, `data_required`. Unknown fields are refused.

- `kind` is one of `fact`, `assumption`, `hypothesis`, `method`, `limitation`,
  `fundamental_observation`, `source_note`; facts, assumptions and hypotheses stay separate.
- `source` needs a name and a URL (`http`/`https`) or a citation. A document without a traceable
  source fails with 400 `source_required`.
- `available_at` must be `>= published_at` (else 400 `available_before_published`). The
  availability time decides when a document may be used; publication alone is not enough.
- `evidence_quality` is `high`, `moderate`, `low` or `unverified`. Any quality above
  `unverified` needs `evidence_quality_basis`. `fundamental_observation` needs `market`.
- `updates are new versions`: every append is a new line with `version` = previous version + 1,
  `appended_at`, `actor`, `previous_hash` and `record_hash`. Old lines are never changed or
  deleted. `verify()` recomputes the whole hash chain and raises `corrupt_log` (500) when a
  stored line was modified or removed.
- `supersedes` names an existing document that becomes outdated from the new document's
  `available_at`; the new document cannot become available before its target. An unknown
  target is 400 `unknown_superseded_document`.
- `claim` is `{subject, predicate, stance, value?}` with stance `supports|refutes|neutral`.
- `relationships` are `{type, target}` with type `contradicts|supports|revises|related_to|derived_from`.
- `review_after` is an epoch-seconds time; after it the document is reported as outdated
  (`review_after_passed`).
- `knowledge_path` is a local file with a single writer assumption. The hash chain detects
  tampering after the fact; it is not a multi-writer database or access control.

Reads are point-in-time: `get(doc_id, as_of)` and `query(as_of=...)` only see versions with
`available_at <= as_of`; the newest available version of a document wins. `history(doc_id)`
returns every stored version. `query` filters by `domain`, `kind`, `evidence_quality`, text
(`q`) and can hide superseded or outdated documents. Text search is deterministic token
scoring (title 3, tags/claim subject 2, text 1; ties by `doc_id`), not embeddings.

`contradictions(as_of, doc_id)` compares only active, non-superseded documents at `as_of`.
It reports:

- explicit `contradicts` relationships;
- claims with the same `subject` and `predicate`, compatible `market` and `timeframe`, and
  either opposite stances (`supports` vs `refutes`) or different numeric `value`s.

`outdated(as_of)` lists active documents that are superseded or past `review_after`, with the
reasons.

## 4. Fundamentals point-in-time gate

`validate_observation` requires `indicator`, `market`, `value`, `unit`, `period`,
`published_at`, `available_at` and `source` (name plus URL or citation); optional fields are
`id`, `value_type` (`actual`, `consensus`, `previous`, `revised`), `revision_of`, `notes`.
Unknown fields and non-finite values are refused.

The rule: a value is usable only when `available_at <= decision_time`. Publication before the
decision time is not enough, and a later revision never changes what was available earlier.

`point_in_time(observations, decision_time)` returns schema
`thanos.fundamentals_point_in_time.v1` with `available`, `excluded_not_yet_available`
(index, indicator, market, timestamps, reason) and `invalid` (index, code, error), plus
`counts`. Invalid records are never used and no value is filled in or derived from prices.
This module only gates supplied observations. It has no data feed and fetches nothing.

## 5. Structured reasoning engine

`POST /api/v1/reasoning/analyze` takes a JSON object with only these top-level fields:
`observation`, and optional `context`, `evidence`, `hypotheses`, `probability`, `as_of`.

Observation fields: `name`, `instrument`, `timeframe`, `time`, `known_at`, `series`
(`historical`, `live`, `synthetic`, `unknown`), `features`, `context`, `data_available`,
`data_missing`; optional `id`, `kind`, `direction`, `price`, `summary`, `invalidation`,
`strategy`, `previous`, `source`, `timeframes`. `known_at` may not be after
`time`; `data_available` only accepts catalogue data sources. The analysis cut is the minimum
of `as_of` (when given) and `observation.known_at`.

The response, schema `thanos.reasoning.v1`, has these 11 sections in this order:

1. `observation` — normalized observation, `series` label (`historical observation`,
   `live observation`, `synthetic observation (not market evidence)`, or unlabelled).
2. `context` — supplied context plus instrument, timeframe, series, available/missing data
   and the analysis cut.
3. `question` — the main question generated from the observation (e.g. `Why did the breakout
   fail?`) with `generated_from`.
4. `hypotheses` — supplied hypotheses plus untested candidates generated from the catalogue
   (each with `catalog_ref`), their status, `evidence_for`, `evidence_against`, invalidation.
5. `evidence` — evidence supporting the observation/hypotheses and usable at the cut.
6. `counter_evidence` — refuting evidence, shown separately and never hidden. When none was
   recorded the record says so: `no refuting evidence was recorded; this does not mean none
   exists`.
7. `causal_limitations` — built from what was actually available: association is not
   causation; order flow is not observable from OHLCV without quotes/ticks/order book; no
   macro causality without point-in-time fundamentals or calendar data; synthetic or
   unlabelled series are flagged; excluded look-ahead items are counted.
8. `probability` — `status="not_calibrated"` and `posterior=null` unless a `prior` and
   likelihood ratios with `value`, `source` and `known_at` are supplied. Then the posterior is
   a pure Bayes-factor product; a ratio known after the cut raises 400
   `future_calibration_evidence`. The engine never invents a confidence number.
9. `invalidation` — the observation's and hypotheses' invalidation conditions, with a prompt
   to define one when missing.
10. `decision` — one of `observe_only`, `hypothesis_open`, `hypothesis_supported`,
    `hypothesis_rejected`, `insufficient_evidence`, with reasons. `trading_instruction` is
    always `false`; `live_execution` is always `"refused"`. The text never says BUY, SELL or
    HOLD. A `supported` or `rejected` hypothesis needs a `validation_ref` (400
    `validation_ref_required`). `hypothesis_supported` also needs recorded supporting
    evidence linked to that hypothesis and refuses synthetic data; otherwise the decision
    drops to `hypothesis_open`.
11. `monitoring` — what to check next: the invalidation conditions, missing data to collect,
    regime re-check, live-feed freshness, and re-analysis after the next bar.

Additional keys: `autonomous_questions` (up to 15 questions from the prompt, each with the
observation-based `trigger`; quiet observations do not get volume, volatility, breakout or
timeframe questions), `excluded_lookahead_evidence`, `counter_evidence_note`,
`not_trading_advice: true`, `live_execution: "refused"`, `created_at`, `deterministic_hash`
(hash of everything except `created_at` and the hashes, so identical inputs replay) and
`reasoning_hash` (includes `created_at`).

Errors: 400 `invalid_input`, `invalid_observation`, `invalid_hypothesis`, `invalid_evidence`,
`invalid_probability`, `future_calibration_evidence`, `validation_ref_required`.

The engine is stateless: it stores nothing, does not look up `validation_ref` targets in a
store and does not certify statistical support by itself. The prompt's list of questions is
implemented in `questions_for(observation)`; each question is included only when its trigger
matches the observation.

## 6. Causal indicators added

`research/discovery/features.py` adds, all computed from bars up to index `i` only (tested by
prefix comparison):

| Function | Meaning |
| --- | --- |
| `macd(close, 12, 26, 9)` | MACD line, signal line, histogram |
| `bollinger(close, 20, 2.0)` | Middle (SMA 20), upper and lower bands |
| `roc(close, 10)` | Rate of change in percent |
| `obv(bars)` | Cumulative signed volume |
| `vwap(bars)` | Typical-price VWAP, reset at each UTC day boundary (needs volume) |

New `FEATURES` keys: `macd_hist`, `bb_width`, `bb_pctb`, `vwap_dev`, `obv_z20`, `roc10`.
Existing keys and behaviour are unchanged. The catalogue's technical-analysis entries now
point to these implementations.

## 7. Backtest metrics added

`research/discovery/backtest.py` adds, without changing existing keys:

- `slippage_cost` — slippage paid in account currency, tracked per trade on entry and on
  stop, gap-stop and time exits (`Trade.slippage_cost`). Target exits and the end-of-data
  close pay no slippage, as before.
- `gross_pnl` now equals `net_pnl + total_commission + spread_cost + slippage_cost` (it was
  the same before for runs without slippage).
- `max_consecutive_wins` (alongside the existing `max_consecutive_losses`).
- `annualized_return` — uses the existing annualisation periods per year and the equity
  length; the exponent is capped so very short samples stay finite. Treat it as meaningful
  only over long samples.
- `calmar` — `annualized_return / max_drawdown` (0 with no drawdown and no positive return).

`research/quant/report.py` includes `slippage_cost` in `costs` and each trade row. Report
hashes are computed from the report body, so a new run's hash covers these fields.

## 8. HTTP API and security

All routes are under `/api/v1`, authenticated, and listed in `backend/app/security/route_policy.py`
(matrix regenerated: 436 entries).

| Method and path | Policy permission / kind | Notes |
| --- | --- | --- |
| `GET /knowledge/catalog` | `research:read` / read | Filters `domain`, `data_source`, `status` |
| `GET /knowledge/catalog/{entry_id}` | `research:read` / read | 404 `unknown_entry` |
| `GET /knowledge/documents` | `research:read` / read | `as_of`, `domain`, `kind`, `evidence_quality`, `q`, `include_outdated`, `include_superseded`, `limit` (1–500); 503 without storage |
| `POST /knowledge/documents` | `research:write` / write, audit | Appends a version, returns the record and any contradictions; actor from the authenticated principal |
| `GET /knowledge/documents/{doc_id}` | `research:read` / read | `as_of`; 404 when not yet available |
| `GET /knowledge/documents/{doc_id}/history` | `research:read` / read | Every version, including future-available ones |
| `GET /knowledge/contradictions` | `research:read` / read | `as_of`, `doc_id` |
| `GET /knowledge/outdated` | `research:read` / read | `as_of` |
| `POST /knowledge/fundamentals/available` | `research:read` / compute, audit | Body exactly `{observations, decision_time}` |
| `POST /reasoning/analyze` | `research:read` / compute, audit | Stateless analysis |

Errors use the standard `{"error": {"code", "message"}}` body. No document route accepts
credentials, broker settings or execution requests.

## 9. What is not built (honest limits)

- No fundamental, macro, bond-yield, earnings, economic-calendar, news or positioning data
  feed. The project validates, gates, stores and explains supplied observations; it does not
  acquire them.
- No behavioural data model or measurement (sentiment, positioning, flows). Behavioural
  explanations are catalogue hypotheses only.
- No new order-book, tick or quote feed. Existing tick replay and microstructure code in
  `research/quant/` and `research/trading/` is unchanged.
- The knowledge base is file-backed with one writer; it is not wired into the AMQI X store,
  the Infinity learning memory or the Android app. Reasoning records are not persisted by
  this service.
- No new Android screens (AI Reasoning, Walk-Forward Lab, Learning Center, Risk Center,
  Experiment History, Data Sources and Health, Detailed Results) were built in this
  increment. Android was not compiled here (no SDK/Gradle/JDK).
- Walk-forward validation and autonomous learning were discovered to exist in earlier
  modules; this increment did not change them apart from the shared backtest metrics.
- Backtest metrics are available in the engine and the quant report; Android rendering of the
  new fields was not updated or viewed.

## 10. Verification

- `.work/venv/bin/python -m pytest -q tests/test_knowledge_system.py` → 15 passed.
- Focused suites (`test_phase08`, `test_master_plan_v1`, `test_phase13`, `test_phase14_api`,
  `test_release_guards`, `test_schema_integrity`, `test_repository_guards`, `test_config`,
  `test_infinity_m20`, `test_infinity_m25_api`, `test_infinity_m27`) → see CHECKPOINTS CP-056
  for the exact final numbers.
- `ruff check backend ai scripts research`, secret scan, module registry, Android structure,
  docs consistency and security matrix `--check` → results in CP-056.
- NOT RUN: Android Gradle/JVM/Robolectric tests and UI viewing, a real phone, Docker sandbox,
  PostgreSQL, Redis, MT5, live providers, CI.
