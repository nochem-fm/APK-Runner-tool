// Jetpack Compose sample for apkrun. Google Maven is needed to build it, so CI builds it (.github/workflows/ci.yml);
// the APK is not checked in. Build by hand: gradle assembleDebug (Gradle 8.9+, JDK 17+, Android SDK 34).
pluginManagement {
    repositories { google(); mavenCentral(); gradlePluginPortal() }
}
dependencyResolutionManagement {
    repositories { google(); mavenCentral() }
}
rootProject.name = "compose"
