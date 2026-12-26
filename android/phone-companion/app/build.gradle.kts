plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}
dependencies {
    implementation("androidx.work:work-runtime:2.12.0")
}
android {
    namespace = "studio.phonemedia"
    compileSdk = 36
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
    defaultConfig {
        applicationId = "studio.phonemedia"
        minSdk = 29
        targetSdk = 35
        versionCode = 10
        versionName = "1.0"
    }
}
