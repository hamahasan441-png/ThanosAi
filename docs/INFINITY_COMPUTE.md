# THANOS Infinity compute universe (M13)

Section 8 of the Infinity directive asks for a compute universe: parallel jobs, quotas and isolation. The directive text of section 8 itself was not received; the master plan's one-line definition ("parallel jobs, quotas, isolation") is what M13 implements. This page says what exists, what it guarantees, and what it does not.

## What runs where

| Layer | Where | What it does |
| --- | --- | --- |
| Workflows across workers | Phase 10 (`ai/workflows`) | Unchanged. Several workers claim steps with leases; a cycle is one worker call. |
| Isolated jobs | `ai/compute/isolation.py`, `child.py` | One registered function in one child process, with limits. |
| Parallel jobs | `ai/compute/pool.py` | Several isolated jobs at once under a per-process slot and memory budget. |
| Quotas | `ai/compute/quota.py`, `InfinityRuntime.admit_cycle` | Admission per principal when a cycle is submitted. |
| Infinity use | `research/infinity/engine.py` (`CycleCompute`, `experiment`), `compute_jobs.py` | A cycle's experiments as isolated jobs. |

Only discovery cycles use the compute layer in M13. Verification, calibration and the Idea Lab are unchanged.

## Isolation

A job is a function that a module lists in `__compute_jobs__` and that is registered with `register_job`. Only modules under `research.` (and the diagnostic `ai.compute.probes`) can be registered. Nothing is imported from a request string, and the child checks the list again before it calls anything. Infinity registers one job, `infinity.experiment`: one (question, method) experiment with no store access.

The child process is `python -I` with a fixed bootstrap and:

- **Limits, set before anything else is imported:** address space (`memory_mb`), CPU seconds, no core files, 16 MB file size, 128 open files.
- **Environment:** only `PATH`, `LANG`, a private `HOME`/`TMPDIR` and BLAS thread caps (default 1 thread). No `THANOS_*` variable, API key or token is inherited. The working directory is a fresh temporary directory, removed afterwards.
- **Session:** its own session, so a wall-clock timeout kills the whole process group, including anything the job started.
- **Network:** socket connections made through Python's `socket` module raise `PermissionError`. This is defence in depth, not a boundary.
- **Result:** one pickle that the parent loads with an allowlist (safe builtins and NumPy array constructors, plus classes a job module lists in `__compute_result_types__`; Infinity lists none). Anything else is refused, so a child cannot make the parent run code. Results larger than `max_output_mb` are refused.

Each job ends in exactly one status: `ok`, `error`, `memory_limit`, `cpu_limit`, `timeout`, `output_too_large`, `result_refused`, `killed` or `skipped`. CPU seconds and peak memory are reported by the child itself (`getrusage`), so a killed child has none; the cycle report counts those jobs as `cpu_s_unreported_jobs`.

**This is resource containment of THANOS's own research code, not a sandbox for untrusted code.** There is no network namespace, cgroup, seccomp filter or separate user. Code that runs in the child can still open files the worker's user can read, and could call the operating system directly to reach the network.

## Parallel jobs

`ComputePool(max_parallel, memory_budget_mb)` admits a job only while a slot is free and the memory requested by running jobs plus this one fits the budget. One pool exists per worker process and configuration (`shared_pool`), so two cycles on two worker threads share it. A job asking for more memory than the whole budget is refused before anything starts. When a deadline is given, a job that cannot start in time is `skipped`, and a job that starts late gets only the remaining time as its wall limit. Results come back in submission order.

## Parallel discovery cycles

`POST /infinity/cycles` takes `isolation` (`none` or `process`) and `parallelism` (1 to `THANOS_INFINITY_COMPUTE_MAX_PARALLEL`). Parallelism above 1 needs `process`: threads in one process can neither be limited nor killed.

With `isolation=process` the cycle:

1. selects questions exactly as before;
2. runs every (question, method) experiment as an isolated job, in parallel;
3. merges the results in question order, then applies the same cycle-wide Benjamini–Hochberg family, negative controls, replication and records as a serial cycle.

Because the merge is ordered and every method is seeded, **a parallel cycle writes the same findings as a serial one**. The tests check this for the information, dynamics and derived (regime, anomaly) kinds. A synthetic run with the equation kind (sparse regression and GP) was also equal, but GP is time-bounded, so equality is not guaranteed there.

A failed job is never hidden:

- it is listed in the cycle report under `compute.failed` with its status and error, and the cycle is marked `incomplete`;
- it is not part of the multiple-testing family (it produced no test);
- a question whose jobs all failed gets no `research_question` record, so it stays unexplored and a later cycle asks it again.

The cycle report (`report` record and workflow output) carries `compute`: mode, parallelism, the resource request, jobs, successes, failures, skips, CPU reported, peak RSS, wall time and one line per job.

## Quotas

Admission happens when a cycle is submitted, both through `POST /infinity/cycles` and when an approved Idea Lab proposal starts a cycle:

- **Active cycles per principal:** `THANOS_INFINITY_MAX_ACTIVE_CYCLES` (default 4). Any cycle not in a terminal workflow state counts.
- **CPU seconds per principal in 24 hours:** `THANOS_INFINITY_CPU_SECONDS_PER_DAY` (default 36,000).

A cycle is charged its upper bound when admitted, because a killed child cannot report what it used, and nothing is refunded:

- in the worker: the cycle budget (`THANOS_INFINITY_CYCLE_SECONDS`);
- isolated: the smaller of (questions × 2 methods × per-job CPU seconds) and (parallelism × (cycle budget + 5 s)).

The ledger is the cycle executions themselves: their inputs carry `principal`, `charge_cpu_s` and an `admission` key. No table was added. Repeating an admitted request (same idempotency key) is not charged or refused again. A refusal is HTTP 429 with `compute_quota_active` or `compute_quota_cpu`, the current usage and the quota.

## Settings

| Variable | Default | Meaning |
| --- | --- | --- |
| `THANOS_INFINITY_COMPUTE_MAX_PARALLEL` | 4 | Child processes at once per worker process; also the highest `parallelism` accepted. |
| `THANOS_INFINITY_COMPUTE_MEMORY_BUDGET_MB` | 4096 | Memory that running jobs may request together, per worker process. |
| `THANOS_INFINITY_JOB_MEMORY_MB` | 1024 | Address-space limit of one job. |
| `THANOS_INFINITY_JOB_CPU_SECONDS` | 60 | CPU-second limit of one job; its wall limit is this or the cycle budget, whichever is larger, plus 5 s. |
| `THANOS_INFINITY_MAX_ACTIVE_CYCLES` | 4 | Active cycles per principal. |
| `THANOS_INFINITY_CPU_SECONDS_PER_DAY` | 36000 | CPU seconds charged per principal in 24 hours. |

## `GET /infinity/compute`

Authenticated, `research:read`, read-only. It returns:

- the host as measured by the API process: CPUs (affinity), memory, cgroup limits when present. GPU is reported as not supported, with `detected: null`. Nothing is guessed, and there is no online indicator;
- isolation availability and its boundary statement;
- pool and per-job limits and the cycle budget;
- the caller's quota, usage, and how their 20 most recent cycles ran.

The worker host may differ from the API host; the response says so.

## Measured on this branch

- **Tests:** `backend/tests/test_infinity_m13.py` (17 tests). Probes try to exceed memory, CPU and wall time, read secrets from the environment, open a socket, leave a grandchild running, return a hostile pickle (`os.system`), return too much data and crash. Each is stopped or refused. The pool, quotas, parallel-equals-serial, failed jobs that keep questions open, and the HTTP surface with authentication are also tested.
- **Real data (CP-025):** BTCUSDT H1 home with ETHUSDT H1 replication (Binance, the CP-021 versions). Each run used a fresh store in which the M9 holdout (2024-07-01 onwards) was registered first, so the cycle read only bars before 2024-07-01. With kinds information, dynamics and equation, `max_questions` 4 and seed 13, the cycle selected three information questions and one dynamics question.
  - The serial cycle took 25.9 s; the isolated cycle with 4 parallel jobs took 16.0 s.
  - The experiment phase took 13.6 s; the longest job (sparse regression) bounds it.
  - Both cycles wrote the same results: 73 candidates and the same classifications (41 statistically interesting, 35 reproduced on ETHUSDT, 25 rejected, 7 inconclusive).
  - 19.4 CPU seconds were reported over 4 jobs, with a 90.6 MB peak. No job failed.

  These are descriptive relations, not tradable signals. A first attempt at this run had used empty stores without the holdout; its numbers were discarded.

## Not built

- GPU scheduling, a cluster scheduler, or capacity-aware placement across workers. Each worker enforces its own pool; the queue does not know a worker's free memory.
- Kernel-level isolation (namespaces, cgroups, seccomp, a separate user).
- Measured CPU of killed children (the charge is the upper bound instead).
- Isolated or parallel verification and calibration stages.
