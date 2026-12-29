// SPDX-License-Identifier: GPL-3.0-or-later
package org.mcos.updater

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.os.Build
import java.io.File
import java.io.IOException
import java.util.concurrent.CompletableFuture
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.TimeoutException
import java.util.concurrent.atomic.AtomicInteger

/**
 * Downloads apps and hands them to Android, one after another. One tap has to be enough: a download
 * goes on where it stopped, a question Android couldn't show is shown as soon as this app is open
 * again, and what was asked for is remembered until it's done, even if Android closes this app.
 */
object Installer {
    private const val ACTION = "org.mcos.updater.INSTALLED"
    private val queue = Executors.newSingleThreadExecutor()
    private val left = AtomicInteger()

    private sealed interface Outcome {
        data object Done : Outcome
        /** Waiting for the person to answer Android's question: the next app goes on meanwhile. */
        data object Open : Outcome
        data class Failed(val status: Status.Failed, val again: Boolean) : Outcome
    }

    /** Installs Android has now and the queue waits for. */
    private val waiting = ConcurrentHashMap<String, CompletableFuture<Outcome>>()
    /** Android's question that's on the screen now. */
    @Volatile private var asked: Pair<String, Intent>? = null
    private var askedAgain = false
    /** The person left the app while the question was there. */
    private var wentAway = false

    fun leaving() { if (asked != null) wentAway = true }

    private val app get() = App.app
    private fun set(id: String, s: Status?) = app.main.post { if (s == null) app.status.remove(id) else app.status[id] = s }

    fun busy(s: Status?) = s is Status.Waiting || s is Status.Downloading || s is Status.Installing

    /** From the screen. This app itself goes last: updating it closes it. */
    fun install(apps: List<Entry>) {
        Wanted.add(apps.map { it.id })
        for (e in apps.sortedBy { it.id == app.packageName }) {
            if (busy(app.status[e.id])) continue
            app.status[e.id] = Status.Waiting
            left.incrementAndGet()
            KeepGoing.start(app)
            queue.execute {
                one(e)
                if (left.decrementAndGet() == 0) app.main.post { if (left.get() == 0) KeepGoing.stop(app) }
            }
        }
    }

    /** Asked for earlier, but Android closed this app (or this app wasn't allowed to install yet). */
    fun goOn() {
        val ids = Wanted.all()
        if (ids.isEmpty()) return
        val (todo, done) = app.items.filter { it.app.id in ids }.partition { it.installed == null || it.hasUpdate }
        done.forEach { Wanted.remove(it.app.id) }
        val apps = todo.map { it.app }.filter { app.status[it.id] == null }
        if (apps.isNotEmpty()) install(apps)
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
        val failed = try {
            set(e.id, Status.Downloading(0f))
            val file = Download.get(e) { set(e.id, Status.Downloading(it)) }
            var outcome = commit(e, file)
            if (outcome is Outcome.Failed && outcome.again) {
                Thread.sleep(3000)
                outcome = commit(e, file)
            }
            (outcome as? Outcome.Failed)?.status
        } catch (x: TimeoutException) {
            Status.Failed("Android didn't finish installing it. Try again.")
        } catch (x: Download.Damaged) {
            Status.Failed("The download was damaged, so it wasn't installed. Try again.")
        } catch (x: Download.Full) {
            Status.Failed("There isn't enough free space on this phone.")
        } catch (x: Download.Gone) {
            Status.Failed("There's a newer version by now. Pull down to look again.")
        } catch (x: IOException) {
            Status.Failed("The download stopped. Check the internet connection and try again: it goes on where it stopped.")
        } catch (x: Exception) {
            Status.Failed("It couldn't be installed (${x.message ?: x.javaClass.simpleName}).")
        }
        if (failed != null) {
            Wanted.remove(e.id)
            set(e.id, failed)
        }
    }

    /** Gives the file to Android and waits for its answer. */
    private fun commit(e: Entry, file: File): Outcome {
        val installer = app.packageManager.packageInstaller
        var session = -1
        try {
            set(e.id, Status.Installing)
            val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL)
            params.setAppPackageName(e.id)  // (Android refuses the file when it's another app)
            params.setSize(file.length())
            if (Build.VERSION.SDK_INT >= 31) params.setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED)
            session = installer.createSession(params)
            installer.openSession(session).use { s ->
                s.openWrite("app.apk", 0, file.length()).use { to ->
                    file.inputStream().use { it.copyTo(to, 65536) }
                    s.fsync(to)
                }
                val answer = CompletableFuture<Outcome>()
                waiting[e.id] = answer
                val reply = PendingIntent.getBroadcast(app, session,
                    Intent(app, InstallReceiver::class.java).setAction(ACTION).putExtra("app", e.id),
                    // (mutable: Android adds the result to it)
                    PendingIntent.FLAG_UPDATE_CURRENT or (if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0))
                s.commit(reply.intentSender)
                session = -1  // (Android has it now)
                return answer.get(15, TimeUnit.MINUTES)
            }
        } finally {
            waiting.remove(e.id)
            if (session >= 0) try { installer.abandonSession(session) } catch (x: Exception) {}
        }
    }

    /** Android's answer about an install (on the main thread). */
    fun result(id: String, i: Intent) {
        val code = i.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)
        if (code == PackageInstaller.STATUS_PENDING_USER_ACTION) {
            @Suppress("DEPRECATION")
            val question = i.getParcelableExtra<Intent>(Intent.EXTRA_INTENT) ?: return
            if (app.visible && asked == null) ask(id, question) else {
                app.status[id] = Status.NeedsOk(question, shown = false)
                if (!app.visible && asked == null) app.notify("One more tap", "Open MCOS Updater to finish installing.")
                answer(id, Outcome.Open)
            }
            return
        }
        if (asked?.first == id) asked = null
        if (code == PackageInstaller.STATUS_SUCCESS) {
            Wanted.remove(id)
            Download.forget(id)
            app.status.remove(id)
            app.look()
            answer(id, Outcome.Done)
        } else {
            val detail = i.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE) ?: ""
            android.util.Log.w("MCOSUpdater", "$id: Android said $code $detail")
            val failed = failure(code, detail)
            // (nobody waits any more when the question was answered later: show it right here)
            if (!answer(id, failed)) {
                Wanted.remove(id)
                app.status[id] = failed.status
            }
        }
        app.main.postDelayed({ askNext() }, 500)
    }

    private fun answer(id: String, o: Outcome): Boolean = waiting[id]?.complete(o) ?: false

    private fun failure(code: Int, detail: String): Outcome.Failed {
        fun final(why: String, otherKey: Boolean = false, mild: Boolean = false) = Outcome.Failed(Status.Failed(why, otherKey, mild), again = false)
        return when {
            "VERIFICATION" in detail -> final("Android's app check (Play Protect) stopped it. Try again, and choose to install it anyway when it asks.")
            code == PackageInstaller.STATUS_FAILURE_ABORTED ->
                final("Android's question was closed, so nothing changed.", mild = true)
            "UPDATE_INCOMPATIBLE" in detail || "signatures do not match" in detail || code == PackageInstaller.STATUS_FAILURE_CONFLICT ->
                final("The copy on this phone isn't from MCOS's releases, so Android won't update it. " +
                    "Remove it, then install it again here. Its settings are removed with it.", otherKey = true)
            code == PackageInstaller.STATUS_FAILURE_STORAGE -> final("There isn't enough free space on this phone.")
            code == PackageInstaller.STATUS_FAILURE_BLOCKED -> final("This phone's protection blocked the install.")
            code == PackageInstaller.STATUS_FAILURE_INCOMPATIBLE -> final("This version doesn't run on this phone.")
            "PACKAGE_CHANGED" in detail -> final("The app was changed or removed meanwhile, so it wasn't installed.")
            else -> Outcome.Failed(Status.Failed("Android couldn't install it" + (if (detail.isEmpty()) "." else " ($detail).")), again = true)
        }
    }

    /** Shows Android's own "install this app?" question. */
    fun ask(id: String, question: Intent) {
        asked = id to question
        askedAgain = false
        wentAway = false
        app.status[id] = Status.Installing
        try {
            app.startActivity(question.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        } catch (e: Exception) {
            asked = null
            app.status[id] = Status.NeedsOk(question, shown = true)
            answer(id, Outcome.Open)
        }
    }

    /** The next question that came while it couldn't be shown. */
    fun askNext() {
        if (!app.visible || asked != null) return
        for ((id, s) in app.status.toMap()) if (s is Status.NeedsOk && !s.shown) return ask(id, s.question)
    }

    /** Back on the screen: when Android says nothing for a while, its question was left open. */
    fun cameBack() {
        val (id, question) = asked ?: return askNext()
        // (left with Home and gone since: show it once more. Otherwise it was probably answered, and Android is installing)
        val again = wentAway && !askedAgain
        wentAway = false
        app.main.postDelayed({
            if (asked?.second === question && app.visible && app.status[id] is Status.Installing) {
                asked = null
                if (again) {
                    ask(id, question)
                    askedAgain = true
                } else {
                    app.status[id] = Status.NeedsOk(question, shown = true)
                    answer(id, Outcome.Open)
                    askNext()
                }
            }
        }, if (again) 5000 else 15000)
    }
}

class InstallReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        Installer.result(intent.getStringExtra("app") ?: return, intent)
    }
}
