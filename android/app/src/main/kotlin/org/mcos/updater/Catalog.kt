// SPDX-License-Identifier: GPL-3.0-or-later
package org.mcos.updater

import android.content.Context
import android.content.pm.PackageManager
import org.json.JSONObject
import java.io.File
import java.io.InputStream
import java.net.HttpURLConnection
import java.net.URL

/** One MCOS app for phones, as the store's app list has it. */
data class Entry(
    val id: String, val name: String, val description: String,
    val version: String, val url: String, val size: Long, val sha256: String,
) {
    val code: Long get() = Catalog.codeOf(version)
}

/** An app as the screen shows it: the newest version and what's on this phone. */
data class Item(val app: Entry, val installed: String?, val installedCode: Long) {
    val hasUpdate: Boolean get() = installed != null && app.code > installedCode
}

object Catalog {
    /** The app list the MCOS Store's repository publishes ("android" in it). */
    private const val INDEX = "https://raw.githubusercontent.com/Kinggregv2/MCOS-store/index/index.json"

    /** 1.2.3 -> 1002003, the versionCode every MCOS app for Android has. */
    fun codeOf(version: String): Long {
        val n = version.split(".").map { it.toLongOrNull() ?: 0 }
        return n.getOrElse(0) { 0 } * 1000000 + n.getOrElse(1) { 0 } * 1000 + n.getOrElse(2) { 0 }
    }

    fun parse(text: String): List<Entry> {
        val list = JSONObject(text).getJSONArray("android")
        return (0 until list.length()).mapNotNull { i ->
            val o = list.getJSONObject(i)
            val e = Entry(o.optString("package"), o.optString("name"), o.optString("description"), o.optString("version"),
                o.optString("url"), o.optLong("size"), o.optString("sha256"))
            // (without a checksum the file couldn't be checked, so it isn't offered)
            if (e.id.isEmpty() || e.url.isEmpty() || e.sha256.length != 64) null else e
        }
    }

    /** The newest list; also kept for when there's no internet. */
    fun fetch(context: Context): List<Entry> {
        val text = open(indexUrl(context)).use { it.readBytes().decodeToString() }
        val apps = parse(text)
        saved(context).writeText(text)
        return apps
    }

    fun savedList(context: Context): List<Entry> = try { parse(saved(context).readText()) } catch (e: Exception) { emptyList() }

    fun onPhone(context: Context, apps: List<Entry>): List<Item> = apps.map { e ->
        try {
            val p = context.packageManager.getPackageInfo(e.id, 0)
            Item(e, p.versionName ?: "?", p.longVersionCode)
        } catch (x: PackageManager.NameNotFoundException) {
            Item(e, null, 0)
        }
    }

    fun open(url: String): InputStream {
        val c = URL(url).openConnection()
        c.connectTimeout = 20000
        c.readTimeout = 30000
        if (c is HttpURLConnection) {
            c.setRequestProperty("User-Agent", "MCOS-Updater")
            if (c.responseCode != 200) throw java.io.IOException("the server answered ${c.responseCode}")
        }
        return c.getInputStream()
    }

    private fun saved(context: Context) = File(context.filesDir, "apps.json")

    /** Test builds read their list from files/index-url instead, when it's there. */
    private fun indexUrl(context: Context): String {
        val test = File(context.filesDir, "index-url")
        return if (BuildConfig.DEBUG && test.exists()) test.readText().trim() else INDEX
    }
}
