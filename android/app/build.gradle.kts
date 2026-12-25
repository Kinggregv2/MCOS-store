plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}

// The same key as Server Link's APK: android/release-key.jks (public, in both repositories),
// unless CI passes another one in ANDROID_KEYSTORE_FILE and ANDROID_KEYSTORE_PASSWORD.
// Never just swap the key: Android refuses an update signed with a different one
// (it has to go through "apksigner rotate").
val keystoreFile = System.getenv("ANDROID_KEYSTORE_FILE")?.let { file(it) } ?: rootProject.file("release-key.jks")
val keystorePassword = System.getenv("ANDROID_KEYSTORE_PASSWORD") ?: "server-link-public"

android {
    namespace = "org.mcos.updater"
    compileSdk = 35

    defaultConfig {
        applicationId = "org.mcos.updater"
        minSdk = 29
        targetSdk = 35
        // The updater's own version, not the store's: phones only update it when this file changes.
        versionName = System.getenv("UPDATER_VERSION") ?: rootProject.file("version.txt").readText().trim()
        // 1.2.3 -> 1002003 (every MCOS app for Android counts like this; see Catalog.codeOf)
        versionCode = versionName!!.split(".").map { it.toInt() }.let { it[0] * 1000000 + it[1] * 1000 + it[2] }
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }

    signingConfigs {
        create("release") {
            storeFile = keystoreFile
            storePassword = keystorePassword
            keyAlias = System.getenv("ANDROID_KEY_ALIAS") ?: "server-link"
            keyPassword = keystorePassword
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"))
            signingConfig = signingConfigs.getByName("release")
        }
        debug {
            signingConfig = signingConfigs.getByName("release")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
    buildFeatures {
        compose = true
        buildConfig = true
    }
    lint {
        abortOnError = false
        checkReleaseBuilds = false
    }
}

dependencies {
    implementation(platform("androidx.compose:compose-bom:2024.12.01"))
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.foundation:foundation")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-core")
    implementation("androidx.activity:activity-compose:1.9.3")
    androidTestImplementation("androidx.test:runner:1.6.2")
    androidTestImplementation("androidx.test.ext:junit:1.2.1")
    androidTestImplementation("androidx.test.uiautomator:uiautomator:2.3.0")
}
