# Software Engineering Engine (Phase 07)

Code: `ai/engineering/`. API: `backend/app/api/v1/engineering.py`. Wiring: `backend/app/services/engineering_runtime.py`. Tests: `backend/tests/test_phase07.py`.

The engine reuses earlier phases. It adds no model gateway and no orchestrator:

| Need | Reused from |
| --- | --- |
| Model calls | Phase 04 `ModelCaller` → `GatewayCaller` → Phase 03 `complete_chat` and the strategy router |
| Memory | Phase 05 `MemoryEngine.search` / `add` |
| Repository metadata (license, archived, pushed_at) | Phase 06 `lookup_repo` |
| Untrusted text markers | Phase 03 `wrap_untrusted` |
| Tool registry entries | Phase 04 `ai/agents/tools.py` (`repo.read`, `code.patch`, `code.exec`, `git.apply_source`) |

## What exists

| Part | Module | State |
| --- | --- | --- |
| Project registry | `engine.py` | Only paths under `THANOS_ENGINEERING_ROOTS`. Identity comes from `git rev-parse --show-toplevel`. The id is a hash of that path. The remote URL is stored with credentials stripped. Unregistering never touches files. |
| Repository intelligence | `repository.py` | Languages, build systems, frameworks, test frameworks, CI, entry points, contracts, configuration, documentation. `.env` files are named, never read. |
| Code index | `code_index.py` | Python only, with the standard `ast` module. Symbols, imports, call names, FastAPI/Flask routes, SQLAlchemy/Pydantic models, test mapping, import cycles (Tarjan), structural duplicates, dead-code candidates, token search, impact, staleness against the files on disk and the commit. Other languages are counted and listed under `not_indexed_files`. |
| Planner | `workflows.py` | Deterministic. No model call. Fills every task field. |
| Workflows A–J | `workflows.py` | Configurable per request through `overrides`. A patch stage must be followed by test, review, and checkpoint. |
| 20 agents | `agents.py` | Roles with a router strategy, tools, input and output schema, limits, and memory access. `provider` is always `null`. |
| Code modification | `patches.py` | create, replace (old text must occur exactly once), delete (needs authorization), move. All operations are validated before any write. Writes roll back on error. Binary files and files over 1 MB are refused. |
| Sandbox | `sandbox.py` | See `CODING_SANDBOX.md`. |
| Testing | `testing.py` | Discovery (pytest, ruff, npm, Gradle, Go, Cargo), targeted Python test selection from the import graph, and Test Evidence Records. |
| Debugging | `debugging.py` | Parses Python tracebacks, pytest, Kotlin/Gradle, ruff, mypy, tsc, and dependency conflicts. Produces ranked hypotheses. |
| Review | `review.py` | Static rules. Critical findings block the checkpoint until an operator accepts them. |
| Dependencies | `dependencies.py` | Inventory of pyproject, requirements, package.json, Gradle catalog, go.mod, Cargo.toml. OSV advisory lookup. Assessment record. Never installs. |
| Git | `gitops.py` | Hooks, fsmonitor, ssh, ext protocol, credential helper, external diff, and textconv are disabled on every call. |

## A run

1. `POST /engineering/runs` plans and starts a background thread. At most two runs are active at once.
2. Workspace: `git clone --no-hardlinks` of the committed HEAD into a private directory, on branch `thanos/<id>`. Uncommitted edits in the source are not copied; the run records `source_dirty`.
3. Stages from the plan, in order. Each stage keeps a record with status, timestamps, and a summary.
4. A patch stage asks the stage agent for JSON operations through the gateway. The reply must be one JSON object; prose is rejected.
5. Test stage: targeted Python tests first, then the full suite, in the sandbox. If the sandbox is unavailable, every record says `not_run`.
6. Self-repair: at most two attempts. The failure is parsed, hypotheses are ranked, and `debugging_specialist` proposes operations. Repair stops on a repeated patch hash, a repeated failure signature, or the limit.
7. Review: static rules plus, when a model is configured, an independent `code_reviewer` call. A critical finding opens an `accept_critical` approval.
8. Checkpoint: a commit on the workspace branch, only when no test failed and no critical finding is open. The message says `NOT VERIFIED` when tests were not run.
9. Report: files changed, what was verified, what was not, review counts, repairs, the checkpoint, and rollback.
10. Memory: one `episodic` record per run and one `procedural` record after a successful repair. Both are `untested`, `trust=agent`, with `project_id` and `source_revision`.

### Statuses

`planned`, `running`, `waiting_approval`, `review_blocked`, `tests_failed`, `unverified`, `completed`, `failed`, `cancelled`, `blocked`.

- `completed` with a change means the tests ran in the sandbox and passed, and a checkpoint exists.
- `unverified` means a change exists and at least one test record is not `passed` (usually `not_run`).
- `blocked` means a model or provider is not configured. No change is written.

### Confirmed root cause

`debugging.py` emits only `unverified_hypothesis` and `probable_cause`. Nothing in this phase emits `confirmed_root_cause`: a repair that makes tests pass is recorded as a repair, and the procedural memory is still `untested`.

## Approvals

| Kind | Opened when | On approve | On reject |
| --- | --- | --- | --- |
| `proceed` | an `approval` stage in the workflow | the run continues | `cancelled` |
| `delete` | a patch deletes a file and the run did not set `allow_delete` | the same operations are applied | `blocked` |
| `accept_critical` | review found a critical issue | findings are marked accepted; the run continues | `review_blocked` |
| `apply_to_source` | `POST /runs/{id}/apply` on a checkpointed run | the diff is written to the source working tree | nothing written |
| `rollback_source` | `POST /runs/{id}/rollback` after an apply | the diff is reverse-applied | nothing written |

`apply_to_source` refuses a dirty source tree and a moved HEAD, and runs `git apply --check` first. It never commits, pushes, creates or deletes branches, or rewrites history. Approvals are not authenticated (see `KNOWN_ISSUES.md`).

## Decisions

- tree-sitter: evaluated, not installed. Python's `ast` covers the backend; Kotlin and other languages are counted and reported as not indexed. Adding tree-sitter grammars needs a pin, a license record, and a startup test. Its license was not verified in this session.
- OpenHands, SWE-agent, Aider: not installed. They bring their own model loop and agent runtime; Phase 07 forbids a second gateway or orchestrator.
- Docker via the CLI, not the Docker SDK: no new dependency, and the agent never receives the socket.
- No semantic embedding search over code. Search is token-based. Embeddings stay caller-supplied (Phase 05).

## Limits

| Limit | Value |
| --- | --- |
| Operations per change | 50 |
| File size for edits | 1 MB |
| Repair attempts | 2 |
| Active runs | 2 |
| Stored runs | 200 (oldest finished are evicted) |
| Files given to a model | 8, 12 KB each |
| Indexed files | 20,000 |
