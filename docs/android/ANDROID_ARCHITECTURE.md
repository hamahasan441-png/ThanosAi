# Android architecture

Phase 02 keeps the Phase 01 modules and adds a command feature module.

## Modules

- `:app` — activity, Hilt application, navigation host.
- `:domain` — snapshot and UI state that refuse an unprobed health result.
- `:data` — `UnprobedStatusRepository`. Still does not call the network.
- `:core:network` — Retrofit health interface. Not invoked by the dashboard.
- `:core:design` — Material 3 theme with graphite/brass tokens and a light variant.
- `:feature:dashboard` — home content.
- `:feature:command` — pending screens for chat, agents, research, quant, and the other destinations.
- `:feature:infinity` — the THANOS Infinity command center (M11). It depends on `:domain` and `:core:design` only; `:app` hosts its controller in `InfinityViewModel` and registers the nested `infinity` graph. See `INFINITY_ANDROID.md`.

## Data flow

Screens collect state from a ViewModel. The only ViewModel in Phase 02 still emits an unprobed snapshot. Pending screens do not invent agent counts, model lists, or prices.

## What is not here

Room, DataStore, streaming, file analysis, and a live price feed. Those wait for a backend contract and a recorded test.
