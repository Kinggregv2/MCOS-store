// SPDX-License-Identifier: GPL-3.0-or-later
package org.mcos.updater

import android.app.Application
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Intent
import android.os.Handler
import android.os.Looper
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue

/** What's happening to one app right now. */
sealed interface Status {
    data object Waiting : Status
    data class Downloading(val part: Float) : Status
    data object Installing : Status
    /** Android asks "install this?". Not shown yet: it is as soon as the app is open. Shown: left without an answer. */
    data class NeedsOk(val question: Intent, val shown: Boolean) : Status
    /** otherKey: the copy on the phone was signed by someone else, so it has to go first. mild: nothing went wrong. */
    data class Failed(val why: String, val otherKey: Boolean = false, val mild: Boolean = false) : Status
}

/** What the screen shows. Changed on the main thread only. */
class App : Application() {
    companion object {
        lateinit var app: App
        private const val CHANNEL = "updates"
        const val WORKING = "working"
        private const val NOTE = 1
    }

    val main = Handler(Looper.getMainLooper())
    var items by mutableStateOf<List<Item>>(emptyList())
    val status = mutableStateMapOf<String, Status>()
    var checking by mutableStateOf(false)
    var problem by mutableStateOf<String?>(null)
    var checkedAt by mutableLongStateOf(0)
    var auto by mutableStateOf(true)
        private set
    /** The screen is open (Android's questions can be shown straight away). */
    @Volatile var visible = false

    private val prefs by lazy { getSharedPreferences("settings", MODE_PRIVATE) }

    override fun onCreate() {
        super.onCreate()
        app = this
        auto = prefs.getBoolean("auto", true)
        checkedAt = prefs.getLong("checked", 0)
        items = Catalog.onPhone(this, Catalog.savedList(this))
        val notes = getSystemService(NotificationManager::class.java)
        notes.createNotificationChannel(NotificationChannel(CHANNEL, "Updates", NotificationManager.IMPORTANCE_DEFAULT))
        notes.createNotificationChannel(NotificationChannel(WORKING, "While installing", NotificationManager.IMPORTANCE_LOW))
        Thread { Download.clean() }.start()
        CheckJob.schedule(this)
    }

    fun changeAuto(on: Boolean) {
        auto = on
        prefs.edit().putBoolean("auto", on).apply()
    }

    /** Looks at what's on the phone again (after an install, or coming back to the app). */
    fun look() {
        items = Catalog.onPhone(this, items.map { it.app })
    }

    fun check() {
        if (checking) return
        checking = true
        Thread {
            val error = refresh()
            main.post {
                checking = false
                problem = error
            }
        }.start()
    }

    /** Gets the newest list (not on the main thread). Returns what went wrong, or null. */
    fun refresh(): String? = try {
        val list = Catalog.onPhone(this, Catalog.fetch(this))
        val now = System.currentTimeMillis()
        prefs.edit().putLong("checked", now).apply()
        main.post { items = list; checkedAt = now }
        null
    } catch (e: Exception) {
        "Couldn't look for updates. Check the internet connection and try again."
    }

    /** Opens this app just like its icon does: back to where it was, with Android's question still on top. */
    fun icon(): Intent = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
        .setClass(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)

    /** One notification for everything that needs the person; it opens the app. */
    fun notify(title: String, text: String) {
        val tap = PendingIntent.getActivity(this, 0, icon(), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val n = Notification.Builder(this, CHANNEL)
            .setSmallIcon(android.R.drawable.stat_sys_download_done)
            .setContentTitle(title).setContentText(text)
            .setContentIntent(tap).setAutoCancel(true).setOnlyAlertOnce(true).build()
        getSystemService(NotificationManager::class.java).notify(NOTE, n)
    }

    fun clearNotification() = getSystemService(NotificationManager::class.java).cancel(NOTE)
}
