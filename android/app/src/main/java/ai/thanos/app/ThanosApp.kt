package ai.thanos.app

import ai.thanos.core.design.ThanosTheme
import ai.thanos.feature.dashboard.DashboardScreen
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.hilt.navigation.compose.hiltViewModel
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.rememberNavController

@Composable
fun DashboardRoute(viewModel: DashboardViewModel = hiltViewModel()) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    DashboardScreen(state)
}

@Composable
fun ThanosApp() {
    val navController = rememberNavController()
    ThanosTheme {
        NavHost(navController = navController, startDestination = "dashboard") {
            composable("dashboard") {
                DashboardRoute()
            }
        }
    }
}
