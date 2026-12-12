# THANOS Infinity on Android (M11, CP-023)

The Infinity command center is a nested navigation graph (`infinity`) inside the existing app. It uses:
- the existing Retrofit and OkHttp stack (`secureClientBuilder`: bearer token from the Keystore, an Idempotency-Key on every mutating call, no cookies);
- Hilt;
- Navigation Compose;
- Material 3.

It is research only. It has no trading, order, strategy-promotion or risk-setting control.

## Modules

| Module | Infinity code | Tests |
| --- | --- | --- |
| `:core:network` | `InfinityApi.kt`: Retrofit interface, DTOs, `ApiFailure` error parsing, number formatting | `InfinityApiTest` (10), decoding 11 trimmed real responses in `src/test/resources/infinity/` |
| `:domain` | `infinity/`: display models, vocabulary, form validation, `InfinityController` (state, loading, polling, actions), `InfinityRepository` interface | `InfinityControllerTest` (10), `InfinityFormsTest` (4) |
| `:data` | `infinity/`: DTO to display mapping, the 16-section finding builder, `InfinityRemoteRepository` | `InfinityMappingTest` (6), on the real fixtures |
| `:core:design` | `infinity/`: tokens (colour, type, spacing, shape, chart, motion), components, Canvas charts | through the UI tests |
| `:feature:infinity` (new) | Shell, six section screens, finding and verification pages | `InfinityScreensTest` (15, Compose UI on Robolectric) |
| `:app` | `InfinityViewModel` (hosts the controller), `InfinityNavigation.kt` (nested graph, lifecycle-aware polling), Hilt binding | `:app:assembleDebug` |

New dependencies are **test-only**: Robolectric 4.14.1 and Compose `ui-test-junit4`, plus `ui-test-manifest` as `debugImplementation`. No runtime library was added. Charts are drawn on Compose Canvas.

## Screens and routes

| Screen | Route | Backend data |
| --- | --- | --- |
| Overview | `infinity/overview` | `GET /infinity/status`, `/infinity/verifications?limit=200`, `/infinity/holdouts`, `/infinity/contradictions`, `/infinity/cycles?limit=20`, `/workflow-system`, `/workflow-runs?workflow_id=infinity.*`, `/identity/me` |
| Discovery: Launch, Cycles, Questions, Hypotheses | `infinity/discovery` | `GET /discovery/datasets` (accepted only), `POST /infinity/cycles`, `GET /infinity/cycles`, `/infinity/questions`, `/infinity/hypotheses?classification=` |
| Research: Cross-asset, Regime, Anomaly | `infinity/research` | hypotheses and cycle reports (`derived_features.clock`, `refused`) |
| Evidence: Verifications, Holdouts, Contradictions, Calibration, Methods | `infinity/evidence` | `GET /infinity/verifications?verdict=`, `/infinity/holdouts`, `/infinity/contradictions`, `/infinity/calibrations`, `/infinity/meta/performance` |
| Knowledge Graph | `infinity/graph` | `GET /infinity/search?q=`, `/infinity/records/{id}?depth=0..4` |
| Activity | `infinity/activity` | `GET /workflow-runs`, `/workflow-runs/{id}/steps`, `POST /workflow-runs/{id}/{pause,resume,cancel}` |
| Finding detail | `infinity/finding/{recordId}` | `GET /infinity/records/{id}?depth=2`, `/infinity/verifications?record_id=`, `/infinity/verifications/{run_id}`, `/infinity/contradictions`; `POST /infinity/verifications`, `POST /infinity/verifications/{report_id}/reproduce` |
| Verification run | `infinity/verification/{runId}` | `GET /infinity/verifications/{run_id}` (polled), run controls |

The bottom bar's second slot, formerly the pending "chat" placeholder, now opens Infinity. The `chat` route stays registered. Phones get a scrollable tab row; widths of 600 dp and more get a navigation rail and a content column capped at 1040 dp. `MainActivity` now calls `enableEdgeToEdge()`, and `FLAG_SECURE` is unchanged.

## State and reliability

- One `InfinityController` per nested graph, hosted by a Hilt ViewModel scoped to the `infinity` back-stack entry. State is an immutable `StateFlow<InfinityState>`.
- Each section loads independently, as a `Section(data, loading, problem, loadedAt)`:
  - a failed refresh keeps the last good data and shows a banner marked stale;
  - a response that arrives after the user moved to another record, filter or depth is discarded.
- Errors map to a typed problem: offline, signed out (401), forbidden (403), not found, invalid, conflict, rate limited, not configured (503), server, or client.
  - A 401 clears the stored token through the existing interceptor, and marks the identity signed out on every screen.
- **Actions** (start cycle, start verification, reproduce, pause, resume, cancel):
  - each is keyed in a `busy` set, so a second tap is ignored and the button is disabled;
  - no success text appears until the backend's response arrives;
  - a backend "same request this minute" answer says that nothing new started.
- **Polling:**
  - the verification page polls `GET /infinity/verifications/{run_id}`, and Activity polls the run list, both every 3 s, backing off to 30 s after errors;
  - polling stops at a terminal state or on 401, 403, 404 or 503;
  - it runs inside `repeatOnLifecycle(STARTED)`, so backgrounding the app or leaving the page cancels it;
  - no percentage is estimated: the backend reports step counts and stage statuses only.
- **Not persisted.** State is not saved across process death; the app reloads from the backend. Form fields and the selected sub-tab survive configuration changes through `rememberSaveable` and the ViewModel.

## Missing backend capabilities (shown as unavailable, not drawn)

- **Regime timeline.** No endpoint returns timestamped regime states, transition matrices or persistence. The Regime tab shows the condition each relation was tested under, and says the timeline is unavailable.
- **Anomaly events.** No endpoint lists individual anomalous bars. Only relations tested on anomaly features are shown.
- **Alignment detail.** Per-alignment overlap and missing-bar counts, and aligned price series, are not exposed. Shown instead: the cycle's clock check (aligned rows, correlation by lag, strongest lag, flagged) and the refused alignments.
- **Not exposed on Android by choice:**
  - holdout registration;
  - calibration start;
  - meta-research allocation;
  - holdout detail by id (the list already carries the same metadata).
- **Methods.** Method-performance rows show the reproduction-rate interval that the backend returns; nothing is inferred.

## Security review

- **Authentication.** Same token store (Android Keystore), same interceptor, same base-URL validation, same `FLAG_SECURE`. No new credential path. Tokens are not logged. Nothing about authentication is weakened.
- **Authorization.**
  - The UI reads `GET /identity/me` and disables start and control buttons when the role lacks `research:write` or `workflow:write`.
  - The backend still decides: unknown identity leaves the buttons enabled, and a 403 is shown as a problem.
  - There are no hidden administrative controls.
- **Holdouts.**
  - The DTOs have no field for bars or observations.
  - A test injects `bars` and `close` into a holdout response and checks that they are dropped.
  - The UI shows registration metadata, hashes, the budget and the access log.
  - Spending a configuration (a verification with a holdout id) needs a confirmation dialog.
  - Nothing on the page reads, registers, exports or bypasses a holdout; a UI test checks this.
- **Contradictions** are shown open. There is no resolve control, and a UI test checks this.
- **Run cancellation** needs confirmation. Pause and resume go through the Phase 10 run controls (route policy `workflow:write`) with the signed-in identity as the actor.
- **Trading.** No trading endpoint is referenced by any Infinity file, and no order, promotion or risk control exists.

## Accessibility and design

- **Tokens** live in `core/design/.../infinity/InfinityDesign.kt`. The palette is void and graphite backgrounds, with:
  - cyan and blue for information;
  - violet for advanced modules;
  - emerald only for evidence that passed verification (`Tone.Verified`);
  - amber for uncertainty;
  - red for failure.
- **Health is separate from validity.** Backend and workflow health chips use the health tone; a verdict never appears as a health state.
- **Charts.**
  - Every chart (interval, bars, share, budget, counts) has a content description listing its values.
  - The bar chart downsamples to 48 bars, and the description says so.
  - The graph canvas has a summary description, and the same nodes appear in a list below it.
- **Screen readers.**
  - Headings carry heading semantics.
  - Status chips are read as their text.
  - Form errors and the action message line are live regions.
- **Touch targets.** A UI test checks that every clickable element on Activity is at least 48 dp tall.
- **Type and motion.** Type uses Material scale, so system font scaling applies. Running-state pulses stop when the system animator scale is 0 (reduced motion).

## Performance

- Every list is a `LazyColumn` with stable keys.
- Charts are Canvas-drawn, with no bitmaps and at most 48 bars.
- The graph is capped by the backend at 200 nodes, and labels are dropped above 40 nodes.
- Overview fetches its seven sources in parallel, and an optional source that fails is reported in the notes.
- Not measured: no frame-timing or memory profiling was run, and nothing ran on a device or emulator.

## Tests (executed for CP-023)

`gradle :domain:test :core:network:test :data:test :feature:infinity:testDebugUnitTest :app:assembleDebug` gave BUILD SUCCESSFUL:

| Module | Tests | Failures |
| --- | --- | --- |
| `:domain` | 16 | 0 |
| `:core:network` | 61 | 0 |
| `:data` | 6 | 0 |
| `:feature:infinity` | 15 | 0 |

Not run:
- instrumented tests on a device or emulator, because none is available here;
- Android lint, which is not part of CI and was not run.

## M12: Idea Lab and Provider Intelligence (CP-024)

Two sections joined the shell, so the switcher now has eight: **Idea Lab** (`infinity/ideas`) and **Providers** (`infinity/providers`). They use the same secure client, Hilt and nested graph. A second graph-scoped ViewModel, `IdeaLabViewModel`, hosts the JVM-tested `IdeaLabController`. No dependency was added.

| Screen | Route | Backend data |
| --- | --- | --- |
| My ideas (origin and status filters) | `infinity/ideas`, tab 1 | `GET /infinity/ideas?origin=&status=` |
| New idea / Edit (new version) | `infinity/ideas`, tab 2; inline on the idea page | `POST /infinity/ideas`, `POST /infinity/ideas/{id}/versions` (only changed fields, against the loaded version) |
| AI suggestions | `infinity/ideas`, tab 3 | `POST /infinity/suggestions`, `GET /infinity/ideas?origin=ai_suggested` |
| Research proposals | `infinity/ideas`, tab 4 | `GET /infinity/proposals` |
| Agent council (22 roles, allowed and forbidden operations, Phase 14 policy version) | `infinity/ideas`, tab 5 | `GET /infinity/agents` |
| Hypothesis Studio: Idea, Studio, Council, History | `infinity/idea/{ideaId}` | `GET /infinity/ideas/{id}`, `POST …/decisions`, `…/interpretations`, `…/hypotheses`, `…/hypotheses/{cid}/formalize`, `…/proposals`, `…/reviews`; `GET /discovery/datasets` |
| Debate room | `infinity/idea/{ideaId}/review/{sessionId}` | `GET /infinity/ideas/{id}/reviews/{sid}` (polled while visible; backoff on errors; stops when every role reported, the run ended or access was refused) |
| Research proposal | `infinity/proposal/{proposalId}` | `GET /infinity/proposals/{id}`, `POST /infinity/proposals/{id}/decision` |
| Provider Intelligence | `infinity/providers` | `GET /ai/intelligence/providers`, `POST /ai/intelligence/route`, `…/discovery`, `…/probes` |

Rules the screens follow:
- **Nothing is claimed before the backend confirms it.** Saving, deciding, formalizing, proposing, approving and probing show a busy state, then the backend's answer. A second tap while a request is open sends nothing.
- **Confirmations.**
  - Approving a proposal needs a confirmation dialog ("Approve and start"); the request carries the proposal hash.
  - Rejecting or archiving an idea needs a confirmation.
  - A probe needs a confirmation, because the provider may bill it.
- **Clarifications.** The Studio shows the lab's open questions and refuses to formalize until each is answered: "nothing is assumed for you". Candidates that the engines cannot test say why.
- **Colours.**
  - No Idea Lab view uses emerald, because nothing here is verified evidence.
  - Amber marks uncertainty: AI-suggested origin, awaiting approval, configured but not live-tested.
  - Red marks failure.
- **No fake indicators.**
  - "Configured, not live-tested" is explicitly not an online indicator.
  - A probe made through a test double is labelled MOCKED.
  - A price is shown only with its source and date; otherwise "unknown (no sourced price)".
  - A proposal's provider cost is "unknown" unless sourced.
  - There is no benchmark score or ranking screen. The backend never ranks from one run, and no real run exists.
- **Accessibility.** Buttons and chips have 48 dp targets (tested), headings are marked, errors are live regions, and the provider switch has a content description.

### Tests (executed for CP-024)

`gradle --rerun-tasks :domain:test :core:network:test :data:test :feature:infinity:testDebugUnitTest :app:assembleDebug` gave `BUILD SUCCESSFUL in 1m 5s` and produced `app-debug.apk`.

| Module | Tests (all) | New in M12 | Failures |
| --- | --- | --- | --- |
| `:domain` | 32 | `IdeaLabControllerTest` 11, `IdeaLabFormsTest` 5 | 0 |
| `:core:network` | 70 | `IdeaLabApiTest` 9 (19 unedited backend responses) | 0 |
| `:data` | 12 | `IdeaLabMappingTest` 6 | 0 |
| `:feature:infinity` | 27 | `IdeaLabScreensTest` 12 | 0 |

Not run:
- instrumented tests or any run on a device or emulator, because none is available;
- Android lint;
- the app against a live backend or a real provider.

## M13: compute choice and compute panel (CP-025)

The Discovery section's launch tab gained an **Execution** choice and a **compute panel**. No route, dependency or module was added.

- **Execution.** "In the worker" (default) or "Isolated processes". Only when isolated does a "Parallel jobs (1–N)" field appear, where N is the backend's `max_parallel`. The form refuses parallelism above 1 without isolation ("More than one parallel job needs isolated processes.") and anything outside 1–32. The request sends `parallelism` and `isolation` to `POST /infinity/cycles`. When the backend reports that isolation is unavailable, an amber warning says so; the backend answers 503 if it is chosen anyway.
- **Compute panel** (`compute-panel`), from `GET /infinity/compute`, reloaded with the launch tab and after a cycle is accepted. It shows:
  - the measured host (CPUs, memory, container limits when present). Its "Measured by" line is the backend's own statement: "this API process (the worker host may differ)";
  - GPU: "Not supported", followed by the backend's note that GPUs are neither detected nor used. There is no GPU claim and no online indicator;
  - the isolation boundary text from the backend;
  - per-job limits, the pool, the caller's quota and usage;
  - the caller's recent cycles: the charge, the mode, and for isolated runs the jobs that succeeded, parallelism, CPU reported (with unreported jobs), peak memory, wall time and jobs skipped for time. An incomplete run is red, and each failure reads "question · method: status (error)".
- **Quota refusals** (429 `compute_quota_active` or `compute_quota_cpu`) are shown as "Rate limited" with the backend's detail, like other refused actions; the cycle is not retried. No test covers the 429 message on Android.

### Tests (executed for CP-025)

`gradle --offline --rerun-tasks :domain:test :core:network:test :data:test :feature:infinity:testDebugUnitTest :app:assembleDebug` gave `BUILD SUCCESSFUL in 46s` and produced `app-debug.apk`.

| Module | Tests (all) | New in M13 | Failures |
| --- | --- | --- | --- |
| `:domain` | 34 | `InfinityFormsTest.parallelJobsNeedIsolatedProcesses`, `InfinityControllerTest.anIsolatedParallelCycleSendsItsComputeChoiceAndRefreshesTheQuota` | 0 |
| `:core:network` | 71 | `InfinityApiTest.decodesComputeStatusFromTheBackend` (an unedited `GET /infinity/compute` response captured from a local backend after one isolated cycle) | 0 |
| `:data` | 13 | `InfinityMappingTest.computeStatusShowsMeasuredValuesAndNoGpuClaim` | 0 |
| `:feature:infinity` | 28 | `InfinityScreensTest.isolated_parallel_cycles_send_their_choice_and_compute_shows_failures_and_no_gpu_claim` | 0 |

Not run:
- instrumented tests or any run on a device or emulator, because none is available;
- Android lint;
- the app against a live backend.


## M14: model templates (CP-026)

No route, dependency or module was added. `InfinityApi` gained `GET infinity/templates`, and the cycle request gained an optional `templates` list. It is omitted when empty, so the backend then offers every template the data can test.

- **Discovery launch form.** The question kinds include `template`. Choosing it loads the catalogue once (it is static) and shows a **Model templates** picker. Only templates testable on stored bars are offered as chips. The others are listed as "`id`: not offered (reason)". The form repeats the backend's rules:
  - "Templates need the template question kind.";
  - "Each template at most once (9 at most).";
  - the backend still validates every id (422 for an unknown one).
- **Research section, tab "Model templates".**
  - Each catalogue entry (`template-<id>`) shows: model and discipline, reference, mapping, prediction, baseline, falsification, placebo, required data, whether M9 can verify it, and its limitations.
  - A template the stored data cannot test is drawn at 60% opacity with an amber "Not testable on stored data: reason".
  - Below the catalogue: the stored template hypotheses (kind `template`), sortable by cycle FDR q.
- **Finding page.** Section 4 lists the template, discipline, model, reference, prediction, falsification, the cycle's template status, primary p, whether it was the placebo, and every fitted parameter and statistic. A note explains that the data only refit coefficients and that the mapping is an analogy.
  - For a `model_test` record the page states that M9 does not verify it. Since M22 (CP-035) the M22 template verifier does: Verify is offered when the template result is statistically interesting, is not the placebo and is not a linear template, which is what the backend accepts (`templateVerifiable`). The backend still validates the request.
  - **M22 (CP-035).** For a GP-2 equation, section 4 lists the Pareto front, one fact per member ("Pareto c=3 (selected)": structure, validation and training loss, score, whether its constants were refined), the selection rule and the refinement. A bar chart shows the validation loss by complexity, with the selected member marked. The raw front is not repeated as one JSON fact.
  - **M22 template reports.** The verification page and finding section 10 show a "Template test" section (the four stages in the verifier's order, the template, the research result with its fixed parameters, the cycle's seed and null runs) instead of empty reliability and effect sections. The verdict `out_of_sample_supported` is drawn in the Info tone, never the Verified emerald. The Evidence list marks template rows ("M22 template verifier") and lists the template stages under the M9 ones.
- **Hypothesis kind.** A hypothesis whose specification names a template maps to kind `template` (previously it would have read as `equation`).

### Tests (executed for CP-026)

`gradle --offline --rerun-tasks :domain:test :core:network:test :data:test :feature:infinity:testDebugUnitTest :app:assembleDebug` gave `BUILD SUCCESSFUL in 36s` and produced `app-debug.apk`.

| Module | Tests (all) | New in M14 | Failures |
| --- | --- | --- | --- |
| `:domain` | 36 | `InfinityFormsTest.templatesNeedTheTemplateKindAndAreListedOnce`, `InfinityControllerTest.aTemplateCycleSendsTheChosenTemplatesAndTheCatalogueLoadsOnce` | 0 |
| `:core:network` | 72 | `InfinityApiTest.decodesTheTemplateCatalogueFromTheBackend` | 0 |
| `:data` | 15 | `InfinityMappingTest.templateCatalogueKeepsRefusalsAndTheM9Boundary`, `aModelTestFindingShowsItsTemplateAndCannotBeVerified` | 0 |
| `:feature:infinity` | 30 | `InfinityScreensTest.templates_tab_greys_out_untestable_templates_and_the_form_sends_the_chosen_ones`, `the_template_kind_offers_only_testable_templates` | 0 |

Fixtures in `core/network/src/test/resources/infinity/` are unedited responses from a local backend:
- `templates.json`: `GET /infinity/templates`.
- `record_model_test.json` and `hypotheses_template.json`: `GET /infinity/records/{id}` and `GET /infinity/hypotheses` after one template cycle on a synthetic self-exciting series. The Omori test in them came out `inconclusive`.

They were read with an authenticated observer token.

Not run:
- instrumented tests or any run on a device or emulator, because none is available;
- Android lint;
- the app against a live backend.

## M15: Strategy DNA (CP-027)

No route, dependency or module was added. `InfinityApi` gained `GET infinity/strategies` (optional `record_id`, `limit`) and `POST infinity/strategies` (`record_id`, optional `config`).

- **Finding page.** An `equation` finding shows a **Strategy DNA (M15)** panel with an "Invent strategies" button (`start-invent`). It needs `research:write`, and a second tap is ignored while the request is in flight. The panel states the M9 gate and that nothing is promoted, registered for Phase 13, evaluated on a holdout or traded from the app. The client does not check the gate itself. A refusal (400 `invention_refused`) is shown with the backend's reasons; the backend records it.
- **Research section, tab "Strategy DNA".** One panel per record, newest first, with:
  - outcome and scope;
  - a warning on synthetic data;
  - the DNA and finding ids, M9 verdict, dataset, trials, validated and survivor counts, assumed cost and grade;
  - each survivor's Phase 08 version and every reason;
  - "Open finding".

  The backend's "never" list is shown, and a missing Phase 08 store is stated. There is no promote, paper, register or live control.

### Tests (executed for CP-027)

`gradle --offline --rerun-tasks :domain:test :core:network:test :data:test :feature:infinity:testDebugUnitTest :app:assembleDebug` gave `BUILD SUCCESSFUL in 1m 22s` and produced `app-debug.apk`.

| Module | Tests (all) | New in M15 | Failures |
| --- | --- | --- | --- |
| `:domain` | 38 | `InfinityControllerTest.inventionStartsOnceThenReloadsRunsAndTheStrategyBook`, `aRefusedInventionShowsTheBackendReasonAndStartsNothing` | 0 |
| `:core:network` | 73 | `InfinityApiTest.decodesStrategyDnaRecordsTheGateAndTheRefusal` | 0 |
| `:data` | 16 | `InfinityMappingTest.theStrategyBookKeepsTheGateTheRefusalReasonAndTheSyntheticSeries` | 0 |
| `:feature:infinity` | 33 | `InfinityScreensTest.strategy_dna_tab_shows_reasons_synthetic_data_and_no_paper_or_live_control`, `invent_is_not_offered_on_an_information_relation`, `invent_on_an_equation_reports_the_backend_run` | 0 |

Fixtures in `core/network/src/test/resources/infinity/` are unedited responses from a local backend, captured after one synthetic planted-edge control (the two POSTs with a researcher token, the GET with an observer token):
- `strategy_refused.json`: the 400 refusal before M9.
- `strategy_started.json`: the 202 start.
- `strategies.json`: `GET /infinity/strategies?record_id=…`, with the survivor (36 trials, two survivors) and the earlier refusal.

Not run:
- instrumented tests or any run on a device or emulator, because none is available;
- Android lint;
- the app against a live backend.

## M16: Improvements (CP-028)

No route, dependency or module was added. `InfinityApi` gained `GET infinity/improvements`, `GET infinity/improvements/{id}`, `POST infinity/improvements/{id}/evaluate` and `POST infinity/improvements/{id}/decision` (with an Idempotency-Key). The app cannot create a proposal, and it has no apply control.

- **Research section, tab "Improvements".**
  - The list shows each proposal with its state, author, author kind, files and refusal reasons.
  - The page states the backend's "never" list, and warns when no source tree is configured or the sandbox runtime is not Docker (every gate would then be blocked).
- **Proposal page.**
  - The diff and the static checks.
  - Every gate, with tests, ruff and benchmark for base and patched. A blocked gate is labelled "(the sandbox did not run)".
  - A "Run the sandbox gate" button (`gate-`), which needs `engineering:run`; a second tap is ignored while the request is in flight.
- **Decision.**
  - Reject (`reject-`) is offered on an open proposal. Approve (`approve-`) is enabled only after a passed gate on the current diff, and otherwise the page says so. The backend also refuses approval by the proposer (403 `self_approval`); the app shows the backend's reason.
  - Both need a reason (`reason-`) and a confirmation dialog.
  - The success message says that nothing was applied, and gives the version and the patch route.

### Tests (executed for CP-028)

`gradle --offline --rerun-tasks :domain:test :core:network:test :data:test :feature:infinity:testDebugUnitTest :app:assembleDebug` gave `BUILD SUCCESSFUL in 1m 23s` (146 tasks executed) and produced `app-debug.apk`.

| Module | Tests (all) | New in M16 | Failures |
| --- | --- | --- | --- |
| `:domain` | 40 | `InfinityControllerTest.aBlockedGateOffersNoApprovalAndABlankReasonSendsNothing`, `aDecisionSaysNothingWasAppliedAndARefusalShowsTheBackendReason` | 0 |
| `:core:network` | 74 | `InfinityApiTest.decodesImprovementProposalsTheBlockedGateAndTheRefusals` | 0 |
| `:data` | 17 | `InfinityMappingTest.aBlockedGateIsShownAsBlockedAndOffersNoApproval` | 0 |
| `:feature:infinity` | 35 | `InfinityScreensTest.improvements_tab_shows_a_blocked_gate_as_not_run_and_offers_no_approval`, `approving_needs_a_reason_and_a_confirmation_and_applies_nothing` | 0 |

The fixtures in `core/network/src/test/resources/infinity/` are unedited responses from a local backend with enforced authentication and no Docker daemon:
- `improvements.json` and `improvement_detail.json`: the gate is `blocked`, `docker_daemon_unreachable`.
- `improvement_created.json` and `improvement_evaluate.json`.
- `improvement_refused.json`: 400 `proposal_refused`.
- `improvement_decision_refused.json`: 409 `gate_not_passed`.

Not run:
- any run on a device or emulator;
- Android lint;
- the app against a backend whose gate passed.

## M17: Live (CP-029)

- **Section.** `InfinitySection.Live` (route `infinity/live`), screen `LiveScreen.kt`, state in `ObservatoryController` (domain, JVM-tested), hosted by `ObservatoryViewModel`.
- **Network.**
  - `ObservatoryApi` (Retrofit) for the snapshot and the feed.
  - `ObservatoryStreamClient` for Server-Sent Events over the shared secure client: token, no cookies, a 45 s read timeout and no call timeout. A resume sends `Last-Event-ID`, and an HTTP refusal becomes `StreamRefused` with the backend's code.
  - `SseParser` is pure and unit-tested.
- **Data.** `ObservatoryRemoteRepository` runs the blocking read on the IO dispatcher. A watcher closes the socket when the caller is cancelled, and a cancellation is never reported as "offline".
- **Honesty rules.**
  - `live` only while a stream is open and a frame arrived in the last 45 s; otherwise `silent`, `connecting`, `offline` (with the retry and whether a poll succeeded), `stopped` or `not connected`.
  - Sources that are not configured or not permitted are named, not shown as empty.
  - `live trading disabled` is always visible.
  - Nothing on the screen acts on the backend.
- **Lifecycle.** The stream runs only while the screen is STARTED. The feed (at most 300 items) and the cursor survive leaving the screen. Backoff is 1 to 30 s, with one poll per failure.
- **Tests.**
  - `ObservatoryApiTest` (7) uses the captured stream, feed, snapshot and `bad_cursor` responses.
  - `ObservatoryControllerTest` (8), `ObservatoryMappingTest` (6) and `LiveScreenTest` (5, Robolectric).
- **Not run.** A device or emulator against a running backend; Android lint.

## M18: THANOS on the phone alone (CP-030)

- **Flavors.** `remote` is the previous app (API base URL for an emulator host). `embedded` (`ai.thanos.app.phone`, `-phone`) carries the backend and talks to `http://127.0.0.1:8765/api/v1/`. Its network config allows cleartext to `127.0.0.1` only. `MainActivity` wraps the app in `RuntimeGate`: a no-op in `remote`, the setup screen in `embedded`.
- **`:feature:embedded`** (no Python, JVM-testable):
  - `PythonBridge`, the JSON surface of `app.embedded.Bridge`. An unreadable reply decodes as `failed`.
  - `EmbeddedController`. Bridge calls run one at a time on the IO dispatcher. The app is `ready` only when the backend reports `running` and an owner exists. Passwords are wiped from their arrays, and a changed key restarts a running backend.
  - `ProviderKeyVault`. The six allowlisted settings, sealed at rest. The UI sees names only. A key that no longer opens is removed and named.
  - `EmbeddedSetupScreen`. Backend status and error, owner form, provider keys, and "Open THANOS".
- **`:embedded`** (Chaquopy):
  - `ChaquopyBridge` and `thanos_phone.py`;
  - `KeystoreSecretBox` (AES-256-GCM, alias `thanos_provider_keys`) and `PrefsSealedStore`;
  - `EmbeddedService`, a foreground service of type `specialUse` while the backend runs;
  - `EmbeddedRuntime`, one controller per process with data in `files/thanos`.
- **Tests:** `ProviderKeyVaultTest` (4), `EmbeddedControllerTest` (7) and `EmbeddedSetupScreenTest` (3, Robolectric). `:embedded` itself has no JVM tests: its classes are thin wrappers over Chaquopy, the Keystore and the service, which need a device. NOT RUN on a device.

## M25: Research programmes (CP-039)

`InfinityApi` gained `GET infinity/programs`, `GET infinity/programs/{id}`, `POST infinity/programs`, `POST infinity/programs/{id}/{pause|resume|stop}` and `POST infinity/programs/{id}/step`. No dependency was added.

- **Research section, tab "Programmes".**
  - An intro says what a round does, that cycles use the caller's compute quota, that the next round waits for a person to retire the holdout, and that nothing is promoted or traded.
  - A new-programme form: feed id, candidates per round (1–5), forward holdout rows (200–20,000) and rounds (1–50). Values outside those ranges are not sent. Kinds are the backend's single-feed defaults.
  - Each programme shows its status, phase in words, feed, rounds closed, kinds and per-round settings.
- **Programme page.** Each round shows the researched snapshot, the research end and holdout start in UTC, the holdout and its status, the candidates pre-registered before the later bars existed, and each verdict with its meaning, reasons and holdout read. Recent steps and the backend's limitations follow.
- **Controls.** Step now, Pause and Resume follow the programme's status; Stop needs a confirmation and is final. Every result message waits for the backend's answer.
- **Live.** Two lanes, Data (feed and dataset events) and Programmes (programme records and events). There is no price, regime or physics chart on the Live screen yet.

### Tests (executed for CP-039)

| Module | Tests (all) | New in M25 | Failures |
| --- | --- | --- | --- |
| `:domain` | 50 | `InfinityControllerTest.aProgrammeRequestIsCheckedFirstAndControlsWaitForTheBackend` | 0 |
| `:core:network` | 109 | `ProgramApiTest` (2) | 0 |
| `:data` | 31 | `ProgramMappingTest` (3, one on the observatory lanes) | 0 |
| `:feature:infinity` | 43 | `InfinityScreensTest.programmes_tab_shows_preregistered_candidates_verdicts_and_stop_needs_confirmation`, `a_programme_without_a_feed_id_cannot_be_submitted` | 0 |

The fixtures in `core/network/src/test/resources/infinity/m25/` are unedited responses from the CP-039 real-data run, with authentication disabled locally (so `owner` is the client address). The pause, resume, step and refusal responses were captured afterwards from the same store.

Not run: any run on a device or emulator.

## M26: Routes into Research (CP-040)

- Route `infinity/programs` opens the Research screen on its Programmes tab: `ResearchScreen(initialTab = ResearchProgrammesTab)`. The index is derived from the tab list, so it cannot drift from it.
- The home screen's "Market research" card links there, and to the Quant Lab sections Data, Physics, Liquidity, Regimes and Replay (`quant/{section}`; see `docs/QUANT_LAB.md` §10).
- Test: `ResearchLinkRouteTest` (`:app`). The Quant Lab market views are tested in `MarketViewTest` (`:core:network`) and `QuantLabScreensTest` (`:feature:command`, Robolectric).

Not run: any run on a device or emulator.
