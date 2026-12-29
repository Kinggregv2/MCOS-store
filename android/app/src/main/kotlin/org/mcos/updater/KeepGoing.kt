// SPDX-License-Identifier: GPL-3.0-or-later
package org.mcos.updater

import android.app.Notification
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.PowerManager

/** Runs while something is being installed: without it, Android stops downloads soon after the person leaves the app. */
class KeepGoing : Service() {
    companion object {
        private const val NOTE = 2

        fun start(context: Context) = try {
            context.startService(Intent(context, KeepGoing::class.java))
            Unit
        } catch (e: IllegalStateException) {  // (not from the background; then it just goes without)
        }

        fun stop(context: Context) {
            context.stopService(Intent(context, KeepGoing::class.java))
        }
    }

    private var awake: PowerManager.WakeLock? = null

    override fun onBind(intent: Intent?) = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val tap = PendingIntent.getActivity(this, 1, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        val note = Notification.Builder(this, App.WORKING)
            .setSmallIcon(android.R.drawable.stat_sys_download)
            .setContentTitle("Installing apps").setProgress(0, 0, true)
            .setContentIntent(tap).setOngoing(true).build()
        try {
            startForeground(NOTE, note, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
        } catch (e: IllegalStateException) {
        }
        if (awake == null) awake = getSystemService(PowerManager::class.java)
            .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "mcos-updater:install").apply { acquire(60 * 60_000L) }
        return START_NOT_STICKY
    }

    /** Android's limit for such work (hours). */
    override fun onTimeout(startId: Int, fgsType: Int) = stopSelf()

    override fun onDestroy() {
        awake?.let { if (it.isHeld) it.release() }
        awake = null
        super.onDestroy()
    }
}

/** What the person asked to install and isn't done yet: kept on disk, for when Android closes the app. */
object Wanted {
    private val prefs get() = App.app.getSharedPreferences("wanted", Context.MODE_PRIVATE)

    @Synchronized fun add(ids: List<String>) = prefs.edit().apply { ids.forEach { putLong(it, System.currentTimeMillis()) } }.apply()
    @Synchronized fun remove(id: String) = prefs.edit().remove(id).apply()
    /** (after a day it would only be a surprise) */
    fun all(): Set<String> = prefs.all.filterValues { it is Long && System.currentTimeMillis() - it < 24 * 3600_000L }.keys
}
