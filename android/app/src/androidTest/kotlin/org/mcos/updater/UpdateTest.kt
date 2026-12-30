// SPDX-License-Identifier: GPL-3.0-or-later
package org.mcos.updater

import android.content.Intent
import android.os.Build
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.By
import androidx.test.uiautomator.UiDevice
import androidx.test.uiautomator.Until
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.FixMethodOrder
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TestWatcher
import org.junit.runner.Description
import org.junit.runner.RunWith
import org.junit.runners.MethodSorters
import java.io.File
import java.util.regex.Pattern

/** Installs and updates the real Server Link releases on this phone (run by tools/test-android-updater.sh). */
@RunWith(AndroidJUnit4::class)
@FixMethodOrder(MethodSorters.NAME_ASCENDING)
class UpdateTest {
    private val link = "org.mcos.serverlink"
    private val phone = UiDevice.getInstance(InstrumentationRegistry.getInstrumentation())
    private val context = InstrumentationRegistry.getInstrumentation().targetContext
    private val sums = mapOf(
        "0.0.18" to "083d49c3d9e534a5938896ae232b1ceb4ce87d615f7dc489ec9ba6d33fb6146d",
        "0.0.19" to "b4bb4f68c23e75cb07b5e53684cfc831b41518616116fc72b36076270ed1c7f0",
        "0.0.20" to "2b03e284bb71aea92297a192366924c58da0fa7652d71e5e1d11b7e5dd8f65d5",
    )

    /** What the phone showed when a test failed. */
    @get:Rule
    val onFailure = object : TestWatcher() {
        override fun failed(e: Throwable, test: Description) = shot("failed-" + test.methodName)
    }

    @Before
    fun awake() {
        phone.wakeUp()
        phone.executeShellCommand("wm dismiss-keyguard")
    }

    private fun publish(version: String, sha: String = sums.getValue(version)) {
        val index = File(context.filesDir, "test-index.json")
        index.writeText("""{"android": [{"package": "$link", "name": "Server Link",
            "description": "Messages, files and a NAS with your own devices", "version": "$version", "size": 9348724, "sha256": "$sha",
            "url": "https://github.com/MCOperatingSystem/Server-Link/releases/download/v$version/server-link-$version.apk"}]}""")
        File(context.filesDir, "index-url").writeText("file://${index.path}")
    }

    private fun openUpdater() {
        // (no Home press first: on a slow phone it's handled after the start, and covers the app again)
        val open = App.app.icon().addFlags(Intent.FLAG_ACTIVITY_CLEAR_TASK)
        val opened = (1..3).any {
            phone.waitForIdle()
            context.startActivity(open)
            phone.wait(Until.hasObject(By.text("MCOS Updater")), 15000)
        }
        assertTrue("the updater didn't open", opened)
        phone.wait(Until.findObject(By.desc("Check for updates").enabled(true)), 10000).click()
    }

    private fun tap(text: String) {
        val button = phone.wait(Until.findObject(By.text(text)), 20000)
        assertNotNull("no \"$text\" button", button)
        button.click()
    }

    /** Android's own question. */
    private fun sayYes() {
        val yes = phone.wait(Until.findObject(By.res(Pattern.compile("android:id/button1|.*:id/ok_button")).enabled(true)), 90000)
        assertNotNull("Android didn't ask", yes)
        shot("android-asks")
        yes.click()
    }

    private fun installed(): String? = try {
        context.packageManager.getPackageInfo(link, 0).versionName
    } catch (e: Exception) {
        null
    }

    private fun waitFor(version: String) {
        val end = System.currentTimeMillis() + 120000
        while (installed() != version && System.currentTimeMillis() < end) Thread.sleep(300)
        assertEquals(version, installed())
        // (the new version shows a moment before Android is done and says so)
        while (App.app.status.isNotEmpty() && System.currentTimeMillis() < end) Thread.sleep(100)
        assertTrue("not done: ${App.app.status.toMap()}", App.app.status.isEmpty())
    }

    private fun shot(name: String) {
        Thread.sleep(700)
        val dir = File("/data/local/tmp/screens")
        phone.executeShellCommand("mkdir -p $dir")
        phone.executeShellCommand("screencap -p $dir/$name.png")
    }

    @Test
    fun a_installs() {
        publish("0.0.18")
        openUpdater()
        assertNotNull(phone.wait(Until.findObject(By.text("Install")), 20000))
        shot("1-not-installed")
        tap("Install")
        sayYes()
        waitFor("0.0.18")
        assertTrue(phone.wait(Until.hasObject(By.text("Everything's up to date")), 20000))
        shot("2-up-to-date")
    }

    @Test
    fun b_updatesWithOneTap() {
        publish("0.0.19")
        openUpdater()
        assertTrue(phone.wait(Until.hasObject(By.text("0.0.18 → 0.0.19")), 20000))
        shot("3-update-ready")
        tap("Update")
        // (it installed 0.0.18 itself, so Android 12 and newer don't ask)
        if (Build.VERSION.SDK_INT < 31) sayYes()
        waitFor("0.0.19")
        assertTrue(phone.wait(Until.hasObject(By.text("Open")), 60000))
    }

    @Test
    fun c_refusesADamagedFile() {
        publish("0.0.20", sha = "0".repeat(64))
        openUpdater()
        tap("Update")
        assertNotNull(phone.wait(Until.findObject(By.textStartsWith("The download was damaged")), 180000))
        shot("4-damaged")
        assertEquals("0.0.19", installed())
    }

    @Test
    fun d_updatesByItself() {
        publish("0.0.20")
        phone.pressHome()
        if (Build.VERSION.SDK_INT >= 31) {
            // Android allows one update without a question per app every 30 seconds, and
            // b_updatesWithOneTap just had one: too soon, and it asks
            Thread.sleep(35000)
            phone.executeShellCommand("cmd jobscheduler run -f org.mcos.updater ${CheckJob.INSTALL}")
            waitFor("0.0.20")
        } else {
            // it can't there: the regular look tells about it instead
            phone.executeShellCommand("cmd jobscheduler run -f org.mcos.updater ${CheckJob.LOOK}")
            phone.openNotification()
            assertTrue(phone.wait(Until.hasObject(By.text("Update ready")), 30000))
            shot("5-notification")
            phone.executeShellCommand("cmd statusbar collapse")
            assertTrue(phone.wait(Until.gone(By.text("Update ready")), 10000))
        }
    }

    /** Someone who got the APK from a web page before: Android asks once, then never again. */
    @Test
    fun e_takesOverAnAppInstalledByHand() {
        phone.executeShellCommand("pm uninstall $link")
        phone.executeShellCommand("pm install /data/local/tmp/server-link-0.0.18.apk")
        assertEquals("0.0.18", installed())
        publish("0.0.19")
        openUpdater()
        tap("Update")
        sayYes()
        waitFor("0.0.19")
        // (the new version shows a moment before Android is done with the install)
        assertTrue(phone.wait(Until.hasObject(By.text("Open")), 60000))
        assertEquals(Build.VERSION.SDK_INT >= 31, Installer.canBeQuiet(link))
    }

    /** Saying no isn't an error; the button comes back. */
    @Test
    fun f_sayingNo() {
        phone.executeShellCommand("pm uninstall $link")
        openUpdater()
        tap("Install")
        val no = phone.wait(Until.findObject(By.res(Pattern.compile("android:id/button2|.*:id/cancel_button"))), 90000)
        assertNotNull("Android didn't ask", no)
        no.click()
        assertNotNull(phone.wait(Until.findObject(By.text("Install")), 20000))
        assertEquals(null, installed())
    }

    /** Leaving while it downloads: Android's question is there on coming back, without another tap on Update. */
    @Test
    fun g_leavingTheApp() {
        phone.executeShellCommand("pm uninstall $link")
        phone.executeShellCommand("pm install /data/local/tmp/server-link-0.0.18.apk")
        publish("0.0.19")
        openUpdater()
        tap("Update")
        phone.pressHome()  // (before the question comes, or while it's there: both have to work)
        Thread.sleep(25000)
        assertEquals("0.0.18", installed())
        context.startActivity(App.app.icon())
        sayYes()
        waitFor("0.0.19")
        assertTrue(phone.wait(Until.hasObject(By.text("Open")), 60000))
    }

    /** The internet goes away for a while: the same tap still does it. */
    @Test
    fun h_internetDrops() {
        publish("0.0.20")
        openUpdater()
        try {
            phone.executeShellCommand("svc wifi disable")
            phone.executeShellCommand("svc data disable")
            Thread.sleep(3000)
            tap("Update")
            Thread.sleep(20000)
            assertEquals("0.0.19", installed())
        } finally {
            phone.executeShellCommand("svc wifi enable")
            phone.executeShellCommand("svc data enable")
        }
        if (Build.VERSION.SDK_INT < 31) sayYes()
        waitFor("0.0.20")
    }

    /** A download that was cut off goes on where it stopped. */
    @Test
    fun i_goesOnWhereItStopped() {
        val e = Entry(link, "Server Link", "", "0.0.18",
            "https://github.com/MCOperatingSystem/Server-Link/releases/download/v0.0.18/server-link-0.0.18.apk", 9348724, sums.getValue("0.0.18"))
        val whole = File("/data/local/tmp/server-link-0.0.18.apk").readBytes()
        val file = File(context.cacheDir, "apks/$link-${e.sha256.take(16)}.apk")
        file.parentFile!!.mkdirs()
        file.writeBytes(whole.copyOf(6_000_000))
        var first = -1f
        assertTrue(Download.get(e) { if (first < 0) first = it }.readBytes().contentEquals(whole))
        assertTrue("it started over ($first)", first > 0.6f)
        Download.forget(link)
    }
}
