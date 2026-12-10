# Navigation map

Primary destinations in the bottom bar: home, infinity, agents, research, quant, security. `chat` stays registered but is no longer in the bar.

`infinity` is a nested graph: `infinity/overview` (start), `infinity/discovery`, `infinity/research`, `infinity/evidence`, `infinity/graph`, `infinity/activity`, `infinity/finding/{recordId}`, `infinity/verification/{runId}`. One ViewModel is scoped to the graph entry.

Secondary routes exist in the NavHost and are reachable by navigation calls: models, cognition, coding, workflows, memory, files, amqi, system, settings.

Back stack uses `saveState` / `restoreState` for the primary routes. No route shows fabricated content.
