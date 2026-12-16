import java.util.Properties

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
        versionCode = 7
        versionName = "0.33.0"
    }
    // M28: release signing. The key comes from environment variables (CI secrets) or from
    // an ignored android/keystore.properties; neither is ever committed. Without either,
    // the release APK is built unsigned and cannot be installed.
    val keystore = Properties().apply {
        val file = rootProject.file("keystore.properties")
        if (file.isFile) file.inputStream().use(::load)
    }
    fun secret(env: String, key: String): String? =
        System.getenv(env)?.takeIf { it.isNotBlank() } ?: keystore.getProperty(key)?.takeIf { it.isNotBlank() }
    val storePath = secret("THANOS_KEYSTORE_FILE", "storeFile")
    signingConfigs {
        if (storePath != null) {
            create("release") {
                storeFile = rootProject.file(storePath)
                storePassword = secret("THANOS_KEYSTORE_PASSWORD", "storePassword")
                keyAlias = secret("THANOS_KEY_ALIAS", "keyAlias")
                keyPassword = secret("THANOS_KEY_PASSWORD", "keyPassword")
            }
        }
    }
    buildTypes {
        release {
            // R8 stays off: Hilt, kotlinx.serialization and the embedded Python bridge
            // have no tested keep rules yet (KNOWN_ISSUES CP-042).
            isMinifyEnabled = false
            signingConfig = signingConfigs.findByName("release")
        }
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
    implementation(libs.kotlinx.serialization.json)
    implementation(libs.hilt.android)
    implementation(libs.hilt.navigation.compose)
    ksp(libs.hilt.compiler)
    debugImplementation(libs.androidx.ui.tooling)
    testImplementation(libs.junit)
    "embeddedImplementation"(project(":embedded"))
    "embeddedImplementation"(project(":feature:embedded"))
}
