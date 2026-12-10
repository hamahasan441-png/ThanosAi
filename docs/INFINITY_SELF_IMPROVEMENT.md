# THANOS Infinity M16: controlled self-improvement

M16 lets a person (or a service token) propose a change to the Infinity search code. The system checks the proposal, tests it in the Phase 07 Docker sandbox, and records a human decision.

**The system never changes its own source tree.** After approval it hands out a versioned forward patch and the reverse patch. A person applies the patch with `git apply` and can undo it with the reverse patch.

- **Directive text.** Section 6 of the directive was not received. M16 is built from its one-line definition in `INFINITY_MASTER_PLAN.md` ("Controlled self-improvement of code: proposals, sandbox, regression gate, human approval") and from the plan the user approved.
- **Session.** The user started M16 in the same session as M15, after being told that `AGENTS.md` advises a new session.

Code: `research/infinity/improve.py`, `backend/app/api/v1/improvements.py`, the workflow `infinity.improvement` (`backend/app/services/infinity_runtime.py`, `ai/workflows/adapters.py`). Tests: `backend/tests/test_infinity_m16.py`.

## What a proposal may touch

The allowlist is code (`improve.classify`), not configuration. Every rule below has a test.

| Path | Allowed operations |
| --- | --- |
| `research/infinity/<module>.py` (one level, lowercase name) | `create`, `replace` |
| a new `backend/tests/test_infinity_<name>.py` | `create` only |
| anything else | refused (`outside_allowlist`) |

### Refused by name (before the allowlist)

| Reason | Paths |
| --- | --- |
| `protected:security` | `backend/app/security/`, `SECURITY_POLICY.md`, `docs/SECURITY*` |
| `protected:permissions` | RBAC, route policy, enforcement, `ai/core/governance` |
| `protected:settings` | `backend/app/config/`, `.env*` |
| `protected:trading` | `research/trading/`, anything named `mt5` or `mql5`, `risk*`, `promotion*`, `broker*` |
| `protected:migrations` | `backend/migrations/` |
| `protected:ci` | `.github/`, Dockerfiles, Compose files |
| `protected:agent_rules` | `AGENTS.md` |
| `protected:sandbox` | `ai/engineering/` |

### Protected Infinity modules

| Module | Reason |
| --- | --- |
| `verification.py`, `controls.py`, `calibration.py`, `sign.py`, `reliability.py`, `temporal.py`, `sensitivity.py` | `m9_gate`: they decide what counts as evidence |
| `holdout.py` | `holdout_registry` |
| `strategy_dna.py`, `signal.py` | `trading_safety` |
| `agents.py` | `permissions` (agent governance) |
| `compute_jobs.py` | `resource_limits` |
| `improve.py` | `self_improvement_policy` |
| `__init__.py` | `package_boundary` |

### Tests and operations

- **Tests.** Existing tests are never modified or deleted (`existing_test_modified`). The M16 tests themselves are protected (`protected:self_improvement_tests`).
- **Operations.** There is no `delete` and no `move`. A `replace` must match its old text exactly once.
- **Limits.**
  - At most 10 operations.
  - At most 1 MB per file.
  - At most 200 KB of diff.
  - Paths that are absolute, contain `..`, or contain a backslash are refused.

## Static checks

Two sets of checks run, and both block a proposal.

- **Phase 07 `review()`:**
  - possible secrets;
  - protected paths;
  - `eval`, `exec` and shell calls;
  - unsafe deserialization;
  - skipped tests and assertions that cannot fail.
- **M16 construct ban** (an `ast` scan of each changed Python file):
  - **Banned imports:**
    - process control: `subprocess`, `os`, `pty`, `multiprocessing`, `signal`;
    - network: `socket`, `ssl`, `http`, `urllib`, `requests`, `httpx`, `aiohttp`, and so on;
    - native code and loading: `ctypes`, `importlib`;
    - deserialization: `pickle`, `marshal`;
    - code outside the research layer: the backend `app` package, the trading package, `ai.engineering`, `ai.core.governance`, `ai.providers`, and the holdout registry module.
  - **Banned calls:** `eval`, `exec`, `compile`, `__import__`, `open`, `globals`, `setattr`, `delattr`, `breakpoint`.
  - **Banned attributes:** `.environ`, `.getenv`, `.system`, `.popen`, and the dunder escapes.

Only constructs a proposal adds are counted. A construct already in the base file is not blamed on an unrelated edit.

These checks are rules. They are not a proof that the code is safe.

## Records (no migration)

Three new knowledge-store kinds are added; each is immutable and hash-verified.

- **`improvement_proposal`.** Contains:
  - author and author kind (`human` or `service`), title and motivation;
  - base commit, the operations, change records and paths;
  - violations and the static checks;
  - the unified diff and its SHA-256, and the reverse diff and its SHA-256.

  A refused proposal is recorded too, with every reason, and the API answers 400.
- **`improvement_evaluation`.** One record per sandbox gate. The parent edge is `tests`.
- **`improvement_decision`.** The decision record, with parent edge `validates`. It holds:
  - the decision, actor and reason;
  - the evaluation it relied on;
  - the version `m16-<proposal>-<diff hash prefix>`;
  - the forward and reverse patch hashes;
  - `applied_by_system: false`.

The state is derived, never stored. The states are:
- `proposed`;
- `refused`;
- `evaluated_passed`, `evaluated_failed`, `evaluated_blocked`, `evaluated_error`;
- `approved`;
- `rejected`.

## The regression gate

Workflow `infinity.improvement`, task `infinity.improvement.evaluate`. It has one step and is not retried, because each gate is its own record. The steps are:

1. **Check the runner.** If the sandbox runner is not available (no Docker CLI, no daemon, no image, or `THANOS_SANDBOX_RUNTIME=disabled`), the gate is recorded as `blocked` with `gate: not_run`, and the reason. **A blocked gate is never a pass, and approval is refused.**
2. **Prepare the workspace.** Clone the source checkout into a throwaway Phase 07 workspace and check out the base commit.
3. **Run on the base commit.** Every `backend/tests/test_infinity*.py` file, then the fixed-seed benchmark.
4. **Apply the patch.** Re-plan the stored operations, check that they reproduce the stored diff hash, and apply them in the workspace only.
5. **Run on the patched commit.** The same tests plus the new test files, the benchmark, and `ruff check` on the changed files.
6. **Compare.** The gate passes only when all of the following hold:
   - no test that passed on the base commit fails;
   - every new test passes;
   - ruff is clean;
   - the benchmark does not get worse.

   The benchmark gets worse when any of these happens:
   - a scenario that passed now fails or crashes;
   - a false-positive rate rises;
   - a power or integrity rate falls.
7. **Clean up.** The workspace is deleted. Nothing outside it is written.

### Execution

- **Isolation.** Every command runs in the Docker sandbox (`--network none`, `--cap-drop ALL`, a read-only root, uid 65534, CPU, memory and PID limits). See `CODING_SANDBOX.md`. There is no host fallback.
- **Image.** The image is `THANOS_IMPROVEMENT_SANDBOX_IMAGE` (default `thanos-sandbox-research:0.16`), built from `infrastructure/docker/sandbox-research.Dockerfile`. It holds the backend's own packages plus git; no new package is added to the project.
- **Benchmark.** Five scenarios of the M9 battery: `random_walk`, `white_noise`, `planted_feature`, `planted_te`, `time_shifted`, with 5 seeds, 3000 rows, 49 permutations and base seed 0. On the host it takes about 2 s and is reproducible (tested).
- **Reporting.** Test outcomes come from a pytest hook in `improve.py` (`-p research.infinity.improve`). It writes one JSON line per outcome. The gate parses the report as size-bounded JSON, never XML.

### What the gate does not prove

Patched code runs in the same process as the test reporter and the benchmark, so a hostile patch could falsify its own report. The gate is evidence for the reviewer. The control is a person reading the diff before approving.

## Decisions and patches

- **Approve.** Approval needs all of the following:
  - a proposal that was not refused;
  - a latest gate of `passed` on the same diff hash;
  - an approver who is not the proposer (`self_approval`, 403).
- **Permissions.** The route needs `engineering:approve`, which service tokens can never hold, so no agent can approve. It is an `admin` mutation, so an Idempotency-Key is required (428 without one).
- **Reject.** A rejection needs only a reason, and the proposer may withdraw their own proposal this way.
- **One decision.** A proposal takes one decision. A second one is refused (`proposal_decided`), and so is a new gate after the decision.
- **Patches.** `GET /infinity/improvements/{id}/patch?direction=forward|reverse` exists only after approval. With a configured source, the forward patch says whether it applies cleanly to the current HEAD. The check is `git apply --check`, which runs no project code.
- **Version and rollback.** The version is in the decision record. Rollback is the reverse patch, or `git apply -R`.

## API

| Route | Permission | Kind |
| --- | --- | --- |
| `GET /infinity/improvements` | research:read | read |
| `POST /infinity/improvements` | research:write | write |
| `GET /infinity/improvements/{proposal_id}` | research:read | read |
| `POST /infinity/improvements/{proposal_id}/evaluate` | engineering:run | compute, heavy |
| `POST /infinity/improvements/{proposal_id}/decision` | engineering:approve | admin |
| `GET /infinity/improvements/{proposal_id}/patch` | research:read | read (audited) |

The route policy now has 379 entries.

### Who may propose

- **People and service tokens.** A user or a service token may propose.
- **No agents.** A principal of any other kind (agent, worker, bridge) is refused (`proposer_not_allowed`). No model drafts proposals in M16. The agent proposer in the approved plan depended on a configured provider; it is not built, so that path does not exist (it is not a disabled stub).

### Configuration

- **`THANOS_IMPROVEMENT_SOURCE_PATH`.** An absolute path to a git checkout of this repository. The system only reads it. Unset means every proposal route answers 503 `improvements_not_configured`.
- **Sandbox runtime.** `THANOS_SANDBOX_RUNTIME` and the sandbox limits are shared with Phase 07.

## Android

The Research screen has a sixth tab, **Improvements**.

- **List.** The list shows each proposal with:
  - its state, author, base commit and files;
  - its refusal reasons;
  - its diff;
  - every gate, where a blocked gate reads "the sandbox did not run".
- **Actions.** The actions are:
  - **Run the sandbox gate**;
  - **Approve** and **Reject**. Both need a reason and a confirmation dialog. Approve is enabled only after a passed gate.
- **Nothing to apply.** There is no apply button. The success message says that nothing was applied.
- **Fixtures.** Captured unedited from the local enforced test backend. The gate there is blocked, because the container has no reachable Docker daemon.

## What was executed

- **Backend tests.** The tests in `backend/tests/test_infinity_m16.py` cover:
  - every refusal;
  - the construct ban;
  - a patch that breaks a test, a ruff failure and a benchmark regression;
  - a missing Docker daemon, the disabled runtime and a missing Docker CLI;
  - self-approval in the core and through the API with enforced authentication;
  - the reverse patch round trip with `git apply`;
  - the pytest hook on real test outcomes;
  - the benchmark.
- **ScriptedRunner.** The gate tests use a `ScriptedRunner` that executes nothing. It writes the report files a sandbox run would write, and decides the outcomes by reading the patched workspace.
- **Not run: the real Docker gate.** This container has a Docker CLI but no reachable daemon, so the gate recorded `docker_daemon_unreachable` and stayed blocked. The `thanos-sandbox-research:0.16` image was never built. **No proposal has passed a real sandbox gate**, and none has been approved or applied.

## Limits

- **Benchmark scope.** The benchmark is small (five scenarios, five seeds). It catches a regression, not a subtle loss of calibration; the full battery stays a separate M9 run.
- **Test scope.** The gate runs only the Infinity test files, not the whole suite.
- **Possible conflicts.** A patch is checked against its base commit. If HEAD has moved, the patch may not apply. `applies_to_head` reports this; it does not rebase.
