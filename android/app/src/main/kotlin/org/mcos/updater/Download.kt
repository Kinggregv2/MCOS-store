// SPDX-License-Identifier: GPL-3.0-or-later
package org.mcos.updater

import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest

/** Downloads kept until they're installed, so a second try never starts from nothing. */
object Download {
    class Damaged : Exception()
    class Full : Exception()
    class Gone : Exception()

    private val folder get() = File(App.app.cacheDir, "apks").apply { mkdirs() }

    /** The app's whole file, checked to be exactly the released one. Goes on where an earlier try stopped. */
    fun get(e: Entry, progress: (Float) -> Unit): File {
        val file = File(folder, "${e.id}-${e.sha256.take(16)}.apk")
        folder.listFiles()?.filter { it.name.startsWith("${e.id}-") && it != file }?.forEach { it.delete() }  // (older versions)
        for (again in listOf(true, false)) {
            if (!complete(file, e)) fetch(e, file, progress)
            if (sum(file) == e.sha256.lowercase()) return file
            file.delete()
            if (!again) break
        }
        throw Damaged()
    }

    fun forget(id: String) {
        folder.listFiles()?.filter { it.name.startsWith("$id-") }?.forEach { it.delete() }
    }

    /** Leftovers of apps that were never installed. */
    fun clean() {
        val old = System.currentTimeMillis() - 3 * 24 * 3600_000L
        folder.listFiles()?.filter { it.lastModified() < old }?.forEach { it.delete() }
    }

    private fun complete(file: File, e: Entry) = e.size > 0 && file.length() >= e.size

    private fun fetch(e: Entry, file: File, progress: (Float) -> Unit) {
        var fails = 0
        while (true) {
            val had = file.length()
            // (the file, and Android's own copy of it)
            if (file.parentFile!!.usableSpace < (e.size - had) + e.size) throw Full()
            try {
                piece(e, file, progress)
                if (e.size > 0 && file.length() < e.size) throw IOException("it ended early")
                return
            } catch (x: IOException) {
                // a connection that drops now and then is fine as long as each try gets further
                fails = if (file.length() > had) 1 else fails + 1
                if (fails > 8) throw x
                Thread.sleep(2000L * fails)
            }
        }
    }

    private fun piece(e: Entry, file: File, progress: (Float) -> Unit) {
        val c = URL(e.url).openConnection()
        c.connectTimeout = 20000
        c.readTimeout = 30000
        var from = 0L
        if (c is HttpURLConnection) {
            c.setRequestProperty("User-Agent", "MCOS-Updater")
            if (file.length() > 0) c.setRequestProperty("Range", "bytes=${file.length()}-")
            when (c.responseCode) {
                200 -> {}
                206 -> from = file.length()
                404, 410 -> throw Gone()
                416 -> { file.delete(); throw IOException("nothing left to get") }
                else -> throw IOException("the server answered ${c.responseCode}")
            }
        }
        c.getInputStream().use { input ->
            FileOutputStream(file, from > 0).use { to ->
                val buf = ByteArray(65536)
                var got = from
                var shown = -1
                while (true) {
                    val n = input.read(buf)
                    if (n < 0) break
                    to.write(buf, 0, n)
                    got += n
                    val percent = if (e.size > 0) (got * 100 / e.size).toInt().coerceAtMost(100) else 0
                    if (percent != shown) {
                        shown = percent
                        progress(percent / 100f)
                    }
                }
            }
        }
    }

    private fun sum(file: File): String {
        val sum = MessageDigest.getInstance("SHA-256")
        file.inputStream().use { input ->
            val buf = ByteArray(65536)
            while (true) {
                val n = input.read(buf)
                if (n < 0) break
                sum.update(buf, 0, n)
            }
        }
        return sum.digest().joinToString("") { "%02x".format(it) }
    }
}
