plugins {
    alias(libs.plugins.kotlin.jvm)
}

kotlin {
    jvmToolchain(17)
}

sourceSets {
    // The trimmed real Infinity responses live once, next to the DTO tests.
    test {
        resources.srcDir("../core/network/src/test/resources")
    }
}

dependencies {
    implementation(project(":domain"))
    implementation(project(":core:network"))
    implementation(libs.kotlinx.coroutines.core)
    implementation(libs.kotlinx.serialization.json)
    testImplementation(libs.junit)
}
