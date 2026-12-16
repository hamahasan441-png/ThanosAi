package ai.thanos.app

import ai.thanos.core.design.ThanosTheme
import ai.thanos.feature.command.AgentCenterScreen
import ai.thanos.feature.command.EngineeringCenterScreen
import ai.thanos.feature.command.MarketIntelligenceScreen
import ai.thanos.feature.command.MemoryCenterScreen
import ai.thanos.feature.command.PendingScreen
import ai.thanos.feature.command.WorkflowsActions
import ai.thanos.feature.command.WorkflowsScreen
import ai.thanos.feature.command.QuantLabScreen
import ai.thanos.feature.command.QuantWorkspaceActions
import ai.thanos.feature.command.TradingActions
import ai.thanos.feature.command.TradingCenterScreen
import ai.thanos.feature.command.ResearchCenterScreen
import ai.thanos.feature.command.SecurityActions
import ai.thanos.feature.command.SecurityCenterScreen
import ai.thanos.feature.dashboard.DashboardScreen
import ai.thanos.feature.infinity.InfinitySection
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import androidx.hilt.navigation.compose.hiltViewModel
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.navigation.NavGraph.Companion.findStartDestination
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.currentBackStackEntryAsState
import androidx.navigation.compose.rememberNavController
import androidx.navigation.NavType
import androidx.navigation.navArgument
import java.net.URLEncoder

/**
 * WP0: the THANOS Command bottom bar — five tabs. Each points at an existing
 * screen for now; later work packages fill Lab (the test bench), Graph and
 * Improve. Every old route stays registered and reachable from "More".
 */
internal data class CommandTab(val route: String, val label: String)

/** WP0: the app opens on the Command tab. */
internal const val StartDestination = "home"

internal val commandTabs = listOf(
    CommandTab("home", "Cmd"),
    CommandTab("quant", "Data"),
    CommandTab("lab", "Lab"),
    CommandTab(InfinitySection.Graph.route, "Graph"),
    CommandTab(InfinitySection.Research.route, "Improve"),
)

/**
 * WP0: the embedded flavour injects its own Settings UI (provider keys, data
 * export/import, backend status) here; the remote flavour leaves it null and the
 * Settings route shows a placeholder.
 */
val LocalEmbeddedSettings = staticCompositionLocalOf<(@Composable () -> Unit)?> { null }

internal fun isSelected(current: String, route: String) = when (route) {
    "home" -> current == "home"
    "quant" -> current == "quant" || current.startsWith("quant/")
    "lab" -> current == "lab"
    else -> current == route
}

@Composable
fun ResearchCenterRoute(viewModel: ResearchCenterViewModel = hiltViewModel()) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    ResearchCenterScreen(state)
}

@Composable
fun AgentCenterRoute(viewModel: AgentCenterViewModel = hiltViewModel()) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    AgentCenterScreen(
        state = state,
        onObjective = viewModel::onObjective,
        onSubmit = viewModel::submit,
    )
}

@Composable
fun EngineeringCenterRoute(viewModel: EngineeringCenterViewModel = hiltViewModel()) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    EngineeringCenterScreen(
        state = state,
        onSection = viewModel::onSection,
        onRequest = viewModel::onRequest,
        onSubmit = viewModel::submit,
        onDebugInput = viewModel::onDebugInput,
        onAnalyze = viewModel::analyze,
        onDecide = viewModel::decide,
        onRefresh = viewModel::refresh,
    )
}

@Composable
fun QuantLabRoute(
    onOpenIntelligence: () -> Unit = {},
    onOpenTrading: () -> Unit = {},
    section: String? = null,
    viewModel: QuantLabViewModel = hiltViewModel(),
) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    LaunchedEffect(section) { section?.let(viewModel::onSection) }
    QuantLabScreen(
        state = state,
        onSelect = viewModel::onSelect,
        onCreateDemo = viewModel::createDemo,
        onSpec = viewModel::onSpec,
        onBacktest = viewModel::backtest,
        onReplay = viewModel::onReplay,
        onStartCycle = viewModel::startCycle,
        onRefresh = viewModel::refresh,
        onOpenIntelligence = onOpenIntelligence,
        onOpenTrading = onOpenTrading,
        actions = QuantWorkspaceActions(
            onSection = viewModel::onSection,
            onInspect = viewModel::inspect,
            onForm = viewModel::onForm,
            onAcquire = viewModel::acquire,
            onAcquisition = viewModel::controlAcquisition,
            onFeedForm = viewModel::onFeedForm,
            onFollow = viewModel::follow,
            onFeed = viewModel::controlFeed,
            onFeedDetail = viewModel::openFeed,
            onResolveForm = viewModel::onResolveForm,
            onResolve = viewModel::resolve,
            onChoose = viewModel::choose,
            onKind = viewModel::onKind,
            onSpread = viewModel::onSpread,
            onCreateExperiment = viewModel::createExperiment,
            onRunExperiment = viewModel::runExperiment,
            onReport = viewModel::report,
            onToggleCompare = viewModel::toggleCompare,
            onCompare = viewModel::compare,
            onAmqiProgram = viewModel::startAmqiProgram,
            onAmqiCalibrate = viewModel::startAmqiCalibration,
            onAmqiControl = viewModel::controlAmqi,
            onAmqiRecord = viewModel::openAmqiRecord,
            onLiquidity = viewModel::liquidity,
            onRegimes = viewModel::regimes,
            onReplay = viewModel::replay,
            onReplayLatency = viewModel::replayLatency,
            onPlay = viewModel::play,
            onSpeed = viewModel::speed,
            onScrub = viewModel::scrub,
            onPage = viewModel::replayPage,
            onPhysics = viewModel::physics,
            onFocusPair = viewModel::onFocusPair,
            onFocusTimeframe = viewModel::onFocusTimeframe,
            onAddTarget = viewModel::addTarget,
            onRemoveTarget = viewModel::removeTarget,
            onAcquireTarget = viewModel::acquireTarget,
            onCrossCheck = viewModel::crossCheck,
        ),
    )
}

@Composable
fun WorkflowsRoute(viewModel: WorkflowsViewModel = hiltViewModel()) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    WorkflowsScreen(
        state = state,
        actions = WorkflowsActions(
            onRefresh = viewModel::refresh,
            onOperator = viewModel::onOperator,
            onExecute = viewModel::execute,
            onSelectRun = viewModel::selectRun,
            onRunAction = viewModel::runAction,
            onDecide = viewModel::decide,
        ),
    )
}

@Composable
fun TradingCenterRoute(viewModel: TradingCenterViewModel = hiltViewModel()) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    TradingCenterScreen(
        state = state,
        actions = TradingActions(
            onSection = viewModel::onSection,
            onRefresh = viewModel::refresh,
            onStrategy = viewModel::onStrategy,
            onPaper = viewModel::paper,
            onSimulateForm = viewModel::onSimulateForm,
            onSimulate = viewModel::simulate,
            onKillReason = viewModel::onKillReason,
            onKill = viewModel::kill,
        ),
    )
}

@Composable
fun SecurityCenterRoute(viewModel: SecurityCenterViewModel = hiltViewModel()) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    SecurityCenterScreen(
        state = state,
        actions = SecurityActions(
            onSection = viewModel::onSection,
            onRefresh = viewModel::refresh,
            onLoginForm = viewModel::onLoginForm,
            onLogin = viewModel::login,
            onLogout = viewModel::logout,
            onReason = viewModel::onReason,
            onAction = viewModel::act,
        ),
    )
}

@Composable
fun MarketIntelligenceRoute(viewModel: MarketIntelligenceViewModel = hiltViewModel()) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    MarketIntelligenceScreen(
        state = state,
        onTab = viewModel::onTab,
        onSelect = viewModel::onSelect,
        onDepth = viewModel::onDepth,
        onResearch = viewModel::research,
        onScan = viewModel::scan,
        onAutonomous = viewModel::autonomous,
        onJob = viewModel::job,
        onChart = viewModel::chart,
        onReplay = viewModel::onReplay,
        onKind = viewModel::onKind,
        onFinding = viewModel::onFinding,
        onReport = viewModel::report,
        onRefresh = viewModel::refresh,
    )
}

@Composable
fun MemoryCenterRoute(viewModel: MemoryCenterViewModel = hiltViewModel()) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    MemoryCenterScreen(state)
}

@Composable
fun DashboardRoute(onOpen: (String) -> Unit = {}, viewModel: DashboardViewModel = hiltViewModel()) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    DashboardScreen(state, onOpen = onOpen)
}

/** M26: the route a home-screen link opens; Quant Lab sections carry their name. */
fun researchLinkRoute(link: String): String = when (link) {
    "Programmes" -> ProgrammesRoute
    // Navigation decodes path arguments with Uri.decode, which keeps "+": spaces go as %20.
    else -> "quant/" + URLEncoder.encode(link, "UTF-8").replace("+", "%20")
}

/**
 * WP0: "More" lists every screen that is not a primary tab, so nothing built
 * before this work package becomes unreachable (plan D2: nothing is deleted).
 */
internal data class MoreEntry(val route: String, val label: String)

internal val moreEntries = listOf(
    MoreEntry("intelligence", "Market Intelligence"),
    MoreEntry("trading", "Trading"),
    MoreEntry("security", "Security Center"),
    MoreEntry("workflows", "Workflows"),
    MoreEntry("agents", "Agents"),
    MoreEntry("memory", "Memory"),
    MoreEntry("coding", "Engineering"),
    MoreEntry("research", "Research Center"),
    MoreEntry("amqi", "AMQI X"),
    MoreEntry(InfinitySection.Ideas.route, "Idea Lab"),
    MoreEntry(InfinitySection.Overview.route, "Infinity Overview"),
    MoreEntry(InfinitySection.Discovery.route, "Discovery"),
    MoreEntry(InfinitySection.Evidence.route, "Evidence"),
    MoreEntry(InfinitySection.Activity.route, "Activity"),
    MoreEntry(InfinitySection.Live.route, "Live"),
    MoreEntry(InfinitySection.Providers.route, "Providers"),
    MoreEntry("settings", "Settings"),
)

@Composable
private fun MoreScreen(onOpen: (String) -> Unit) {
    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Text("More", modifier = Modifier.testTag("more-title"))
        moreEntries.forEach { entry ->
            OutlinedButton(
                onClick = { onOpen(entry.route) },
                modifier = Modifier
                    .fillMaxWidth()
                    .testTag("more-${entry.route}"),
            ) { Text(entry.label) }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ThanosApp() {
    val navController = rememberNavController()
    val backStack by navController.currentBackStackEntryAsState()
    val current = backStack?.destination?.route ?: "home"
    val title = commandTabs.firstOrNull { isSelected(current, it.route) }?.label ?: "THANOS"

    ThanosTheme {
        Scaffold(
            topBar = {
                TopAppBar(
                    title = { Text(title) },
                    actions = {
                        TextButton(
                            onClick = { navController.navigate("more") { launchSingleTop = true } },
                            modifier = Modifier.testTag("more-action"),
                        ) { Text("More") }
                    },
                )
            },
            bottomBar = {
                NavigationBar {
                    commandTabs.forEach { tab ->
                        NavigationBarItem(
                            selected = isSelected(current, tab.route),
                            onClick = {
                                navController.navigate(tab.route) {
                                    popUpTo(navController.graph.findStartDestination().id) {
                                        saveState = true
                                    }
                                    launchSingleTop = true
                                    restoreState = true
                                }
                            },
                            label = { Text(tab.label) },
                            icon = {},
                            modifier = Modifier.testTag("tab-${tab.route}"),
                        )
                    }
                }
            },
        ) { padding ->
            NavHost(
                navController = navController,
                startDestination = StartDestination,
                modifier = Modifier.padding(padding),
            ) {
                composable("home") { DashboardRoute(onOpen = { navController.navigate(researchLinkRoute(it)) }) }
                composable("chat") { PendingScreen("chat") }
                infinityGraph(navController)
                composable("agents") { AgentCenterRoute() }
                composable("research") { ResearchCenterRoute() }
                composable("quant") {
                    QuantLabRoute(
                        onOpenIntelligence = { navController.navigate("intelligence") },
                        onOpenTrading = { navController.navigate("trading") },
                    )
                }
                composable(
                    "quant/{section}",
                    arguments = listOf(navArgument("section") { type = NavType.StringType }),
                ) { e ->
                    QuantLabRoute(
                        onOpenIntelligence = { navController.navigate("intelligence") },
                        onOpenTrading = { navController.navigate("trading") },
                        section = e.arguments?.getString("section"),
                    )
                }
                // WP0: the Lab tab opens the experiment workspace directly; WP2–WP4
                // turn it into the test bench. The section name is an existing
                // QuantLab section (core/network QuantSections).
                composable("lab") {
                    QuantLabRoute(
                        onOpenIntelligence = { navController.navigate("intelligence") },
                        onOpenTrading = { navController.navigate("trading") },
                        section = "Experiments",
                    )
                }
                composable("more") { MoreScreen(onOpen = { navController.navigate(it) { launchSingleTop = true } }) }
                composable("intelligence") { MarketIntelligenceRoute() }
                composable("trading") { TradingCenterRoute() }
                composable("models") { PendingScreen("models") }
                composable("cognition") { PendingScreen("cognition") }
                composable("coding") { EngineeringCenterRoute() }
                composable("workflows") { WorkflowsRoute() }
                composable("memory") { MemoryCenterRoute() }
                composable("files") { PendingScreen("files") }
                composable("amqi") { QuantLabRoute(section = "AMQI X") }
                composable("security") { SecurityCenterRoute() }
                composable("system") { PendingScreen("system") }
                // WP0: the embedded flavour injects provider keys, data export/import
                // and backend status here; remote shows a placeholder.
                composable("settings") { LocalEmbeddedSettings.current?.invoke() ?: PendingScreen("settings") }
            }
        }
    }
}
