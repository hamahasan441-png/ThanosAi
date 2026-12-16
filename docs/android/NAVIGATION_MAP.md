# Navigation map

State after CP-057. The NavHost routes and testTags from earlier phases are kept.

## Global shell

- **Top bar (all screens):** THANOS mark, current screen title, Command access button (opens the global command sheet), Alerts button (shows any real shell alerts), More button (navigates to `more`).
- **Status row:** AI core badge (`ai-status`), connection chip (`shell-connection`) and freshness (`shell-freshness`), fed by `ShellStatus` from real `CommandHomeState`.
- **Compact (< 600 dp):** bottom `NavigationBar` with five tabs: Command (`home`), Data (`quant`), Lab (`lab`), Graph (`infinity/graph`), Improve (`improve`).
- **Expanded (>= 600 dp):** `NavigationRail` with the same five destinations and a top bar, no bottom bar.
- **Onboarding:** `CommandOnboardingOverlay` is shown at the root before the tab content when not yet dismissed.
- **Command access sheet:** opens from the top bar. It lists 17 real screens (`AppCommands`): Command Center, Quant Lab, Lab, Knowledge Galaxy, Improve, Market Intelligence, Trading Center, Security Center, Workflows, Agent Center, Memory Center, Research Center, Engineering, Idea Lab, Evidence, Settings, all screens. Free text goes to `POST /api/v1/ai/chat`; the sheet never trades, changes settings or runs shell commands.

## More sheet/screen

`more` lists registered destinations. Secondary routes remain in the NavHost: `models`, `cognition`, `coding`, `workflows`, `memory`, `files`, `amqi`, `system`, `settings`, `intelligence`, `trading`, `security`, `agents`, `research`, `dashboard`. Remote `settings` and the listed pending routes render `PendingScreen`.

## Infinity graph

`infinity` is a nested graph: `infinity/overview` (start), `infinity/discovery`, `infinity/research`, `infinity/evidence`, `infinity/graph`, `infinity/activity`, `infinity/finding/{recordId}`, `infinity/verification/{runId}`, plus `infinity/ideas`, `infinity/providers`, `infinity/idea/{ideaId}`, `infinity/idea/{ideaId}/review/{sessionId}`, `infinity/proposal/{proposalId}` and `infinity/programs`. `InfinityViewModel` and `IdeaLabViewModel` are scoped to the graph entry.

## Back stack and honesty rules

`saveState`/`restoreState` are used for primary routes. No route shows fabricated content, invented progress or a fake working AI state. Live trading remains hard-disabled on every route.
