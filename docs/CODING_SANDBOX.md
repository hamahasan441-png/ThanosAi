# Coding sandbox (Phase 07)

Code: `ai/engineering/sandbox.py`. Image: `infrastructure/docker/sandbox-python.Dockerfile`.

## Rule

Generated code runs only in a Docker container. If Docker or the image is unavailable, execution is `blocked`, test evidence is `not_run`, and the run ends `unverified`. A plain subprocess is never used and never called a sandbox.

## Container

Each command is one `docker run --rm` with:

| Flag | Purpose |
| --- | --- |
| `--network none` | no network |
| `--cap-drop ALL`, `--security-opt no-new-privileges` | no capabilities, no setuid escalation |
| `--read-only`, `--tmpfs /tmp:rw,size=512m` | read-only root; scratch in memory |
| `--user 65534:65534` | unprivileged uid |
| `--cpus`, `--memory`, `--memory-swap`, `--pids-limit` | resource limits from settings |
| `--volume <workspace>:/workspace:rw` | only the task workspace is mounted |
| `--label thanos.workspace=<id>` | used to list and kill containers on cancel |
| `--env HOME=/tmp`, `PYTHONDONTWRITEBYTECODE=1` | the only environment passed; no host secrets |

Not mounted: the Docker socket, the source checkout, the host home, credentials, or the workspace git directory.

## Host boundary after a run

Code in the container can write anything inside `/workspace`. The host therefore trusts nothing it finds there:

- The workspace git directory lives next to the mount (`ws-<id>.git`), not inside it. Every host git call passes `--git-dir` and `--work-tree`, so a `.git/config` planted in the workspace (filters, hooks, fsmonitor) is ignored. `test_sandbox_output_cannot_reach_host_git_or_checkpoint` plants a clean filter and checks that it never runs.
- A checkpoint stages only the paths in the reviewed change set. Files the container created are not committed and therefore never reach `apply_to_source`.
- Before the checkpoint, each reviewed file is compared with the reviewed content. If code in the container changed it, no checkpoint is made and the run ends `unverified`.
- Host reads of workspace files resolve every path component; a symlinked parent that leaves the workspace is refused.

Programs are allowlisted: `python`, `pytest`, `ruff`, `mypy`, `node`, `npm`, `npx`, `gradle`, `./gradlew`, `go`, `cargo`, `mvn`, `dotnet`, `make`. No shell is on the allowlist; build tools such as `make` and `npm` still run repository scripts, but only inside the container. `shell.exec` in the Phase 04 tool gateway stays `DENIED`. Pytest targets that start with `-` are refused.

A timeout kills the container. Output is capped at 20 KB per stream.

## Workspaces

- Base directory: `THANOS_ENGINEERING_WORKSPACE_ROOT` (default `<tmp>/thanos-engineering`), mode `0700`.
- Clone of committed HEAD, branch `thanos/<id>`. The git directory is moved out of the mount right after the clone. Tool caches (`__pycache__`, `.pytest_cache`, `node_modules`, ...) are excluded.
- `DELETE /engineering/workspaces/{id}` kills labelled containers and removes the work tree and its git directory.

## Image

```
docker build -f infrastructure/docker/sandbox-python.Dockerfile -t thanos-sandbox-python:0.7 .
```

It is `python:3.12-slim` plus `pytest==9.2.0` and `ruff==0.17.6`. The backend container in Compose has no Docker CLI and no socket, so inside Compose the sandbox reports `docker_not_found`. That is intended: mounting the host socket into the API container would give the API host root. Run the engine on a host that has Docker, or add a dedicated runner service in a later phase.

## Settings

| Variable | Default |
| --- | --- |
| `THANOS_SANDBOX_RUNTIME` | `docker` (`disabled` blocks all execution) |
| `THANOS_SANDBOX_IMAGE` | `thanos-sandbox-python:0.7` |
| `THANOS_SANDBOX_CPUS` | `1.0` |
| `THANOS_SANDBOX_MEMORY_MB` | `1024` |
| `THANOS_SANDBOX_PIDS` | `256` |
| `THANOS_SANDBOX_TIMEOUT_SECONDS` | `600` |

## Research image (M16)

The Infinity self-improvement gate (`docs/INFINITY_SELF_IMPROVEMENT.md`) uses the same `DockerRunner`, limits and workspace manager with a second image, `thanos-sandbox-research:0.16` (`infrastructure/docker/sandbox-research.Dockerfile`, set by `THANOS_IMPROVEMENT_SANDBOX_IMAGE`). It adds the backend's Python dependencies, pytest, ruff and hypothesis, because the container has no network. It runs as uid 65534. The image has not been built, and the gate has not run in Docker (no daemon in the build environment).

## Verified

`test_docker_sandbox_isolation_for_real` runs when a daemon and the image exist. In the Phase 07 session it ran and passed: uid 65534, no network, read-only root, writable workspace, and the planted bug failed for real.

## Not covered

- No seccomp or AppArmor profile beyond Docker defaults. No gVisor.
- No disk quota on the workspace mount.
- Gradle, npm, and Go builds need their dependencies inside the image; with no network, they fail unless dependencies are vendored. That failure is reported as a failed or blocked run, not hidden.
