# Architecture decisions

## ADR 001 — Monorepo

Decision: one repository for Android, backend, AI contracts, and docs.

Why: the modules share a registry and a security policy. Splitting now would fork that record.

Alternative: separate repos per module. Rejected until more than one team is deploying independently.

## ADR 002 — Environment variables, not dotenv loading

Decision: `Settings` reads `THANOS_*` from the process environment and does not open `.env`.

Why: a library that reads a file will also read whatever file is in the working directory, including on a developer laptop. Compose and shells can export variables. `.env.example` is documentation.

Alternative: pydantic-settings `env_file=".env"`. Rejected for Phase 01.

## ADR 003 — Live trading fails closed

Decision: `THANOS_LIVE_TRADING_ENABLED=true` raises during settings construction. The process does not start.

Why: risk limits and an independent checker do not exist. A confirmation phrase would look like an approval system. It would not be one.

Alternative: default false but allow true. Rejected until Phase 13's conditions exist.

## ADR 004 — Readiness is honest

Decision: database probe returns `not_configured`, `ok` only after `SELECT 1`, or `unavailable`. Startup does not connect.

Why: the spec forbids pretending a database is up. The API can still serve health in development.

Alternative: crash on boot without Postgres. Rejected for local contract tests and for a health check that must run before dependencies exist.

## ADR 005 — No provider SDK in Phase 01

Decision: protocols and an in-memory registry only.

Why: an SDK dependency without a tested call becomes a false integration. `CapabilityModelRouter` does not catch connection errors because it never connects.

Alternative: a client that returns a canned sentence. Rejected.

## ADR 006 — SSE later, not WebSocket, for tokens

Decision: the future completion stream is Server-Sent Events. Documented in `docs/API_CONTRACTS.md`. Not implemented.

Why: token streams are one-way. WebSockets can be added later for interactive agent events if a phase needs them.

## ADR 007 — Qdrant as the planned vector store

Decision: document Qdrant. Do not run it in Compose yet.

Why: PostgreSQL does not replace vector search for the memory module, and an unused Qdrant container would imply the feature exists.

Alternative: pgvector. Still possible later if operations want one database. The registry would have to change in the same commit.

## ADR 008 — JSON logs, no fake tracer

Decision: one JSON formatter with redaction. No OpenTelemetry SDK in our dependencies.

Why: a no-op tracer reports spans that go nowhere. FastAPI 0.115+ currently imports OpenTelemetry internally and warns. That warning is upstream. We do not configure an exporter.

## ADR 009 — Android modules

Decision: `domain`, `data`, and `core:network` are Kotlin JVM modules so they can be tested without an Android SDK. Design, dashboard, and app are Android modules. Hilt is wired only in `app`.

Why: the execution environment had a JDK and no SDK. The split is also the right dependency direction.

Alternative: a single-module app. Faster to compile, worse once features arrive. Rejected because the spec asked for a modular Gradle layout.

## ADR 010 — Retrofit with a URL allowlist

Decision: `RetrofitHealthApiFactory` rejects non-local HTTP and any userinfo.

Why: the debug base URL is `http://10.0.2.2:8000/api/v1/` for the emulator. A factory that accepts any HTTP URL would make that debug exception global.

## ADR 011 — No CORS

Decision: CORS middleware is not installed.

Why: the client is a native app, not a browser. `allow_origins=["*"]` would be an unsafe default for a future web client.

## ADR 012 — CI on GitHub Actions

Decision: five jobs, least privilege `contents: read`. Required rules, if added, must use the check names GitHub reports, not guesses, once the first run exists.

Why: the user asked for the checks that this foundation needs: tests, secret scan, Compose render, JVM tests, and an Android assemble.

## ADR 013 — No license chosen

Decision: do not add MIT or Apache by default.

Why: that is the owner's grant. A public repo without a license is restrictive, which is safer than assigning a license they did not pick.
