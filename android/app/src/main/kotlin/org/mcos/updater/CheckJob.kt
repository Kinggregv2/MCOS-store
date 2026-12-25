// SPDX-License-Identifier: GPL-3.0-or-later
package org.mcos.updater

import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.content.BroadcastReceiver
import android.content.ComponentName
import android.content.Context
import android.content.Intent

/**
 * Looks for updates by itself. LOOK (every few hours) tells about updates that need a tap;
 * INSTALL (while the phone isn't used, on Wi-Fi) installs the ones Android allows without asking.
 */
class CheckJob : JobService() {
    companion object {
        const val LOOK = 1
        const val INSTALL = 2
        private const val HOUR = 3600_000L

        fun schedule(context: Context) {
            val jobs = context.getSystemService(JobScheduler::class.java)
            val me = ComponentName(context, CheckJob::class.java)
            if (jobs.getPendingJob(LOOK) == null) jobs.schedule(JobInfo.Builder(LOOK, me)
                .setPeriodic(6 * HOUR).setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY).setPersisted(true).build())
            // (an update closes the app being updated, so never while someone is on the phone)
            if (jobs.getPendingJob(INSTALL) == null) jobs.schedule(JobInfo.Builder(INSTALL, me)
                .setPeriodic(6 * HOUR).setRequiredNetworkType(JobInfo.NETWORK_TYPE_UNMETERED)
                .setRequiresDeviceIdle(true).setPersisted(true).build())
        }
    }

    override fun onStartJob(params: JobParameters): Boolean {
        val app = App.app
        Thread {
            if (app.refresh() == null) {
                val updates = Catalog.onPhone(app, Catalog.savedList(app)).filter { it.hasUpdate }
                val (quiet, tap) = updates.partition { app.auto && Installer.canBeQuiet(it.app.id) }
                if (params.jobId == INSTALL) Installer.installQuietly(quiet.map { it.app })
                else if (tap.isNotEmpty() && !app.visible) app.notify(
                    if (tap.size == 1) "Update ready" else "${tap.size} updates ready", tap.joinToString { it.app.name })
            }
            jobFinished(params, false)
        }.start()
        return true
    }

    override fun onStopJob(params: JobParameters) = false
}

/** After this app updated itself: starting it is enough, App.onCreate does the rest. */
class ReplacedReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {}
}
