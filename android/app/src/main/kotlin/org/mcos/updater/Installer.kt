// SPDX-License-Identifier: GPL-3.0-or-later
package org.mcos.updater

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.os.Build
import java.security.MessageDigest
import java.util.concurrent.CompletableFuture
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

/** Downloads apps and hands them to Android, one after another. */
object Installer {
    private const val ACTION = "org.mcos.updater.INSTALLED"
    private val queue = Executors.newSingleThreadExecutor()
    /** Installs Android hasn't finished: package -> done (true) or left at Android's question (false). */
    private val waiting = ConcurrentHashMap<String, CompletableFuture<Boolean>>()
    /** Android's question that's on the screen now. */
    @Volatile private var asked: Pair<String, Intent>? = null

    private val app get() = App.app
    private fun set(id: String, s: Status?) = app.main.post { if (s == null) app.status.remove(id) else app.status[id] = s }

    fun busy(s: Status?) = s is Status.Waiting || s is Status.Downloading || s is Status.Installing

    /** From the screen. This app itself goes last: updating it closes it. */
    fun install(apps: List<Entry>) {
        for (e in apps.sortedBy { it.id == app.packageName }) {
            if (busy(app.status[e.id])) continue
            app.status[e.id] = Status.Waiting
            queue.execute { one(e) }
        }
    }

    /** In the background, only what needs no question. Waits until it's done. */
    fun installQuietly(apps: List<Entry>) {
        for (e in apps.sortedBy { it.id == app.packageName }) queue.submit { one(e) }.get()
    }

    /** Android updates these without asking: this app itself, and apps it installed before. */
    fun canBeQuiet(id: String): Boolean {
        if (Build.VERSION.SDK_INT < 31 || !app.packageManager.canRequestPackageInstalls()) return false
        if (id == app.packageName) return true
        return try {
            app.packageManager.getInstallSourceInfo(id).installingPackageName == app.packageName
        } catch (e: Exception) {
            false
        }
    }

    private fun one(e: Entry) {
        val installer = app.packageManager.packageInstaller
        var session = -1
        try {
            set(e.id, Status.Downloading(0f))
            val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL)
            params.setAppPackageName(e.id)  // (Android refuses the file when it's another app)
            if (e.size > 0) params.setSize(e.size)
            if (Build.VERSION.SDK_INT >= 31) params.setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED)
            session = installer.createSession(params)
            installer.openSession(session).use { s ->
                download(e, s)
                set(e.id, Status.Installing)
                val done = CompletableFuture<Boolean>()
                waiting[e.id] = done
                val reply = PendingIntent.getBroadcast(app, session,
                    Intent(app, InstallReceiver::class.java).setAction(ACTION).putExtra("app", e.id),
                    // (mutable: Android adds the result to it)
                    PendingIntent.FLAG_UPDATE_CURRENT or (if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0))
                s.commit(reply.intentSender)
                session = -1  // (Android has it now)
                done.get(15, TimeUnit.MINUTES)
            }
        } catch (x: java.util.concurrent.TimeoutException) {
            set(e.id, Status.Failed("Android didn't finish installing it. Try again."))
        } catch (x: WrongFile) {
            set(e.id, Status.Failed("The download was damaged, so it wasn't installed. Try again."))
        } catch (x: java.io.IOException) {
            val full = app.filesDir.usableSpace < e.size * 2
            set(e.id, Status.Failed(if (full) "There isn't enough free space on this phone." else "The download stopped. Check the internet connection and try again."))
        } catch (x: Exception) {
            set(e.id, Status.Failed("It couldn't be installed (${x.message ?: x.javaClass.simpleName})."))
        } finally {
            waiting.remove(e.id)
            if (session >= 0) try { installer.abandonSession(session) } catch (x: Exception) {}
        }
    }

    private class WrongFile : Exception()

    /** Streams the file into Android's install session, checking it's exactly the released one. */
    private fun download(e: Entry, s: PackageInstaller.Session) {
        for (left in 2 downTo 0) {
            try {
                val sum = MessageDigest.getInstance("SHA-256")
                Catalog.open(e.url).use { from ->
                    s.openWrite("app.apk", 0, -1).use { to ->
                        val buf = ByteArray(65536)
                        var got = 0L
                        var shown = 0
                        while (true) {
                            val n = from.read(buf)
                            if (n < 0) break
                            to.write(buf, 0, n)
                            sum.update(buf, 0, n)
                            got += n
                            val percent = if (e.size > 0) (got * 100 / e.size).toInt().coerceAtMost(100) else 0
                            if (percent != shown) {
                                shown = percent
                                set(e.id, Status.Downloading(percent / 100f))
                            }
                        }
                        s.fsync(to)
                    }
                }
                if (sum.digest().joinToString("") { "%02x".format(it) } != e.sha256.lowercase()) throw WrongFile()
                return
            } catch (x: Exception) {
                if (left == 0 || (x !is java.io.IOException && x !is WrongFile)) throw x
                Thread.sleep(2000)
            }
        }
    }

    /** Android's answer about an install. */
    fun result(id: String, i: Intent) {
        when (val code = i.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)) {
            PackageInstaller.STATUS_PENDING_USER_ACTION -> {
                @Suppress("DEPRECATION")
                val question = i.getParcelableExtra<Intent>(Intent.EXTRA_INTENT) ?: return
                if (app.visible) ask(id, question) else {
                    app.status[id] = Status.NeedsOk(question)
                    app.notify("One more tap", "Open MCOS Updater to finish installing.")
                    waiting[id]?.complete(false)
                }
            }
            PackageInstaller.STATUS_SUCCESS -> {
                app.status.remove(id)
                app.look()
                finish(id)
            }
            else -> {
                val detail = i.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE) ?: ""
                app.status.remove(id)
                failure(code, detail)?.let { app.status[id] = it }
                finish(id)
            }
        }
    }

    private fun finish(id: String) {
        if (asked?.first == id) asked = null
        waiting[id]?.complete(true)
    }

    /** null: the person said no, which isn't a problem to show. */
    private fun failure(code: Int, detail: String): Status.Failed? = when {
        code == PackageInstaller.STATUS_FAILURE_ABORTED -> null
        "UPDATE_INCOMPATIBLE" in detail || "signatures do not match" in detail || code == PackageInstaller.STATUS_FAILURE_CONFLICT ->
            Status.Failed("The copy on this phone isn't from MCOS's releases, so Android won't update it. " +
                "Remove it, then install it again here. Its settings are removed with it.", otherKey = true)
        code == PackageInstaller.STATUS_FAILURE_STORAGE -> Status.Failed("There isn't enough free space on this phone.")
        code == PackageInstaller.STATUS_FAILURE_BLOCKED -> Status.Failed("This phone's protection blocked the install.")
        code == PackageInstaller.STATUS_FAILURE_INCOMPATIBLE -> Status.Failed("This version doesn't run on this phone.")
        else -> Status.Failed("Android couldn't install it" + (if (detail.isEmpty()) "." else " ($detail)."))
    }

    /** Shows Android's own "install this app?" question. */
    fun ask(id: String, question: Intent) {
        asked = id to question
        app.status[id] = Status.Installing
        try {
            app.startActivity(question.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        } catch (e: Exception) {
            asked = null
            app.status[id] = Status.Failed("Android didn't open its install question. Try again.")
            waiting[id]?.complete(false)
        }
    }

    /** Back on the screen: when Android says nothing for a while, its question was left open. */
    fun cameBack() {
        val (id, question) = asked ?: return
        app.main.postDelayed({
            if (asked?.second === question && app.visible && app.status[id] is Status.Installing) {
                asked = null
                app.status[id] = Status.NeedsOk(question)
                waiting[id]?.complete(false)
            }
        }, 15000)
    }
}

class InstallReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        Installer.result(intent.getStringExtra("app") ?: return, intent)
    }
}
