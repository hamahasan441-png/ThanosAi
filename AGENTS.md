# AGENTS.md

Instructions for Grok and any later coding agent working in this repository.

## Project purpose

THANOS AI is a long-lived platform: Android client, provider-independent model core, multi-agent orchestration, memory, web research, autonomous software work, tools, multimodal input, workflows, quantitative research, AMQI X, MT5 trading, security, observability, and evaluation.

Phase 01 built the foundation and the written architecture. It did not build those products. Read `docs/MODULE_REGISTRY.md` before claiming a module exists.

## Architecture principles

- Business logic does not import a specific model vendor.
- Live trading stays off until authorization, risk limits, and an independent check exist. The current build refuses to start if the flag is true.
- Research, paper trading, and live execution are separate.
- Do not fabricate market data, sentiment, or test results.
- A database that was not contacted is `not_configured`, never healthy.
- Self-modification of production code or security policy is forbidden without review, tests, a version, and a rollback.

## Technology choices

- Android: Kotlin, Jetpack Compose, Material 3, Navigation, Hilt, Retrofit, coroutines. Room and WorkManager are not added yet.
- Backend: Python, FastAPI, Pydantic Settings, SQLAlchemy, Alembic, PostgreSQL, Redis in Compose only.
- AI: Python protocols in `ai/`. No provider SDK is a dependency in Phase 01.
- Tests: pytest and ruff. Android JVM tests are Gradle when the SDK-free modules are built.
- Delivery: Docker Compose and GitHub Actions. No Kubernetes.

## Directory conventions

- `android/` client modules
- `backend/` HTTP API and migrations
- `ai/` contracts, registry, and router
- `research/amqi_x/` boundaries only
- `infrastructure/docker/` Compose
- `docs/` architecture
- `scripts/` repository checks
- Root Markdown files are the recovery set. Keep them current in the same change that alters behavior.

## Coding standards

- Small modules, typed interfaces, and explicit dependencies.
- No secret values in source, logs, or Android `BuildConfig`.
- Comments only for decisions that are not obvious.
- Do not add a package that only raises `NotImplementedError` and looks like a finished integration.
- Do not add empty feature folders for modules that are still design-only.

## Security rules

- Read `docs/SECURITY_POLICY.md`.
- Do not enable live orders, unrestricted shell tools, or unauthenticated production Redis.
- Do not print `THANOS_DATABASE_URL` or API keys.
- Do not weaken the settings validator to make a demo look alive.

## Testing requirements

- Run `ruff check backend ai scripts` and `cd backend && pytest -q` when backend or AI contracts change.
- Record the exact pytest line in `CHECKPOINTS.md`.
- Android compile and Compose config are required when those files change and the tools exist. If a tool is missing, write `NOT RUN` and why. Never write passed.

## File modification rules

- Inspect the file before replacing it.
- Do not delete an implementation because a different layout is more attractive.
- Do not commit `.env`, keystores, or local SDK paths.
- The original stub README is recorded in `docs/PROJECT_AUDIT.md`. Do not "restore" it over the real README.

## Documentation requirements

Update the registry status, `DEVELOPMENT_STATUS.md`, `CHANGELOG.md`, `DEVELOPMENT_JOURNAL.md`, and `NEXT_ACTIONS.md` when a module moves forward.

## Checkpoint requirements

Every completed phase adds a section to `CHECKPOINTS.md`: what changed, what was executed, the command output summary, and how to recover (revert the phase commit; do not invent a database rollback for a migration that was not applied).

## Instructions for future agents

1. Read this file, `PROJECT_MEMORY.md`, `NEXT_ACTIONS.md`, and `docs/MODULE_REGISTRY.md`.
2. Continue from the git tree. Do not recreate the repository.
3. Phase 02 starts only when the user sends `PROMPT 02/15 — ANDROID APPLICATION FOUNDATION`.
4. Do not start a later phase in the same session as the phase you were asked to finish.

## Destructive changes

Do not delete the repository, wipe databases, force-push `main`, or overwrite credential files. Ask before an operation that cannot be reversed with `git revert`.

## False completion

A design document is not an implementation. A scaffold is not verified. CI that has not finished is not green. If a check was not executed, say so in the report and in `KNOWN_ISSUES.md`.
