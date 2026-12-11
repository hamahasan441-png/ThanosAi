plugins {
    alias(libs.plugins.android.library)
    alias(libs.plugins.kotlin.android)
    alias(libs.plugins.chaquopy)
}

// Infinity M18: the THANOS backend inside the APK. Chaquopy packages Python
// 3.13, the packages in requirements.txt and the repository's own `app`, `ai`
// and `research` packages, copied at build time (never duplicated in git).
// Only the app's `embedded` flavor depends on this module.
// Phones are arm64-v8a. `-Pthanos.abis=arm64-v8a,x86_64` adds the emulator ABI, which
// needs the x86_64 pydantic-core wheel from scripts/android/build_pydantic_core_wheel.sh.
val abis = providers.gradleProperty("thanos.abis").orElse("arm64-v8a").get()
    .split(",").map { it.trim() }.filter { it.isNotEmpty() }

android {
    namespace = "ai.thanos.embedded"
    compileSdk = 35
    defaultConfig {
        minSdk = 26
        ndk { abiFilters += abis }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
}

val repo = rootDir.parentFile
// Where scripts/android/build_pydantic_core_wheel.sh put the wheel.
val wheelDir = providers.gradleProperty("thanos.wheelDir").orElse(rootDir.resolve("build/android-wheels").path)
val backendPython = layout.buildDirectory.dir("thanos-python")

val syncBackendPython by tasks.registering(Sync::class) {
    into(backendPython)
    for (pkg in listOf("backend/app" to "app", "ai" to "ai", "research" to "research")) {
        from(repo.resolve(pkg.first)) {
            into(pkg.second)
            exclude("**/__pycache__/**", "**/*.pyc", "**/tests/**")
        }
    }
}

chaquopy {
    defaultConfig {
        version = "3.13"
        buildPython(providers.gradleProperty("thanos.buildPython").orElse("python3.13").get())
        pip {
            options("--find-links", wheelDir.get())
            install("-r", "requirements.txt")
        }
    }
    sourceSets {
        getByName("main") {
            srcDir(backendPython)
        }
    }
}

tasks.matching { it.name.contains("PythonSources") }.configureEach {
    dependsOn(syncBackendPython)
}

dependencies {
    implementation(project(":feature:embedded"))
    implementation(libs.androidx.core.ktx)
    implementation(libs.kotlinx.coroutines.core)
}
