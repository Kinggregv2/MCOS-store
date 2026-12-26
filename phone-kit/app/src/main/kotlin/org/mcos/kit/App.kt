// SPDX-License-Identifier: GPL-3.0-or-later
package org.mcos.kit

import android.app.Application
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.ContentValues
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import android.provider.MediaStore
import android.webkit.MimeTypeMap
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import org.json.JSONObject
import java.io.File
import java.util.concurrent.Executors
import java.util.zip.ZipInputStream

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
        if (getProcessName() == applicationInfo.processName) work.execute { runCatching { python } }
    }

    /** The app's data files, copied out of the APK once per version. */
    private fun unpackData(): File {
        val to = File(filesDir, "app-data")
        val done = File(to, ".version")
        val stamp = "${BuildConfig.VERSION_NAME} ${packageManager.getPackageInfo(packageName, 0).lastUpdateTime}"
        if (done.exists() && done.readText() == stamp) return to
        to.deleteRecursively()
        to.mkdirs()
        ZipInputStream(assets.open("data.zip").buffered()).use { zip ->
            generateSequence { zip.nextEntry }.forEach {
                val file = File(to, it.name)
                if (it.isDirectory) file.mkdirs() else { file.parentFile?.mkdirs(); file.outputStream().use { out -> zip.copyTo(out) } }
            }
        }
        done.writeText(stamp)
        return to
    }

    /** Puts a finished file where the person finds it: Movies, Pictures, Music or Download, in a folder with the app's name. */
    fun save(a: JSONObject): JSONObject {
        val file = File(a.getString("path"))
        val name = a.optString("name").ifEmpty { file.name }
        val mime = a.optString("mime").ifEmpty { mimeOf(name) }
        val (table, folder) = when (mime.substringBefore('/')) {
            "video" -> MediaStore.Video.Media.EXTERNAL_CONTENT_URI to "Movies"
            "image" -> MediaStore.Images.Media.EXTERNAL_CONTENT_URI to "Pictures"
            "audio" -> MediaStore.Audio.Media.EXTERNAL_CONTENT_URI to "Music"
            else -> MediaStore.Downloads.EXTERNAL_CONTENT_URI to "Download"
        }
        val where = "$folder/${BuildConfig.APP_NAME}"
        val values = ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, name)
            put(MediaStore.MediaColumns.MIME_TYPE, mime)
            put(MediaStore.MediaColumns.RELATIVE_PATH, where)
            put(MediaStore.MediaColumns.IS_PENDING, 1)
        }
        val uri = contentResolver.insert(table, values) ?: error("Android didn't let the app save $name.")
        try {
            contentResolver.openOutputStream(uri)!!.use { to -> file.inputStream().use { it.copyTo(to, 1 shl 18) } }
            contentResolver.update(uri, ContentValues().apply { put(MediaStore.MediaColumns.IS_PENDING, 0) }, null, null)
        } catch (e: Throwable) {
            contentResolver.delete(uri, null, null)
            throw e
        }
        if (a.optBoolean("move")) file.delete()
        return JSONObject().put("where", where).put("uri", uri.toString()).put("mime", mime).put("name", name)
    }

    fun mimeOf(name: String) = MimeTypeMap.getSingleton().getMimeTypeFromExtension(name.substringAfterLast('.', "").lowercase()) ?: "application/octet-stream"

    /** What Python calls: phone.emit() and phone.busy(). */
    object Bridge {
        @JvmStatic fun emit(name: String, json: String) = app.ui.post { app.window?.event(name, json) }.let { }
        @JvmStatic fun busy(text: String?, part: Int) = app.ui.post { app.busy(text, part) }.let { }
        @JvmStatic fun save(json: String): String = app.save(JSONObject(json)).toString()
        @JvmStatic fun context(): Application = app
        @JvmStatic fun redraw() { app.window?.redraw() }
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
        return Notification.Builder(this, "busy").setSmallIcon(if (BuildConfig.SERVICE.isEmpty()) android.R.drawable.stat_sys_download else android.R.drawable.ic_media_play)
            .setContentTitle(BuildConfig.APP_NAME).setContentText(busyText ?: "Finishing").setContentIntent(open)
            .setOngoing(true).setOnlyAlertOnce(true).setProgress(100, busyPart.coerceAtLeast(0), busyPart < 0).build()
    }
}

class BusyService : Service() {
    private var lock: PowerManager.WakeLock? = null
    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        startForeground(1, App.app.notification(), kinds())
        if (App.app.busyText == null) stopSelf()
        else if (lock == null) lock = getSystemService(PowerManager::class.java)
            .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "mcos:busy").apply { acquire(6 * 3600_000L) }
        return START_NOT_STICKY
    }

    /** What app.json's "service" names, as far as the person allowed it: "microphone" lets the app go on listening behind other apps. */
    private fun kinds(): Int {
        fun allowed(name: String) = checkSelfPermission("android.permission.$name") == PackageManager.PERMISSION_GRANTED
        var all = 0
        for (kind in BuildConfig.SERVICE.split(" ")) when {
            kind == "mediaPlayback" -> all = all or ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK
            Build.VERSION.SDK_INT < 30 -> {}
            kind == "microphone" && allowed("RECORD_AUDIO") -> all = all or ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE
            kind == "camera" && allowed("CAMERA") -> all = all or ServiceInfo.FOREGROUND_SERVICE_TYPE_CAMERA
        }
        return if (all == 0) ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC else all
    }

    // Android 15 allows six hours a day of dataSync
    override fun onTimeout(startId: Int, fgsType: Int) = stopSelf()

    override fun onDestroy() {
        lock?.let { if (it.isHeld) it.release() }
        super.onDestroy()
    }
}
