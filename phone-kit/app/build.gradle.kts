import groovy.json.JsonOutput
import groovy.json.JsonSlurper

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("com.chaquo.python")
}

// -Pphone=FOLDER: the app's phone/ folder; -PappVersion=1.2.3
val phone = file(providers.gradleProperty("phone").get())
val version3 = providers.gradleProperty("appVersion").getOrElse("0.0.1")
@Suppress("UNCHECKED_CAST")
val info = JsonSlurper().parse(File(phone, "app.json")) as Map<String, Any?>
fun list(key: String) = (info[key] as? List<*>).orEmpty().map { it.toString() }

// ---- everything the app brings, put where Android wants it ----
val gen = layout.buildDirectory.dir("gen").get().asFile
gen.deleteRecursively()
copy { from(rootProject.file("web")); into(File(gen, "assets/web/kit")) }
copy { from(phone) { include("*.js", "*.css", "web/**") }; exclude("test.mjs"); into(File(gen, "assets/web")) }
(info["data"] as? Map<*, *>).orEmpty().forEach { (from, name) ->
    copy { from(File(phone, from.toString())); into(File(gen, "data/$name")) }
}
// (as one .zip: Android's tools unpack .gz files in assets and skip names starting with _)
File(gen, "assets").mkdirs()
File(gen, "data").mkdirs()
ant.withGroovyBuilder { "zip"("destfile" to File(gen, "assets/data.zip").path, "basedir" to File(gen, "data").path, "whenempty" to "create") }
copy { from(rootProject.file("python")); from(phone) { include("*.py") }; into(File(gen, "python")) }
list("python").forEach { p ->
    val f = File(phone, p)
    require(f.exists()) { "phone/app.json names $f, which isn't there" }
    copy { from(f); exclude("**/__pycache__/**"); into(if (f.isDirectory) File(gen, "python/${f.name}") else File(gen, "python")) }
}
copy { from(File(phone, "icon.png")); into(File(gen, "res/drawable-nodpi")); rename { "app_icon.png" } }

fun filters(key: String, action: String) = list(key).joinToString("") { type ->
    """<intent-filter><action android:name="android.intent.action.$action" /><category android:name="android.intent.category.DEFAULT" />""" +
        """${if (action == "VIEW") """<category android:name="android.intent.category.BROWSABLE" /><data android:scheme="content" />""" else ""}<data android:mimeType="$type" /></intent-filter>"""
}
File(gen, "AndroidManifest.xml").writeText(
    rootProject.file("app/src/main/manifest.xml").readText()
        .replace("<!--PERMISSIONS-->", (list("permissions") + list("service").map { "FOREGROUND_SERVICE_" + it.replace(Regex("[A-Z]"), "_$0").uppercase() }).joinToString("") { """<uses-permission android:name="android.permission.$it" />""" })
        .replace("<!--FILTERS-->", filters("share", "SEND") + filters("open", "VIEW") + list("links").joinToString("") { scheme ->
            """<intent-filter><action android:name="android.intent.action.VIEW" /><category android:name="android.intent.category.DEFAULT" /><category android:name="android.intent.category.BROWSABLE" /><data android:scheme="$scheme" /></intent-filter>"""
        })
        .replace("<!--EXTRA-->", File(phone, "manifest-extra.xml").let { if (it.exists()) it.readText() else "" })
        .replace("APP_NAME", info["name"].toString())
        .replace("\"dataSync\"", "\"" + (list("service") + "dataSync").joinToString("|") + "\"")
)

android {
    namespace = "org.mcos.kit"
    compileSdk = 35
    ndkVersion = "27.2.12479018"

    defaultConfig {
        applicationId = info["id"].toString()
        minSdk = 29
        targetSdk = 35
        versionName = version3
        // 1.2.3 -> 1002003, like every MCOS app for Android
        versionCode = version3.split(".").map { it.toInt() }.let { it[0] * 1000000 + it[1] * 1000 + it[2] }
        ndk { abiFilters += listOf("arm64-v8a", "x86_64") }
        buildConfigField("String", "APP_NAME", JsonOutput.toJson(info["name"]))
        buildConfigField("String", "SERVICE", JsonOutput.toJson(list("service").joinToString(" ")))
        buildConfigField("boolean", "SCENE", (info["scene"] == true).toString())
    }
    sourceSets.getByName("main") {
        manifest.srcFile(File(gen, "AndroidManifest.xml"))
        assets.srcDir(File(gen, "assets"))
        res.srcDir(File(gen, "res"))
        info["kotlin"]?.let { java.srcDir(File(phone, it.toString())) }
        if (list("programs").isNotEmpty()) jniLibs.srcDir(file(providers.gradleProperty("programs").get()))
        info["libs"]?.let { jniLibs.srcDir(File(phone, it.toString())) }
    }
    info["cmake"]?.let { c -> externalNativeBuild { cmake { path = File(phone, c.toString()) } } }

    signingConfigs {
        create("release") {
            storeFile = System.getenv("ANDROID_KEYSTORE_FILE")?.let { file(it) } ?: rootProject.file("../android/release-key.jks")
            storePassword = System.getenv("ANDROID_KEYSTORE_PASSWORD") ?: "server-link-public"
            keyAlias = System.getenv("ANDROID_KEY_ALIAS") ?: "server-link"
            keyPassword = storePassword
        }
    }
    buildTypes {
        release {
            // (not shrunk: Python finds classes by name)
            isMinifyEnabled = false
            signingConfig = signingConfigs.getByName("release")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
    buildFeatures { buildConfig = true }
    // programs an app brings along (libNAME.so) are started from the unpacked folder
    packaging { jniLibs { useLegacyPackaging = true } }
    androidResources { noCompress += listOf("gz", "zip", "png") }
    lint { abortOnError = false; checkReleaseBuilds = false }
}

chaquopy {
    defaultConfig {
        version = info["pythonVersion"]?.toString() ?: "3.13"
        pip { list("pip").forEach { install(it) } }
        list("extract").takeIf { it.isNotEmpty() }?.let { extractPackages(*it.toTypedArray()) }
    }
    sourceSets { getByName("main") { setSrcDirs(listOf(File(gen, "python"))) } }
}

dependencies {
    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.activity:activity-ktx:1.9.3")
    list("dependencies").forEach { implementation(it) }
}
