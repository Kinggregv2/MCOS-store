// SPDX-License-Identifier: GPL-3.0-or-later
package org.mcos.kit

import android.annotation.SuppressLint
import android.content.ClipData
import android.content.ClipboardManager
import android.content.ContentValues
import android.content.Intent
import android.content.pm.PackageManager
import android.content.res.Configuration
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.MediaStore
import android.provider.OpenableColumns
import android.provider.Settings
import android.view.View
import android.view.WindowManager
import android.webkit.JavascriptInterface
import android.webkit.MimeTypeMap
import android.webkit.RenderProcessGoneDetail
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import androidx.activity.ComponentActivity
import androidx.activity.OnBackPressedCallback
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.content.FileProvider
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import com.chaquo.python.PyException
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayInputStream
import java.io.File
import java.io.FileInputStream
import java.io.InputStream

/** The window: the app's screens (assets/web) in a WebView, and what they can ask the phone for. */
class MainActivity : ComponentActivity() {
    private val app get() = App.app
    private lateinit var web: WebView
    private var loaded = false
    private val waiting = mutableListOf<String>()      // JavaScript to run once the page is there
    private var picking: String? = null                // the call waiting for the file picker
    private var asking: String? = null                 // the call waiting for a permission
    private var insets = ""

    private val pickFiles = registerForActivityResult(ActivityResultContracts.OpenMultipleDocuments()) { picked(it) }
    private val pickOne = registerForActivityResult(ActivityResultContracts.OpenDocument()) { picked(listOfNotNull(it)) }
    private val askNotify = registerForActivityResult(ActivityResultContracts.RequestPermission()) { }
    private val askPermission = registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { got ->
        asking?.let { reply(it, true, got.values.all { ok -> ok }.toString()) }
        asking = null
    }

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        // (lets a computer that this phone allows over USB look at the screens, and CI test them)
        if (Settings.Global.getInt(contentResolver, Settings.Global.ADB_ENABLED, 0) == 1) WebView.setWebContentsDebuggingEnabled(true)
        web = WebView(this)
        web.setBackgroundColor(getColor(R.color.page))
        web.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            mediaPlaybackRequiresUserGesture = false
            allowFileAccess = false
            textZoom = (resources.configuration.fontScale * 100).toInt()
        }
        web.overScrollMode = View.OVER_SCROLL_NEVER
        web.isVerticalScrollBarEnabled = false
        web.addJavascriptInterface(Calls(), "Android")
        web.webViewClient = Client()
        val frame = FrameLayout(this)
        frame.addView(web)
        setContentView(frame)
        ViewCompat.setOnApplyWindowInsetsListener(frame) { v, all ->
            val bars = all.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout())
            val keys = all.getInsets(WindowInsetsCompat.Type.ime()).bottom
            v.setPadding(bars.left, 0, bars.right, keys)
            val d = resources.displayMetrics.density
            insets = "window.__insets && __insets(${bars.top / d}, ${if (keys > 0) 0f else bars.bottom / d})"
            if (loaded) web.evaluateJavascript(insets, null)
            WindowInsetsCompat.CONSUMED
        }
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() = web.evaluateJavascript("window.__back ? __back() : false") {
                if (it != "true") moveTaskToBack(true)
            }
        })
        app.window = this
        web.loadUrl("$HOME/kit/index.html")
        if (savedInstanceState == null) take(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        take(intent)
    }

    override fun onResume() { super.onResume(); app.window = this; event("resume", "null") }
    override fun onPause() { event("pause", "null"); super.onPause() }

    override fun onDestroy() {
        if (app.window == this) app.window = null
        web.destroy()
        super.onDestroy()
    }

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        enableEdgeToEdge()
        web.settings.textZoom = (newConfig.fontScale * 100).toInt()
        web.setBackgroundColor(getColor(R.color.page))
        js("window.__dark && __dark(${dark()})")
    }

    fun dark() = resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK == Configuration.UI_MODE_NIGHT_YES

    // ---------------------------------------------------------------- talking to the page

    private fun js(code: String) = app.ui.post { if (loaded) web.evaluateJavascript(code, null) else waiting += code }.let { }
    fun event(name: String, json: String) = js("__event(${JSONObject.quote(name)}, $json)")
    private fun reply(id: String, ok: Boolean, json: String) = js("__reply(${JSONObject.quote(id)}, $ok, ${json.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")})")
    private fun fail(id: String, e: Throwable) {
        val said = if (e is PyException) e.message.orEmpty() else "${e.javaClass.simpleName}: ${e.message}"
        reply(id, false, JSONObject.quote(said))
    }

    fun askToNotify() {
        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED)
            runCatching { askNotify.launch(android.Manifest.permission.POST_NOTIFICATIONS) }
    }

    inner class Calls {
        @JavascriptInterface fun dark() = this@MainActivity.dark()

        /** Everything the page asks for; the answer goes back through reply(). */
        @JavascriptInterface fun ask(id: String, what: String, json: String) {
            app.work.execute {
                try {
                    if (what.startsWith("py:")) {
                        reply(id, true, app.python.callAttr("_call", what.substring(3), json).toString())
                    } else {
                        val a = JSONObject(json)
                        app.ui.post { try { phone(id, what, a) } catch (e: Throwable) { fail(id, e) } }
                    }
                } catch (e: Throwable) { fail(id, e) }
            }
        }
    }

    private fun phone(id: String, what: String, a: JSONObject) {
        var answer = "null"
        when (what) {
            "ready" -> { loaded = true; web.evaluateJavascript(insets, null); waiting.forEach { web.evaluateJavascript(it, null) }; waiting.clear() }
            "copy" -> getSystemService(ClipboardManager::class.java).setPrimaryClip(ClipData.newPlainText("", a.getString("text")))
            "paste" -> answer = JSONObject.quote(getSystemService(ClipboardManager::class.java).primaryClip?.getItemAt(0)?.coerceToText(this)?.toString() ?: "")
            "open" -> startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(a.getString("url"))))
            "view" -> startActivity(Intent(Intent.ACTION_VIEW).setDataAndType(Uri.parse(a.getString("uri")), a.getString("mime")).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION))
            "awake" -> if (a.getBoolean("on")) window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON) else window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
            "share" -> {
                val send = Intent(Intent.ACTION_SEND).setType(a.optString("mime", "text/plain"))
                if (a.has("path")) send.putExtra(Intent.EXTRA_STREAM, FileProvider.getUriForFile(this, "$packageName.files", File(a.getString("path")))).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                else send.putExtra(Intent.EXTRA_TEXT, a.getString("text"))
                startActivity(Intent.createChooser(send, null))
            }
            "allow" -> {
                val names = a.getJSONArray("names").let { l -> Array(l.length()) { "android.permission." + l.getString(it) } }
                if (names.all { checkSelfPermission(it) == PackageManager.PERMISSION_GRANTED }) answer = "true"
                else { asking = id; askPermission.launch(names); return }
            }
            "pick" -> {
                picking = id
                val test = File(filesDir, "test-pick.json")        // (CI can't tap through the system's file picker)
                if (test.exists()) {
                    val list = JSONArray(test.readText())
                    return picked(List(list.length()) { Uri.fromFile(File(list.getString(it))) })
                }
                val types = a.getJSONArray("types").let { l -> Array(l.length()) { l.getString(it) } }
                if (a.optBoolean("many")) pickFiles.launch(types) else pickOne.launch(types)
                return
            }
            "save" -> { app.work.execute { try { reply(id, true, save(a).toString()) } catch (e: Throwable) { fail(id, e) } }; return }
            else -> error("The phone can't do \"$what\"")
        }
        reply(id, true, answer)
    }

    // ---------------------------------------------------------------- files

    private fun picked(uris: List<Uri>) {
        val id = picking ?: return
        picking = null
        app.work.execute {
            try { reply(id, true, bringIn(uris).toString()) } catch (e: Throwable) { fail(id, e) }
        }
    }

    /** Copies picked or shared files into the app, where Python can read them. */
    private fun bringIn(uris: List<Uri>): JSONArray {
        val out = JSONArray()
        uris.forEach { uri ->
            var name = uri.lastPathSegment?.substringAfterLast('/') ?: "file"
            var size = -1L
            if (uri.scheme == "content") contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE), null, null, null)?.use {
                if (it.moveToFirst()) {
                    it.getString(0)?.let { n -> name = n.replace('/', '_') }
                    if (!it.isNull(1)) size = it.getLong(1)
                }
            } else size = File(uri.path!!).length()
            val file = File(File(cacheDir, "picked/${System.nanoTime()}").apply { mkdirs() }, name)
            require(size <= 0 || cacheDir.usableSpace > size + 50_000_000) { "There isn't enough free space on the phone for $name." }
            var done = 0L
            var told = 0L
            (if (uri.scheme == "file") FileInputStream(uri.path!!) else contentResolver.openInputStream(uri))!!.use { from ->
                file.outputStream().use { to ->
                    val buffer = ByteArray(1 shl 18)
                    while (true) {
                        val n = from.read(buffer)
                        if (n < 0) break
                        to.write(buffer, 0, n)
                        done += n
                        val now = System.currentTimeMillis()
                        if (size > 20_000_000 && now - told > 200) { told = now; event("copying", """{"name":${JSONObject.quote(name)},"part":${done.toDouble() / size}}""") }
                    }
                }
            }
            if (told > 0) event("copying", "null")
            out.put(JSONObject().put("path", file.path).put("name", name).put("size", file.length()).put("mime", contentResolver.getType(uri) ?: mimeOf(name)))
        }
        return out
    }

    /** Puts a finished file where the person finds it: Movies, Pictures, Music or Download, in a folder with the app's name. */
    private fun save(a: JSONObject): JSONObject {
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

    private fun mimeOf(name: String) = MimeTypeMap.getSingleton().getMimeTypeFromExtension(name.substringAfterLast('.', "").lowercase()) ?: "application/octet-stream"

    /** Something another app sent here: text (a link) or files. */
    private fun take(intent: Intent?) {
        val uri: Uri? = when (intent?.action) {
            Intent.ACTION_SEND -> @Suppress("DEPRECATION") intent.getParcelableExtra(Intent.EXTRA_STREAM)
            Intent.ACTION_VIEW -> intent.data
            else -> return
        }
        if (uri != null) app.work.execute {
            runCatching { event("shared", JSONObject().put("files", bringIn(listOf(uri))).toString()) }
        } else intent.getStringExtra(Intent.EXTRA_TEXT)?.let { event("shared", JSONObject().put("text", it).toString()) }
    }

    // ---------------------------------------------------------------- the page's own files

    private inner class Client : WebViewClient() {
        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
            if (request.url.toString().startsWith("$HOME/")) return false
            if (request.isForMainFrame) runCatching { startActivity(Intent(Intent.ACTION_VIEW, request.url)) }
            return true
        }

        override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse? {
            val url = request.url
            if (url.host != "app.mcos") return null
            val path = url.path.orEmpty().removePrefix("/")
            return try {
                if (path.startsWith("~/")) fromPython(path.substring(2), url.encodedQuery.orEmpty(), request.requestHeaders["Range"])
                else {
                    val file = if (path.startsWith("kit/")) "web/$path" else "web/" + path
                    answer(200, webMime(path), assets.open(file))
                }
            } catch (e: Throwable) {
                answer(404, "text/plain", ByteArrayInputStream((e.message ?: "Not here").toByteArray()))
            }
        }

        override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
            recreate()      // (Android took the page's memory back)
            return true
        }
    }

    private fun webMime(path: String) = when (path.substringAfterLast('.')) {
        "js", "mjs" -> "text/javascript"
        "wasm" -> "application/wasm"
        "json" -> "application/json"
        else -> mimeOf(path)
    }

    private fun answer(code: Int, mime: String, body: InputStream, more: Map<String, String> = emptyMap()) = WebResourceResponse(
        mime.substringBefore(';'), if (mime.startsWith("text/") || mime.endsWith("json") || mime.contains("charset")) "utf-8" else null,
        code, if (code == 404) "Not Found" else if (code == 206) "Partial Content" else "OK", mapOf("Cache-Control" to "no-store") + more, body)

    /** https://app.mcos/~/NAME?...: phone_app.serve(NAME, {...}) answers with bytes or a file's path. */
    private fun fromPython(path: String, query: String, range: String?): WebResourceResponse {
        val r = app.python.callAttr("_serve", path, query)?.asList() ?: error("Not here")
        val mime = r[0].toString()
        val file = r[1]?.toString()
        if (file == null) return answer(200, mime, ByteArrayInputStream(r[2].toJava(ByteArray::class.java)))
        val f = File(file)
        val m = range?.let { Regex("bytes=(\\d+)-(\\d*)").find(it) } ?: return answer(200, mime, f.inputStream(), mapOf("Accept-Ranges" to "bytes", "Content-Length" to f.length().toString()))
        val from = m.groupValues[1].toLong()
        val to = m.groupValues[2].toLongOrNull()?.coerceAtMost(f.length() - 1) ?: (f.length() - 1)
        val part = object : java.io.FilterInputStream(FileInputStream(f).apply { channel.position(from) }) {
            var left = to - from + 1
            override fun read(): Int = if (left <= 0) -1 else super.read().also { if (it >= 0) left-- }
            override fun read(b: ByteArray, off: Int, len: Int): Int = if (left <= 0) -1 else super.read(b, off, minOf(len.toLong(), left).toInt()).also { if (it > 0) left -= it }
        }
        return answer(206, mime, part, mapOf("Accept-Ranges" to "bytes", "Content-Range" to "bytes $from-$to/${f.length()}", "Content-Length" to (to - from + 1).toString()))
    }

    private companion object { const val HOME = "https://app.mcos" }
}
