"""THANOS compute universe (Infinity M13).

Bounded, isolated execution of registered compute jobs:

- ``resources``: what a job may use, and what this host measurably has;
- ``isolation``: one job in one child process with POSIX resource limits,
  a stripped environment, a private working directory and a hard kill;
- ``pool``: several jobs in parallel under a process-wide slot and memory
  budget, with results in submission order;
- ``quota``: admission rules per principal (active runs, CPU seconds a day).

Only functions a module lists in ``__compute_jobs__`` and registers here
can run. Nothing is imported from a request string. This is containment of
the project's own research code, not a sandbox for untrusted code: there is
no network namespace, cgroup or seccomp filter (see
``docs/INFINITY_COMPUTE.md``).
"""
