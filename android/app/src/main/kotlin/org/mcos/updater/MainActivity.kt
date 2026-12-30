// SPDX-License-Identifier: GPL-3.0-or-later
package org.mcos.updater

import android.content.Intent
import android.content.pm.PackageManager
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.text.format.DateUtils
import android.text.format.Formatter
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.animateContentSize
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material3.Button
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp

class MainActivity : ComponentActivity() {
    private val app get() = App.app
    /** The apps that had an update when the list was last looked at: they keep their place at the top
     *  while others finish, so a button never moves away under a finger. */
    private var onTop by mutableStateOf<Set<String>>(emptySet())
    private var allowed by mutableStateOf(true)
    private var canNotify by mutableStateOf(true)
    private val askNotify = registerForActivityResult(ActivityResultContracts.RequestPermission()) { canNotify = it || !shouldAskNotify() }

    /** Looks again by itself once the internet is back. */
    private val network = object : ConnectivityManager.NetworkCallback() {
        override fun onCapabilitiesChanged(network: Network, now: NetworkCapabilities) {
            if (now.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED))
                app.main.post { if (app.problem != null) app.check() }
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent { Look { Screen() } }
    }

    override fun onResume() {
        super.onResume()
        app.visible = true
        app.clearNotification()
        app.look()
        allowed = packageManager.canRequestPackageInstalls()
        canNotify = !shouldAskNotify()
        Installer.cameBack()
        if (allowed) Installer.goOn()
        if (app.status.isEmpty()) onTop = app.items.filter { it.hasUpdate }.map { it.app.id }.toSet()
        if (System.currentTimeMillis() - app.checkedAt > 60_000) app.check()
        getSystemService(ConnectivityManager::class.java).registerDefaultNetworkCallback(network)
    }

    override fun onPause() {
        super.onPause()
        getSystemService(ConnectivityManager::class.java).unregisterNetworkCallback(network)
        app.visible = false
    }

    override fun onStop() {
        super.onStop()
        Installer.leaving()  // (the question itself only pauses this screen)
    }

    private fun shouldAskNotify() = Build.VERSION.SDK_INT >= 33 &&
        checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED

    private fun install(apps: List<Entry>) {
        if (allowed) Installer.install(apps) else {
            Wanted.add(apps.map { it.id })  // (goes on in onResume, once it's allowed)
            startActivity(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:$packageName")))
        }
    }

    private fun open(id: String) {
        packageManager.getLaunchIntentForPackage(id)?.let { startActivity(it) }
    }

    @OptIn(ExperimentalMaterial3Api::class)
    @Composable
    private fun Screen() {
        val here = app.items.filter { it.installed != null }
        val more = app.items.filter { it.installed == null }
        val updates = here.filter { it.hasUpdate }
        LaunchedEffect(updates.map { it.app.id }) { onTop = onTop + updates.map { it.app.id } }
        Scaffold(
            containerColor = MaterialTheme.colorScheme.background,
        ) { pad ->
            PullToRefreshBox(isRefreshing = app.checking, onRefresh = { app.check() }, modifier = Modifier.padding(pad).fillMaxSize()) {
                LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(16.dp, 4.dp, 16.dp, 24.dp),
                    verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    item {
                        Row(Modifier.fillMaxWidth().padding(start = 4.dp, top = 12.dp, bottom = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                            Text("MCOS Updater", Modifier.weight(1f), style = MaterialTheme.typography.headlineLarge, fontWeight = FontWeight.Bold)
                            IconButton(onClick = { app.check() }, enabled = !app.checking) {
                                Icon(Icons.Filled.Refresh, contentDescription = "Check for updates")
                            }
                        }
                    }
                    item { Summary(updates) }
                    if (!allowed) item {
                        Note("Let MCOS Updater install apps", "Android asks for this once. Turn on \"Allow from this source\".", "Allow") { install(emptyList()) }
                    }
                    items(here.sortedByDescending { it.hasUpdate || it.app.id in onTop }, key = { it.app.id }) { AppCard(it) }
                    if (more.isNotEmpty()) item { Heading("Get more") }
                    items(more, key = { it.app.id }) { AppCard(it) }
                    item { Heading("Settings") }
                    item { AutoUpdate() }
                    if (!canNotify) item {
                        Note("Know when there's an update", "Get a notification when an update needs a tap.", "Turn on") {
                            askNotify.launch(android.Manifest.permission.POST_NOTIFICATIONS)
                        }
                    }
                }
            }
        }
    }

    /** The answer to "is everything up to date?", at the top. */
    @Composable
    private fun Summary(updates: List<Item>) {
        val c = MaterialTheme.colorScheme
        val waiting = updates.filter { !Installer.busy(app.status[it.app.id]) }
        Surface(color = if (updates.isEmpty()) c.surfaceContainer else c.primaryContainer, shape = RoundedCornerShape(24.dp)) {
            Row(Modifier.fillMaxWidth().padding(20.dp), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(when {
                        app.items.isEmpty() -> if (app.checking) "Looking for apps…" else "Nothing to show yet"
                        updates.isEmpty() -> "Everything's up to date"
                        updates.size == 1 -> "1 update ready"
                        else -> "${updates.size} updates ready"
                    }, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.SemiBold)
                    Text(app.problem ?: if (app.checkedAt == 0L) "" else {
                        val ago = System.currentTimeMillis() - app.checkedAt
                        "Checked " + if (ago < 60_000) "just now" else DateUtils.getRelativeTimeSpanString(app.checkedAt).toString()
                    }, style = MaterialTheme.typography.bodyMedium, color = if (app.problem != null) c.error else c.onSurfaceVariant)
                }
                if (updates.size > 1 && waiting.isNotEmpty()) {
                    Spacer(Modifier.width(12.dp))
                    Button(onClick = { install(waiting.map { it.app }) }) { Text("Update all") }
                }
            }
        }
    }

    @Composable
    private fun AppCard(item: Item) {
        val c = MaterialTheme.colorScheme
        val e = item.app
        val status = app.status[e.id]
        Surface(color = c.surfaceContainer, shape = RoundedCornerShape(24.dp)) {
            Column(Modifier.fillMaxWidth().animateContentSize().padding(16.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    AppIcon(item)
                    Spacer(Modifier.width(14.dp))
                    Column(Modifier.weight(1f)) {
                        Text(e.name, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
                        Text(when {
                            item.installed == null -> e.description
                            item.hasUpdate -> "${item.installed} → ${e.version}"
                            else -> "Version ${item.installed}"
                        }, style = MaterialTheme.typography.bodyMedium, color = c.onSurfaceVariant, maxLines = 2, overflow = TextOverflow.Ellipsis)
                    }
                    Spacer(Modifier.width(10.dp))
                    when {
                        Installer.busy(status) -> {}
                        status is Status.NeedsOk -> Button(onClick = { Installer.ask(e.id, status.question) }) { Text("Finish") }
                        status is Status.Failed && status.otherKey -> FilledTonalButton(onClick = {
                            app.status.remove(e.id)
                            startActivity(Intent(Intent.ACTION_DELETE, Uri.parse("package:${e.id}")))
                        }) { Text("Remove") }
                        item.hasUpdate -> Button(onClick = { install(listOf(e)) }) { Text("Update") }
                        item.installed == null -> Button(onClick = { install(listOf(e)) }) { Text("Install") }
                        e.id != packageName -> FilledTonalButton(onClick = { open(e.id) }) { Text("Open") }
                    }
                }
                when (status) {
                    is Status.Downloading -> Progress("Downloading ${(status.part * 100).toInt()}% of ${Formatter.formatShortFileSize(this@MainActivity, e.size)}", status.part)
                    Status.Installing -> Progress("Installing…", null)
                    Status.Waiting -> Progress("Waiting for the others…", null)
                    is Status.Failed -> Text(status.why, Modifier.padding(top = 10.dp), color = if (status.mild) c.onSurfaceVariant else c.error, style = MaterialTheme.typography.bodyMedium)
                    else -> {}
                }
            }
        }
    }

    @Composable
    private fun Progress(text: String, part: Float?) {
        Spacer(Modifier.height(14.dp))
        if (part == null) LinearProgressIndicator(Modifier.fillMaxWidth())
        else LinearProgressIndicator(progress = { part }, modifier = Modifier.fillMaxWidth())
        Text(text, Modifier.padding(top = 6.dp), style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }

    /** The installed app's own icon; before that, its first letter. */
    @Composable
    private fun AppIcon(item: Item) {
        val c = MaterialTheme.colorScheme
        val shape = RoundedCornerShape(14.dp)
        val icon = remember(item.app.id, item.installed) {
            if (item.installed == null) null else try {
                val d = packageManager.getApplicationIcon(item.app.id)
                val px = (52 * resources.displayMetrics.density).toInt()
                android.graphics.Bitmap.createBitmap(px, px, android.graphics.Bitmap.Config.ARGB_8888).also {
                    d.setBounds(0, 0, px, px)
                    d.draw(android.graphics.Canvas(it))
                }.asImageBitmap()
            } catch (e: Exception) {
                null
            }
        }
        if (icon != null) Image(icon, contentDescription = null, modifier = Modifier.size(52.dp).clip(shape))
        else Box(Modifier.size(52.dp).clip(shape).background(c.primaryContainer), contentAlignment = Alignment.Center) {
            Text(item.app.name.take(1), style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold, color = c.onPrimaryContainer)
        }
    }

    @Composable
    private fun AutoUpdate() {
        Surface(color = MaterialTheme.colorScheme.surfaceContainer, shape = RoundedCornerShape(24.dp)) {
            Row(Modifier.fillMaxWidth().toggleable(app.auto, role = Role.Switch) { app.changeAuto(it) }.padding(16.dp),
                verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("Update by itself", style = MaterialTheme.typography.titleMedium)
                    Text(if (Build.VERSION.SDK_INT >= 31) "On Wi-Fi, while you're not using the phone" else "This Android version always asks first",
                        style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                Spacer(Modifier.width(12.dp))
                Switch(checked = app.auto && Build.VERSION.SDK_INT >= 31, onCheckedChange = null, enabled = Build.VERSION.SDK_INT >= 31)
            }
        }
    }

    @Composable
    private fun Note(title: String, text: String, button: String, onClick: () -> Unit) {
        Surface(color = MaterialTheme.colorScheme.surfaceContainer, shape = RoundedCornerShape(24.dp)) {
            Row(Modifier.fillMaxWidth().padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(title, style = MaterialTheme.typography.titleMedium)
                    Text(text, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                Spacer(Modifier.width(12.dp))
                Button(onClick = onClick) { Text(button) }
            }
        }
    }

    @Composable
    private fun Heading(text: String) = Text(text, Modifier.padding(start = 4.dp, top = 14.dp),
        style = MaterialTheme.typography.titleSmall, color = MaterialTheme.colorScheme.primary)
}

/** The same colours as Server Link's phone app, light or dark with the phone. */
@Composable
private fun Look(content: @Composable () -> Unit) {
    val colors = if (isSystemInDarkTheme()) darkColorScheme(
        primary = Color(0xFF3DDC97), onPrimary = Color(0xFF00281A), primaryContainer = Color(0xFF0F3D2E), onPrimaryContainer = Color(0xFFB9F5DA),
        secondaryContainer = Color(0xFF242D39), onSecondaryContainer = Color(0xFFE4E9EF),
        background = Color(0xFF0B0F14), onBackground = Color(0xFFE4E9EF), surface = Color(0xFF0B0F14), onSurface = Color(0xFFE4E9EF),
        onSurfaceVariant = Color(0xFF8C97A5), surfaceContainer = Color(0xFF11161D), surfaceContainerHigh = Color(0xFF1A212B),
        surfaceContainerHighest = Color(0xFF1A212B), outline = Color(0xFF8C97A5),
    ) else lightColorScheme(
        primary = Color(0xFF0E9F6E), onPrimary = Color.White, primaryContainer = Color(0xFFCDF3E2), onPrimaryContainer = Color(0xFF00382A),
        secondaryContainer = Color(0xFFE6EAF0), onSecondaryContainer = Color(0xFF1B222B),
        background = Color(0xFFF3F5F8), onBackground = Color(0xFF141A21), surface = Color(0xFFF3F5F8), onSurface = Color(0xFF141A21),
        onSurfaceVariant = Color(0xFF5B6675), surfaceContainer = Color.White, surfaceContainerHigh = Color.White,
        surfaceContainerHighest = Color(0xFFE1E6EC), outline = Color(0xFF7A8594),
    )
    MaterialTheme(colorScheme = colors, content = content)
}
