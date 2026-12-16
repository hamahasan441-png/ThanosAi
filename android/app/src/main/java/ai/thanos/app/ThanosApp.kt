package ai.thanos.app

import ai.thanos.core.design.ThanosTheme
import ai.thanos.core.design.infinity.ActionTile
import ai.thanos.core.design.infinity.AiCoreBadge
import ai.thanos.core.design.infinity.CommandDimens
import ai.thanos.core.design.infinity.Infinity
import ai.thanos.core.design.infinity.ScreenHeader
import ai.thanos.core.design.infinity.StatusChip
import ai.thanos.core.design.infinity.ThanosGlyph
import ai.thanos.core.design.infinity.ThanosGlyphKind
import ai.thanos.core.design.infinity.deriveAiCoreState
import ai.thanos.feature.command.AgentCenterScreen
import ai.thanos.feature.command.CommandAccessSheet
import ai.thanos.feature.command.CommandHomeActions
import ai.thanos.feature.command.CommandHomeScreen
import ai.thanos.feature.command.CommandImproveActions
import ai.thanos.feature.command.CommandImproveScreen
import ai.thanos.feature.command.CommandLabActions
import ai.thanos.feature.command.CommandLabScreen
import ai.thanos.feature.command.CommandOnboardingOverlay
import ai.thanos.feature.command.EngineeringCenterScreen
import ai.thanos.feature.command.MarketIntelligenceScreen
import ai.thanos.feature.command.MemoryCenterScreen
import ai.thanos.feature.command.PendingScreen
import ai.thanos.feature.command.QuantLabScreen
import ai.thanos.feature.command.QuantWorkspaceActions
import ai.thanos.feature.command.ResearchCenterScreen
import ai.thanos.feature.command.ResultDetailScreen
import ai.thanos.feature.command.ResultShareCard
import ai.thanos.feature.command.SecurityActions
import ai.thanos.feature.command.SecurityCenterScreen
import ai.thanos.feature.command.TestReportUiView
import ai.thanos.feature.command.TradingActions
import ai.thanos.feature.command.TradingCenterScreen
import ai.thanos.feature.command.WorkflowsActions
import ai.thanos.feature.command.WorkflowsScreen
import ai.thanos.feature.dashboard.DashboardScreen
import ai.thanos.feature.infinity.InfinitySection
import android.content.Intent
import android.graphics.Bitmap
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationBarItemDefaults
import androidx.compose.material3.NavigationRail
import androidx.compose.material3.NavigationRailItem
import androidx.compose.material3.NavigationRailItemDefaults
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.graphics.ExperimentalGraphicsApi
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asAndroidBitmap
import androidx.compose.ui.graphics.layer.drawLayer
import androidx.compose.ui.graphics.rememberGraphicsLayer
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.core.content.FileProvider
import androidx.hilt.navigation.compose.hiltViewModel
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.navigation.NavGraph.Companion.findStartDestination
import androidx.navigation.NavType
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.currentBackStackEntryAsState
import androidx.navigation.compose.rememberNavController
import androidx.navigation.navArgument
import java.io.File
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
    CommandTab("improve", "Improve"),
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

@Composable
fun CommandHomeRoute(
    onMore: () -> Unit,
    onSettings: () -> Unit,
    onOpenReport: (String) -> Unit,
    onNavigate: (String) -> Unit = {},
    viewModel: CommandHomeViewModel = hiltViewModel(),
) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    CommandHomeScreen(
        state,
        CommandHomeActions(
            onRefresh = viewModel::refresh,
            onRun = viewModel::runFocus,
            onMore = onMore,
            onSettings = onSettings,
            onOpenModels = onMore,
            onSetFocus = onMore,
            onOpenReport = onOpenReport,
            onOpenQuant = { onNavigate("quant") },
            onOpenLab = { onNavigate("lab") },
            onOpenGraph = { onNavigate(InfinitySection.Graph.route) },
            onOpenImprove = { onNavigate("improve") },
            onOpenResearch = { onNavigate(InfinitySection.Research.route) },
        ),
    )
}

@OptIn(ExperimentalGraphicsApi::class)
@Composable
private fun ShareCardCapture(view: TestReportUiView, request: Boolean, onCaptured: (ImageBitmap) -> Unit) {
    val layer = rememberGraphicsLayer()
    Box(
        Modifier.drawWithContent {
            layer.record { this@drawWithContent.drawContent() }
            drawLayer(layer)
        },
    ) {
        ResultShareCard(view)
    }
    LaunchedEffect(request) {
        if (request) {
            withFrameNanos { }
            runCatching { layer.toImageBitmap() }.onSuccess(onCaptured)
        }
    }
}

private fun sharePng(context: android.content.Context, bitmap: ImageBitmap, hash: String) {
    val dir = File(context.cacheDir, "share").apply { mkdirs() }
    val name = "result-${hash.take(12).ifBlank { "card" }}.png"
    val file = File(dir, name)
    file.outputStream().use { out -> bitmap.asAndroidBitmap().compress(Bitmap.CompressFormat.PNG, 100, out) }
    val uri = FileProvider.getUriForFile(context, "${BuildConfig.APPLICATION_ID}.share", file)
    val send = Intent(Intent.ACTION_SEND).apply {
        type = "image/png"
        putExtra(Intent.EXTRA_STREAM, uri)
        addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
    }
    val chooser = Intent.createChooser(send, "Share result card").apply {
        addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
    }
    context.startActivity(chooser)
}

@Composable
fun CommandLabRoute(viewModel: CommandLabViewModel = hiltViewModel()) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    val context = LocalContext.current
    var shareRequest by remember { mutableStateOf<String?>(null) }
    val actions = remember(viewModel) {
        CommandLabActions(
            onForm = viewModel::onForm,
            onSubmit = viewModel::submit,
            onOpenTest = viewModel::openTest,
            onRefresh = viewModel::refresh,
            onReproduce = viewModel::reproduce,
            onBack = viewModel::closeReport,
            onShare = { v -> shareRequest = v.reportHash.ifBlank { v.testId } },
        )
    }
    val report = state.report
    if (report != null && state.selectedTestId != null) {
        ResultDetailScreen(
            report.view,
            actions,
            onShareCard = { v ->
                ShareCardCapture(
                    v,
                    request = shareRequest == v.reportHash.ifBlank { v.testId },
                    onCaptured = { bmp ->
                        shareRequest = null
                        runCatching { sharePng(context, bmp, v.reportHash) }
                    },
                )
            },
        )
    } else {
        CommandLabScreen(state, actions)
    }
}

@Composable
fun CommandImproveRoute(viewModel: CommandImproveViewModel = hiltViewModel()) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    CommandImproveScreen(
        state,
        CommandImproveActions(
            onProposalText = viewModel::onProposalText,
            onSubmitProposal = viewModel::submitProposal,
            onMutate = viewModel::mutate,
            onRefresh = viewModel::refresh,
        ),
    )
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
    MoreEntry("dashboard", "Dashboard"),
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
    MoreEntry(InfinitySection.Research.route, "Research"),
    MoreEntry("settings", "Settings"),
)

/** Full workspace title for the top bar; the bottom bar keeps the short tab labels. */
internal fun screenTitle(route: String): String = when {
    route == "home" -> "Command Center"
    route == "quant" || route.startsWith("quant/") -> "Quant Lab"
    route == "lab" -> "Lab"
    route == InfinitySection.Graph.route -> "Knowledge Galaxy"
    route == "improve" -> "Improve"
    route == "more" -> "All screens"
    route == "dashboard" -> "Dashboard"
    route == "intelligence" -> "Market Intelligence"
    route == "trading" -> "Trading Center (paper only)"
    route == "security" -> "Security Center"
    route == "workflows" -> "Workflows"
    route == "agents" -> "Agent Center"
    route == "memory" -> "Memory Center"
    route == "coding" -> "Engineering"
    route == "research" -> "Research Center"
    route == "amqi" -> "AMQI X"
    route == "settings" -> "Settings"
    route == "chat" -> "AI Chat"
    route == "models" -> "Model Center"
    route == "cognition" -> "Cognition Center"
    route == "files" -> "Multimodal Center"
    route == "system" -> "System Center"
    route == InfinitySection.Overview.route -> "Infinity Overview"
    route == InfinitySection.Discovery.route -> "Discovery"
    route == InfinitySection.Evidence.route -> "Evidence"
    route == InfinitySection.Activity.route -> "Activity"
    route == InfinitySection.Live.route -> "Live Observatory"
    route == InfinitySection.Providers.route -> "Providers"
    route == InfinitySection.Research.route || route == ProgrammesRoute -> "Research"
    route == InfinitySection.Ideas.route -> "Idea Lab"
    route.startsWith("infinity/") -> "Infinity"
    else -> "THANOS"
}

internal fun tabIcon(route: String): ThanosGlyphKind = when (route) {
    "home" -> ThanosGlyphKind.Command
    "quant" -> ThanosGlyphKind.Data
    "lab" -> ThanosGlyphKind.Lab
    InfinitySection.Graph.route -> ThanosGlyphKind.Graph
    else -> ThanosGlyphKind.Improve
}

internal fun routeIcon(route: String): ThanosGlyphKind = when {
    route == "dashboard" -> ThanosGlyphKind.Command
    route == "intelligence" -> ThanosGlyphKind.Search
    route == "trading" -> ThanosGlyphKind.Trading
    route == "security" -> ThanosGlyphKind.Shield
    route == "workflows" -> ThanosGlyphKind.Workflow
    route == "agents" -> ThanosGlyphKind.Agents
    route == "memory" -> ThanosGlyphKind.Memory
    route == "coding" -> ThanosGlyphKind.Engineering
    route == "research" -> ThanosGlyphKind.Research
    route == "amqi" -> ThanosGlyphKind.Data
    route == "settings" -> ThanosGlyphKind.Settings
    route == "more" -> ThanosGlyphKind.More
    route.startsWith("infinity/ideas") -> ThanosGlyphKind.Improve
    route.startsWith("infinity/") -> ThanosGlyphKind.Graph
    else -> ThanosGlyphKind.Command
}

@Composable
private fun MoreScreen(onOpen: (String) -> Unit) {
    val c = Infinity.colors
    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(c.background)
            .verticalScroll(rememberScrollState())
            .padding(CommandDimens.screen),
        verticalArrangement = Arrangement.spacedBy(CommandDimens.cardGap),
    ) {
        ScreenHeader(
            title = "More",
            eyebrow = "THANOS · ALL SCREENS",
            detail = "Every destination stays reachable. Nothing here is a placeholder action.",
            modifier = Modifier.testTag("more-title"),
        )
        moreEntries.forEach { entry ->
            ActionTile(
                title = entry.label,
                detail = screenTitle(entry.route),
                icon = routeIcon(entry.route),
                onClick = { onOpen(entry.route) },
                modifier = Modifier.testTag("more-${entry.route}"),
            )
        }
    }
}

@Composable
private fun ConnectionChip(shell: ShellSnapshot) {
    val c = Infinity.colors
    val (label, color) = when {
        shell.offline || shell.backend == "failed" -> "Offline" to c.red
        shell.backend == "starting" -> "Connecting" to c.amber
        shell.backend == "running" -> "Backend running" to c.emerald
        else -> "Backend ${shell.backend}" to c.neutral
    }
    StatusChip(label, color, modifier = Modifier.testTag("shell-connection"))
}

@Composable
private fun Freshness(shell: ShellSnapshot) {
    val at = shell.updatedAt ?: return
    val secs = ((System.currentTimeMillis() - at) / 1000).coerceAtLeast(0)
    Text(
        if (secs < 60) "Updated ${secs}s ago" else "Updated ${secs / 60} min ago",
        style = MaterialTheme.typography.labelSmall,
        color = Infinity.colors.textMuted,
        modifier = Modifier.testTag("shell-freshness"),
    )
}

@Composable
private fun ThanosTopBar(
    title: String,
    core: ai.thanos.core.design.infinity.AiCoreState,
    shell: ShellSnapshot,
    onCommand: () -> Unit,
    onAlerts: () -> Unit,
    onMore: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val c = Infinity.colors
    Column(
        modifier.fillMaxWidth().background(c.void).statusBarsPadding().padding(horizontal = 12.dp, vertical = 8.dp),
        verticalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            ThanosGlyph(ThanosGlyphKind.Command, tint = c.cyan, modifier = Modifier.size(22.dp))
            Column(Modifier.weight(1f)) {
                Text("THANOS", style = MaterialTheme.typography.labelSmall, color = c.cyan)
                Text(
                    title,
                    style = MaterialTheme.typography.titleMedium,
                    color = c.text,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.semantics { heading() },
                )
            }
            IconButton(onClick = onCommand, modifier = Modifier.size(Infinity.spacing.touch).testTag("command-access")) {
                ThanosGlyph(ThanosGlyphKind.Search, tint = c.text, contentDescription = "Command access")
            }
            IconButton(onClick = onAlerts, modifier = Modifier.size(Infinity.spacing.touch).testTag("alerts-action")) {
                val alert = shell.offline || shell.rateLimited || shell.message.isNotBlank()
                ThanosGlyph(ThanosGlyphKind.Bell, tint = if (alert) c.amber else c.text, contentDescription = "Alerts")
            }
            TextButton(onClick = onMore, modifier = Modifier.heightIn(min = Infinity.spacing.touch).testTag("more-action")) { Text("More") }
        }
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            AiCoreBadge(core, modifier = Modifier.testTag("ai-status"))
            ConnectionChip(shell)
            Spacer(Modifier.weight(1f))
            Freshness(shell)
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ThanosApp() {
    val navController = rememberNavController()
    val backStack by navController.currentBackStackEntryAsState()
    val current = backStack?.destination?.route ?: "home"
    val title = screenTitle(current)
    val context = LocalContext.current
    val prefs = remember(context) { context.getSharedPreferences("thanos_onboarding", android.content.Context.MODE_PRIVATE) }
    var onboardingStep by rememberSaveable { mutableIntStateOf(0) }
    var onboardingDone by rememberSaveable { mutableStateOf(prefs.getBoolean("done", false)) }
    val shell by ShellStatus.state.collectAsStateWithLifecycle()
    val core = deriveAiCoreState(shell.backend, shell.running, shell.offline, shell.rateLimited)
    var commandOpen by rememberSaveable { mutableStateOf(false) }
    var alertsOpen by rememberSaveable { mutableStateOf(false) }

    val navigate: (String) -> Unit = { route ->
        navController.navigate(route) {
            popUpTo(navController.graph.findStartDestination().id) { saveState = true }
            launchSingleTop = true
            restoreState = true
        }
    }
    val openTop: (String) -> Unit = { route ->
        navController.navigate(route) { launchSingleTop = true }
    }

    ThanosTheme {
        BoxWithConstraints(Modifier.fillMaxSize().background(Infinity.colors.background)) {
            val expanded = maxWidth >= 600.dp
            val content: @Composable () -> Unit = {
                NavHost(
                    navController = navController,
                    startDestination = StartDestination,
                    modifier = Modifier.fillMaxSize(),
                ) {
                    composable("home") {
                        CommandHomeRoute(
                            onMore = { openTop("more") },
                            onSettings = { openTop("settings") },
                            onOpenReport = { openTop("lab") },
                            onNavigate = { openTop(it) },
                        )
                    }
                    composable("dashboard") { DashboardRoute(onOpen = { navController.navigate(researchLinkRoute(it)) }) }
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
                    composable("lab") { CommandLabRoute() }
                    composable("improve") { CommandImproveRoute() }
                    composable("more") { MoreScreen(onOpen = { openTop(it) }) }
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
            if (expanded) {
                Row(Modifier.fillMaxSize()) {
                    NavigationRail(containerColor = Infinity.colors.void) {
                        commandTabs.forEach { tab ->
                            NavigationRailItem(
                                selected = isSelected(current, tab.route),
                                onClick = { navigate(tab.route) },
                                icon = { ThanosGlyph(tabIcon(tab.route), modifier = Modifier.size(22.dp)) },
                                label = { Text(tab.label, style = MaterialTheme.typography.labelSmall) },
                                colors = NavigationRailItemDefaults.colors(
                                    selectedIconColor = Infinity.colors.cyan,
                                    selectedTextColor = Infinity.colors.cyan,
                                    indicatorColor = Infinity.colors.cyan.copy(alpha = 0.16f),
                                    unselectedIconColor = Infinity.colors.textMuted,
                                    unselectedTextColor = Infinity.colors.textMuted,
                                ),
                                modifier = Modifier.testTag("tab-${tab.route}"),
                            )
                        }
                    }
                    Column(Modifier.weight(1f).fillMaxSize().navigationBarsPadding()) {
                        ThanosTopBar(
                            title = title,
                            core = core,
                            shell = shell,
                            onCommand = { commandOpen = true },
                            onAlerts = { alertsOpen = true },
                            onMore = { openTop("more") },
                        )
                        Box(Modifier.weight(1f).fillMaxWidth()) { content() }
                    }
                }
            } else {
                Scaffold(
                    containerColor = Infinity.colors.background,
                    topBar = {
                        ThanosTopBar(
                            title = title,
                            core = core,
                            shell = shell,
                            onCommand = { commandOpen = true },
                            onAlerts = { alertsOpen = true },
                            onMore = { openTop("more") },
                        )
                    },
                    bottomBar = {
                        NavigationBar(containerColor = Infinity.colors.void) {
                            commandTabs.forEach { tab ->
                                NavigationBarItem(
                                    selected = isSelected(current, tab.route),
                                    onClick = { navigate(tab.route) },
                                    label = { Text(tab.label) },
                                    icon = { ThanosGlyph(tabIcon(tab.route), modifier = Modifier.size(22.dp)) },
                                    colors = NavigationBarItemDefaults.colors(
                                        selectedIconColor = Infinity.colors.cyan,
                                        selectedTextColor = Infinity.colors.cyan,
                                        indicatorColor = Infinity.colors.cyan.copy(alpha = 0.16f),
                                        unselectedIconColor = Infinity.colors.textMuted,
                                        unselectedTextColor = Infinity.colors.textMuted,
                                    ),
                                    modifier = Modifier.testTag("tab-${tab.route}"),
                                )
                            }
                        }
                    },
                ) { padding ->
                    Box(Modifier.padding(padding)) { content() }
                }
            }
            if (commandOpen) {
                val vm: CommandAccessViewModel = hiltViewModel()
                val access by vm.state.collectAsStateWithLifecycle()
                CommandAccessSheet(
                    state = access,
                    actions = vm.actions,
                    onOpenRoute = { route -> openTop(route) },
                    onClose = { commandOpen = false },
                )
            }
            if (alertsOpen) {
                val alerts = shellAlerts(shell)
                AlertDialog(
                    onDismissRequest = { alertsOpen = false },
                    containerColor = Infinity.colors.panel,
                    title = { Text("Alerts", color = Infinity.colors.text) },
                    text = {
                        Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            if (alerts.isEmpty()) {
                                Text(
                                    "No alerts. No error or warning is reported by the Command screen.",
                                    color = Infinity.colors.textMuted,
                                )
                            }
                            alerts.forEach { Text("• $it", color = Infinity.colors.text) }
                        }
                    },
                    confirmButton = { TextButton(onClick = { alertsOpen = false }) { Text("Close") } },
                )
            }
            if (!onboardingDone) {
                CommandOnboardingOverlay(
                    step = onboardingStep,
                    onNext = { onboardingStep += 1 },
                    onSkip = {
                        prefs.edit().putBoolean("done", true).apply()
                        onboardingDone = true
                    },
                    onFinish = {
                        prefs.edit().putBoolean("done", true).apply()
                        onboardingDone = true
                    },
                )
            }
        }
    }
}
