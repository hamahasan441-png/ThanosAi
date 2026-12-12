package ai.thanos.app

import ai.thanos.core.design.infinity.InfinityTheme
import ai.thanos.domain.infinity.IdentityView
import ai.thanos.domain.infinity.InfinityController
import ai.thanos.domain.infinity.Section
import ai.thanos.domain.infinity.Target
import ai.thanos.feature.infinity.ActivityScreen
import ai.thanos.feature.infinity.DiscoveryScreen
import ai.thanos.feature.infinity.EvidenceScreen
import ai.thanos.feature.infinity.DebateScreen
import ai.thanos.feature.infinity.FindingScreen
import ai.thanos.feature.infinity.IdeaLabNav
import ai.thanos.feature.infinity.IdeaScreen
import ai.thanos.feature.infinity.IdeasScreen
import ai.thanos.feature.infinity.ProposalScreen
import ai.thanos.feature.infinity.ProvidersScreen
import ai.thanos.feature.infinity.GraphScreen
import ai.thanos.feature.infinity.InfinityNav
import ai.thanos.feature.infinity.InfinitySection
import ai.thanos.feature.infinity.LiveScreen
import ai.thanos.feature.infinity.rememberNowMs
import ai.thanos.feature.infinity.OverviewScreen
import ai.thanos.feature.infinity.ResearchProgrammesTab
import ai.thanos.feature.infinity.ResearchScreen
import ai.thanos.feature.infinity.VerificationScreen
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.hilt.navigation.compose.hiltViewModel
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.repeatOnLifecycle
import androidx.navigation.NavBackStackEntry
import androidx.navigation.NavController
import androidx.navigation.NavGraphBuilder
import androidx.navigation.compose.composable
import androidx.navigation.navigation
import android.net.Uri

const val InfinityGraphRoute = "infinity"
private const val FindingRoute = "infinity/finding/{recordId}"
private const val VerificationRoute = "infinity/verification/{runId}"
private const val IdeaRoute = "infinity/idea/{ideaId}"
private const val DebateRoute = "infinity/idea/{ideaId}/review/{sessionId}"
private const val ProposalRoute = "infinity/proposal/{proposalId}"
/** M26: the Research screen opened on its Programmes tab, e.g. from the home screen. */
const val ProgrammesRoute = "infinity/programs"

/** One ViewModel for the whole nested graph: scoped to the graph's back-stack entry. */
@Composable
private fun infinityViewModel(nav: NavController, entry: NavBackStackEntry): InfinityViewModel {
    val parent = remember(entry) { nav.getBackStackEntry(InfinityGraphRoute) }
    return hiltViewModel(parent)
}

private fun infinityNav(nav: NavController, controller: InfinityController) = InfinityNav(
    onSection = { s ->
        nav.navigate(s.route) {
            popUpTo(InfinitySection.Overview.route) { saveState = true }
            launchSingleTop = true
            restoreState = true
        }
    },
    onOpen = { t ->
        when (t) {
            is Target.Finding -> nav.navigate("infinity/finding/${Uri.encode(t.recordId)}")
            is Target.Cycle -> nav.navigate("infinity/finding/${Uri.encode(t.recordId)}")
            is Target.Verification -> nav.navigate("infinity/verification/${Uri.encode(t.runId)}")
            is Target.Holdout -> nav.navigate(InfinitySection.Evidence.route) { launchSingleTop = true }
            is Target.Run -> {
                controller.selectRun(t.runId)
                nav.navigate(InfinitySection.Activity.route) { launchSingleTop = true }
            }
            is Target.Graph -> {
                controller.openGraph(t.recordId)
                nav.navigate(InfinitySection.Graph.route) { launchSingleTop = true }
            }
        }
    },
    onBack = { nav.popBackStack() },
)

/**
 * Runs [block] only while the screen is at least STARTED; leaving the screen
 * or backgrounding the app cancels it. [key] restarts it, e.g. after an action.
 */
@Composable
private fun WhileVisible(vararg key: Any?, block: suspend () -> Unit) {
    val owner = LocalLifecycleOwner.current
    LaunchedEffect(owner, *key) { owner.repeatOnLifecycle(Lifecycle.State.STARTED) { block() } }
}

/** The Idea Lab ViewModel, scoped to the same graph entry; identity comes from the Infinity controller. */
@Composable
private fun IdeaLabPage(
    nav: NavController,
    entry: NavBackStackEntry,
    content: @Composable (IdeaLabViewModel, Section<IdentityView>, IdeaLabNav) -> Unit,
) {
    val parent = remember(entry) { nav.getBackStackEntry(InfinityGraphRoute) }
    val lab: IdeaLabViewModel = hiltViewModel(parent)
    val vm = infinityViewModel(nav, entry)
    val base = remember(nav, vm) { infinityNav(nav, vm.controller) }
    val labNav = remember(base) {
        IdeaLabNav(
            base = base,
            onIdea = { nav.navigate("infinity/idea/${Uri.encode(it)}") },
            onProposal = { nav.navigate("infinity/proposal/${Uri.encode(it)}") },
            onSession = { i, s -> nav.navigate("infinity/idea/${Uri.encode(i)}/review/${Uri.encode(s)}") },
        )
    }
    val infinity by vm.controller.state.collectAsStateWithLifecycle()
    LaunchedEffect(Unit) { vm.controller.loadIdentity() }
    InfinityTheme { content(lab, infinity.identity, labNav) }
}

@Composable
private fun InfinityPage(nav: NavController, entry: NavBackStackEntry, content: @Composable (InfinityViewModel, InfinityNav) -> Unit) {
    val vm = infinityViewModel(nav, entry)
    val navigation = remember(nav, vm) { infinityNav(nav, vm.controller) }
    InfinityTheme { content(vm, navigation) }
}

fun NavGraphBuilder.infinityGraph(nav: NavController) {
    navigation(startDestination = InfinitySection.Overview.route, route = InfinityGraphRoute) {
        composable(InfinitySection.Overview.route) { e ->
            InfinityPage(nav, e) { vm, n ->
                val state by vm.controller.state.collectAsStateWithLifecycle()
                OverviewScreen(state, vm.controller, n)
            }
        }
        composable(InfinitySection.Discovery.route) { e ->
            InfinityPage(nav, e) { vm, n ->
                val state by vm.controller.state.collectAsStateWithLifecycle()
                DiscoveryScreen(state, vm.controller, n)
            }
        }
        composable(InfinitySection.Research.route) { e ->
            InfinityPage(nav, e) { vm, n ->
                val state by vm.controller.state.collectAsStateWithLifecycle()
                ResearchScreen(state, vm.controller, n)
            }
        }
        composable(ProgrammesRoute) { e ->
            InfinityPage(nav, e) { vm, n ->
                val state by vm.controller.state.collectAsStateWithLifecycle()
                ResearchScreen(state, vm.controller, n, initialTab = ResearchProgrammesTab)
            }
        }
        composable(InfinitySection.Evidence.route) { e ->
            InfinityPage(nav, e) { vm, n ->
                val state by vm.controller.state.collectAsStateWithLifecycle()
                EvidenceScreen(state, vm.controller, n)
            }
        }
        composable(InfinitySection.Graph.route) { e ->
            InfinityPage(nav, e) { vm, n ->
                val state by vm.controller.state.collectAsStateWithLifecycle()
                GraphScreen(state, vm.controller, n)
            }
        }
        composable(InfinitySection.Activity.route) { e ->
            InfinityPage(nav, e) { vm, n ->
                val state by vm.controller.state.collectAsStateWithLifecycle()
                // Restart the watcher after each action message: a resumed run is active again.
                WhileVisible(state.message?.id) { vm.controller.watchRuns() }
                ActivityScreen(state, vm.controller, n)
            }
        }
        composable(InfinitySection.Live.route) { e ->
            val parent = remember(e) { nav.getBackStackEntry(InfinityGraphRoute) }
            val live: ObservatoryViewModel = hiltViewModel(parent)
            InfinityPage(nav, e) { vm, n ->
                val infinity by vm.controller.state.collectAsStateWithLifecycle()
                val state by live.controller.state.collectAsStateWithLifecycle()
                LaunchedEffect(Unit) { vm.controller.loadIdentity() }
                // The stream is open only while this screen is visible.
                WhileVisible { live.controller.watch() }
                LiveScreen(state, infinity.identity, live.controller, n, rememberNowMs())
            }
        }
        composable(InfinitySection.Ideas.route) { e ->
            IdeaLabPage(nav, e) { lab, identity, n ->
                val state by lab.controller.state.collectAsStateWithLifecycle()
                IdeasScreen(state, identity, lab.controller, n)
            }
        }
        composable(InfinitySection.Providers.route) { e ->
            IdeaLabPage(nav, e) { lab, identity, n ->
                val state by lab.controller.state.collectAsStateWithLifecycle()
                ProvidersScreen(state, identity, lab.controller, n.base)
            }
        }
        composable(IdeaRoute) { e ->
            val ideaId = e.arguments?.getString("ideaId").orEmpty()
            IdeaLabPage(nav, e) { lab, identity, n ->
                val state by lab.controller.state.collectAsStateWithLifecycle()
                IdeaScreen(ideaId, state, identity, lab.controller, n)
            }
        }
        composable(DebateRoute) { e ->
            val ideaId = e.arguments?.getString("ideaId").orEmpty()
            val sessionId = e.arguments?.getString("sessionId").orEmpty()
            IdeaLabPage(nav, e) { lab, identity, n ->
                val state by lab.controller.state.collectAsStateWithLifecycle()
                WhileVisible(sessionId, state.message?.id) { lab.controller.watchSession(ideaId, sessionId) }
                DebateScreen(ideaId, sessionId, state, identity, lab.controller, n)
            }
        }
        composable(ProposalRoute) { e ->
            val proposalId = e.arguments?.getString("proposalId").orEmpty()
            IdeaLabPage(nav, e) { lab, identity, n ->
                val state by lab.controller.state.collectAsStateWithLifecycle()
                ProposalScreen(proposalId, state, identity, lab.controller, n)
            }
        }
        composable(FindingRoute) { e ->
            val recordId = e.arguments?.getString("recordId").orEmpty()
            InfinityPage(nav, e) { vm, n ->
                val state by vm.controller.state.collectAsStateWithLifecycle()
                FindingScreen(recordId, state, vm.controller, n)
            }
        }
        composable(VerificationRoute) { e ->
            val runId = e.arguments?.getString("runId").orEmpty()
            InfinityPage(nav, e) { vm, n ->
                val state by vm.controller.state.collectAsStateWithLifecycle()
                WhileVisible(runId, state.message?.id) { vm.controller.watchVerification(runId) }
                VerificationScreen(runId, state, vm.controller, n)
            }
        }
    }
}
