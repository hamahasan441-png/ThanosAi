pluginManagement {
    repositories {
        google()
        mavenCentral()
        gradlePluginPortal()
    }
}

dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        google()
        mavenCentral()
    }
}

rootProject.name = "ThanosAi"
include(
    ":feature:command",
    ":feature:infinity",
    ":app",
    ":domain",
    ":data",
    ":core:network",
    ":core:design",
    ":feature:dashboard",
)
