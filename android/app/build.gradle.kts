plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.android)
    alias(libs.plugins.kotlin.compose)
    alias(libs.plugins.hilt)
    alias(libs.plugins.ksp)
}

android {
    namespace = "ai.thanos.app"
    compileSdk = 35
    defaultConfig {
        applicationId = "ai.thanos.app"
        minSdk = 26
        targetSdk = 35
        versionCode = 1
        versionName = "0.1.0"
    }
    // Infinity M18. "remote" talks to a THANOS backend elsewhere (unchanged).
    // "embedded" carries the backend inside the APK and talks to it on this
    // phone's loopback; it is the build for a user with no server or computer.
    flavorDimensions += "runtime"
    productFlavors {
        create("remote") {
            dimension = "runtime"
            // Emulator loopback only. Release builds do not allow cleartext; see the debug manifest.
            buildConfigField("String", "API_BASE_URL", "\"http://10.0.2.2:8000/api/v1/\"")
        }
        create("embedded") {
            dimension = "runtime"
            applicationIdSuffix = ".phone"
            versionNameSuffix = "-phone"
            // The app's own backend (ai.thanos.embedded.EmbeddedRuntime.PORT); cleartext to
            // 127.0.0.1 only, see src/embedded/res/xml/network_security_config.xml.
            buildConfigField("String", "API_BASE_URL", "\"http://127.0.0.1:8765/api/v1/\"")
            // Same ABI list as :embedded (thanos.abis, default arm64-v8a).
            ndk {
                abiFilters += providers.gradleProperty("thanos.abis").orElse("arm64-v8a").get()
                    .split(",").map { it.trim() }.filter { it.isNotEmpty() }
            }
        }
    }
    buildFeatures {
        compose = true
        buildConfig = true
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
    packaging {
        resources {
            excludes += "/META-INF/{AL2.0,LGPL2.1}"
        }
    }
}

dependencies {
    implementation(project(":domain"))
    implementation(project(":data"))
    implementation(project(":core:design"))
    implementation(project(":core:network"))
    implementation(project(":feature:dashboard"))
    implementation(project(":feature:command"))
    implementation(project(":feature:infinity"))
    implementation(libs.androidx.core.ktx)
    implementation(libs.androidx.lifecycle.runtime.ktx)
    implementation(libs.androidx.lifecycle.runtime.compose)
    implementation(libs.androidx.activity.compose)
    implementation(platform(libs.androidx.compose.bom))
    implementation(libs.androidx.ui)
    implementation(libs.androidx.material3)
    implementation(libs.androidx.navigation.compose)
    implementation(libs.hilt.android)
    implementation(libs.hilt.navigation.compose)
    ksp(libs.hilt.compiler)
    debugImplementation(libs.androidx.ui.tooling)
    testImplementation(libs.junit)
    "embeddedImplementation"(project(":embedded"))
    "embeddedImplementation"(project(":feature:embedded"))
}
