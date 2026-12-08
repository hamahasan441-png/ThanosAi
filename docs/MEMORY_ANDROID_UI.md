# Memory Android UI

Route `memory` uses `MemoryCenterScreen`. It calls `GET /api/v1/memory/health` and, only when the store is configured, `GET /api/v1/memory?owner_id=local-operator`.

`local-operator` is not an authenticated user. A failure or `not_configured` is shown as an error. An empty list is shown as "No memories for this owner." No sample rows are compiled into the app.

`:app:assembleDebug` passed on `f9e5ad0` in GitHub Actions run 48117730565. That compile does not include a device test. RTL layout is the existing Compose direction; this screen does not add a new translation table.
