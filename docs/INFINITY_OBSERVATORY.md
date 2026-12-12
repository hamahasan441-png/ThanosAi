# THANOS Infinity M17: Live Cognition Observatory

M17 shows on Android, while it happens, what THANOS records: workflow work, agent activity, experiments, evidence and decisions. It is read-only. Nothing on the screen or behind the three routes starts, changes, approves or decides anything.

This milestone is not in the original master plan. The user asked for it after M16 merged ("ئەمەوێت ئەوی سانۆس ئەیکات بە لایڤ ببینرێت و چاودێری بکرێت": what THANOS does should be seen and monitored live). The user was told that `AGENTS.md` advises a new session for a new milestone. The decision to continue in the same session is the user's.

## What is shown, and where it comes from

Every item is a row that already exists in the database. The observatory adds no table, no migration and no dependency. It reads three sources:

| Source | Table | What becomes an item |
| --- | --- | --- |
| Workflow events | `wf_events` | each event (`workflow.created`, `workflow.failed`, `infinity.improvement.finished`, …) with its payload, redacted and withheld above 4 KB |
| Workflow transitions | `wf_transitions` | each state change of a run or a step, with its reason (redacted, at most 200 characters), attempt and worker |
| Knowledge records | `amqi_records` | each record's title, kind, grade, instrument, timeframe and series. **The payload is never sent**, so no holdout value or model output leaves through the feed |

Each item is placed in one of seven lanes by its kind or event type (`data` and `programs` since M25, CP-039):

| Lane | Record kinds | Event types |
| --- | --- | --- |
| `work` | none | workflow lifecycle and every event not listed below; all run and step transitions |
| `agents` | `agent_session`, `agent_contribution`, `debate_round`, `provider_execution`, `provider_evaluation` | `agent.*` |
| `experiments` | every other kind (method runs, cycles, templates, strategy DNA, improvement proposals and evaluations, …) | `infinity.cycle.*`, `infinity.strategy.*`, `infinity.improvement.*`, `quant.experiment.*`, `research.job.*`, `amqi.*` |
| `evidence` | equations, information relations, findings and rejected findings, hypotheses, verification reports and reproductions, validation evidence, contradictions, causal and cross-market results, calibration reports, holdout access, challenges | `infinity.verification.*`, `infinity.calibration.*` |
| `decisions` | `idea_decision`, `improvement_decision`, `research_proposal`, holdout registration and invalidation, `retirement_proposal` | `approval.*` |
| `data` | none | `quant.feed.*`, `quant.dataset.*` |
| `programs` | `research_program`, `program_event` | `infinity.program.*` |

`backend/app/services/observatory.py` holds the mapping (`record_lane`, `event_lane`). A test checks that every known record kind and every registered event type has a lane.

## Routes

All three are `GET`, need an authenticated principal with `research:read`, and are in the Phase 14 route policy (382 entries). Workflow items and worker state are included only when the caller also holds `workflow:read`. Otherwise the response names the source `not_permitted` instead of showing an empty list.

| Route | Purpose |
| --- | --- |
| `GET /api/v1/observatory/snapshot` | The state now: workers with heartbeat age and `alive` (an active worker whose heartbeat is at most 30 s old), runs by status, up to 20 active runs, knowledge written in the last hour by lane, `live_trading: "disabled"`, and the number of open streams. |
| `GET /api/v1/observatory/feed` | Items after a cursor, oldest first, at most 200 per page with `more`. Without a cursor it returns the newest `backfill` items and a cursor for each. `lanes` filters (an unknown lane is 400 `bad_lane`). |
| `GET /api/v1/observatory/stream` | The same items as Server-Sent Events. |

### The cursor

The cursor is base64url JSON with one position per source, `(timestamp, id)`. It is decoded strictly: anything the server did not issue is 400 `bad_cursor`. Each item carries the cursor that resumes exactly after it, and a test checks that resuming from every backfill item returns exactly the items after it.

Rows are read only up to `now − 2 s` (the settle window). A transaction that commits a row with a slightly earlier timestamp is therefore not skipped. Items appear about two seconds late, and the screen says so.

### The stream

Frames, in order:

1. `retry: 3000`;
2. `hello`, with the server time, the cursor, the sources, the lanes and the stream's maximum duration;
3. the backfill as `observation` frames, each with `id:` equal to its cursor;
4. a `snapshot`;
5. then a poll every second for new items, a snapshot every 10 s, and a `heartbeat` after 15 s without other frames;
6. `end` with `reason: "max_duration"` after `THANOS_OBSERVATORY_STREAM_SECONDS` (300 by default).

The client reconnects with `Last-Event-ID` and continues from that cursor, so nothing is lost or repeated across reconnects. A bounded stream keeps a proxy or a stale token from holding a connection open indefinitely.

Open streams are limited: `THANOS_OBSERVATORY_MAX_STREAMS` in total (16) and `THANOS_OBSERVATORY_STREAMS_PER_PRINCIPAL` (2). Beyond that the request is refused with 429 `stream_limit`. A slot is released when the stream ends, when the client disconnects, and after a stale timeout as a backstop. Responses are `cache-control: no-store` and `x-accel-buffering: no`.

## Android

The **Live** section of Infinity (`feature/infinity/LiveScreen.kt`).

- **Connection panel.** The `live` mark is shown only while the stream is open **and** a frame arrived in the last 45 s (`ObservatoryController.isLive`). Otherwise the panel shows one of: `connecting`; `silent` (open but quiet); `offline`, with the backend's problem, the retry number, the wait, and whether one feed request still succeeded; `stopped`, for signed out, not permitted or not configured, where retrying cannot help; or `not connected`. `live trading disabled` is always shown.
- **State panels.** Workers (alive or stale, with heartbeat age), active runs (tap opens the run in Activity), knowledge written in the last hour, and sources that are not configured or not permitted.
- **Feed.** Newest first, at most 300 items. Lane chips show counts and filter the feed; turning every lane off shows all lanes again rather than an empty feed that looks idle. Pause keeps new items aside and shows "Resume (N new)". A row with a run opens Activity; a record opens the knowledge graph.
- **Lifecycle.** The stream runs only while the screen is visible (`repeatOnLifecycle(STARTED)`). The feed and the cursor stay in the ViewModel, so returning resumes where the screen left off.
- **Failures.** Backoff is 1, 2, 4, 8, 16, then 30 s, with one feed and snapshot poll per failure so the screen still moves. Cancelling closes the socket.
- **Network.** The stream uses the shared secure OkHttp client (token, no cookies) with a 45 s read timeout, which is three heartbeat intervals. A silent connection therefore becomes an error rather than a stream that only looks alive.

## Tests

- **Backend.** `backend/tests/test_infinity_m17.py` (20 tests), including PostgreSQL 16. It covers:
  - cursor round trip and refusals;
  - lane coverage;
  - backfill then tail with no repeats, paging, and the settle window;
  - payloads never sent, and secrets redacted;
  - missing and withheld sources named;
  - worker liveness and active runs;
  - stream limits, the exact policy, 401 without a token, and `workflow:read` gating;
  - stream frames and `Last-Event-ID` resume, 429 and bad resume.
- **Android.**
  - `ObservatoryApiTest`: SSE parser, captured stream, feed and snapshot, client request headers, 429 refusal.
  - `ObservatoryControllerTest`: resume, backoff and poll, stop on forbidden, pause, dedupe, cap, lanes, liveness.
  - `ObservatoryMappingTest`: mapping, repository, error frame, and cancellation closing the socket.
  - `LiveScreenTest`: nothing live before a frame, silent is not live, sources and workers, lanes and pause, the retry banner.

  The fixtures in `core/network/src/test/resources/infinity/observatory_*` were captured unedited from the local backend. They come from one demo run, which the Phase 14 governance refused because its task has no declared policy, and three knowledge records.

## Not done

- **NOT RUN:**
  - the app on a device or emulator against a running backend;
  - the stream against a real worker under load;
  - many concurrent clients;
  - Android lint.
- **Polling, not database notifications.** The stream polls the database once a second per stream. With the default limit of 16 streams that is at most 16 small queries a second. PostgreSQL `LISTEN/NOTIFY` would remove the polling but needs a change to every writer.
- **The limits are per process.** The stream limits are kept in memory. With several API replicas, each has its own limits.
- **Not every action is visible.** Only what is recorded is shown. Model calls by the council appear as their records and events, not as token streams. Market data and orders are not in the feed: live market data (M19) is recorded by the quant feeds, whose workflow runs appear here as work, and live trading is disabled.
