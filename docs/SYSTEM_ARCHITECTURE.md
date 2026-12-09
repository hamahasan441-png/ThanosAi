# System architecture

```mermaid
flowchart LR
  phone["Android app"]
  api["FastAPI /api/v1"]
  settings["Settings"]
  probe["Database probe"]
  pg["PostgreSQL"]
  redis["Redis"]
  router["Model router"]
  providers["Provider adapters absent"]
  logs["JSON stdout"]

  phone -. "no call in Phase 01" .-> api
  api --> settings
  api --> probe
  probe -. "only if URL set" .-> pg
  api -. "URL reserved" .-> redis
  router --> providers
  api --> logs
```

## Android

`MainActivity` hosts a Navigation graph with the route `dashboard`. Hilt provides `UnprobedStatusRepository`. The screen renders `DashboardUiState`. The status string is "Not checked" because `backendProbed` is false. `RetrofitHealthApiFactory` can build a client for a later phase and is not invoked by the ViewModel.

## Backend

`create_app` configures logging, stores settings on `app.state`, adds the request-id middleware, installs error handlers, and mounts the v1 router. It does not open Postgres.

`/health` is liveness of the process. `/ready` is allowed to be HTTP 200 when the database is intentionally absent, and the body says `not_configured`. HTTP 503 means a URL was set and `SELECT 1` failed.

## AI providers

Not connected. The router is a pure function of the registry. See `ai/routing/router.py`.

## Agents, databases, and external services

Agents are not a process. Redis is a Compose service for a future queue and is unused by Python. Qdrant, object storage, brokers, and search engines are not deployed. The diagram's dotted edges are the ones that must not be described as live.

## Security boundary (Phase 14)

The diagram above is the Phase 01 record. Since Phase 14, every request passes through the security layer before a handler runs:

```mermaid
flowchart LR
  phone["Android app<br/>Keystore token"]
  ea["MT5 EA<br/>signature v2"]
  mw["ASGI middleware<br/>size, headers, CORS, audit, idempotency"]
  enf["enforce dependency<br/>route policy, authn, RBAC/ABAC, rate limit"]
  h["Route handlers"]
  sec["Security store<br/>sec_* tables, audit chain"]
  gov["Agent registry<br/>governor"]
  tg["Trading governance"]
  eng["Agent and workflow engines"]
  rec["Recovery registry<br/>worker run_due"]
  bk["Encrypted backups"]

  phone --> mw
  ea --> mw
  mw --> enf --> h
  enf --> sec
  h --> eng
  eng -- "check() before each model call and claim" --> gov
  h -- "paper actions" --> tg
  gov --> sec
  tg --> sec
  rec --> sec
  rec --> bk
```

See `docs/PHASE14_SECURITY_ARCHITECTURE.md` for each step. Live trading has no node in this diagram because there is no order path.
