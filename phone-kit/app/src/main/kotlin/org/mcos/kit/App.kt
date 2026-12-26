// SPDX-License-Identifier: GPL-3.0-or-later
package org.mcos.kit

import android.app.Application
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import java.io.File
import java.util.concurrent.Executors

/** Python and what it needs, alive for as long as the process (the window can come and go). */
class App : Application() {
    companion object { lateinit var app: App; private set }

    val ui = Handler(Looper.getMainLooper())
    /** Python calls run here, several at a time: a slow one mustn't hold up the others. */
    val work = Executors.newCachedThreadPool()
    @Volatile var window: MainActivity? = null
    var busyText: String? = null
    var busyPart = -1

    val python: PyObject by lazy {
        val data = unpackData()
        if (!Python.isStarted()) Python.start(AndroidPlatform(this))
        Python.getInstance().getModule("phone").also {
            it.callAttr("_setup", filesDir.path, cacheDir.path, data.path, applicationInfo.nativeLibraryDir,
                BuildConfig.VERSION_NAME, Bridge)
        }
    }

    override fun onCreate() {
        super.onCreate()
        app = this
        // (Python takes a second or two to start: begin before the first screen needs it)
        work.execute { runCatching { python } }
    }

    /** The app's data files, copied out of the APK once per version. */
    private fun unpackData(): File {
        val to = File(filesDir, "app-data")
        val done = File(to, ".version")
        val stamp = "${BuildConfig.VERSION_NAME} ${packageManager.getPackageInfo(packageName, 0).lastUpdateTime}"
        if (done.exists() && done.readText() == stamp) return to
        to.deleteRecursively()
        fun copy(path: String, file: File) {
            val inside = assets.list(path).orEmpty()
            if (inside.isEmpty()) runCatching { assets.open(path) }.getOrNull()?.use { from ->
                file.parentFile?.mkdirs()
                file.outputStream().use { from.copyTo(it) }
            } else inside.forEach { copy("$path/$it", File(file, it)) }
        }
        to.mkdirs()
        copy("data", to)
        done.writeText(stamp)
        return to
    }

    /** What Python calls: phone.emit() and phone.busy(). */
    object Bridge {
        @JvmStatic fun emit(name: String, json: String) = app.ui.post { app.window?.event(name, json) }.let { }
        @JvmStatic fun busy(text: String?, part: Int) = app.ui.post { app.busy(text, part) }.let { }
        @JvmStatic fun context(): Application = app
    }

    /** Shows a notification and keeps the app going in the background until busy(null). */
    fun busy(text: String?, part: Int) {
        val started = busyText != null
        busyText = text
        busyPart = part
        val intent = Intent(this, BusyService::class.java)
        when {
            text == null -> if (started) stopService(intent)
            started -> getSystemService(NotificationManager::class.java).notify(1, notification())
            else -> {
                window?.askToNotify()
                // (not allowed to start while in the background: the work goes on, just without it)
                runCatching { startForegroundService(intent) }
            }
        }
    }

    fun notification(): Notification {
        getSystemService(NotificationManager::class.java)
            .createNotificationChannel(NotificationChannel("busy", "Working", NotificationManager.IMPORTANCE_LOW))
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        return Notification.Builder(this, "busy").setSmallIcon(android.R.drawable.stat_sys_download)
            .setContentTitle(BuildConfig.APP_NAME).setContentText(busyText ?: "Finishing").setContentIntent(open)
            .setOngoing(true).setOnlyAlertOnce(true).setProgress(100, busyPart.coerceAtLeast(0), busyPart < 0).build()
    }
}

class BusyService : Service() {
    private var lock: PowerManager.WakeLock? = null
    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        startForeground(1, App.app.notification(), ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
        if (App.app.busyText == null) stopSelf()
        else if (lock == null) lock = getSystemService(PowerManager::class.java)
            .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "mcos:busy").apply { acquire(6 * 3600_000L) }
        return START_NOT_STICKY
    }

    // Android 15 allows six hours a day of this
    override fun onTimeout(startId: Int, fgsType: Int) = stopSelf()

    override fun onDestroy() {
        lock?.let { if (it.isHeld) it.release() }
        super.onDestroy()
    }
}
