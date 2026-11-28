package com.santo.remote.standalone

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder

/**
 * Visible background operation for standalone tasks.
 *
 * A task starts this as a foreground service, so Android keeps the process alive
 * while a model answer and its phone tools finish after the user switches apps.
 * The persistent notification is the honest indicator: there is no hidden
 * background mode, and stopping the service stops the task's process priority.
 */
class SantoTaskService : Service() {
    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        startAsForeground()
        // The bridge restarts this for each task. A killed service must not be
        // silently recreated and left running with no task behind it.
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        stopForeground(STOP_FOREGROUND_REMOVE)
        super.onDestroy()
    }

    private fun startAsForeground() {
        val manager = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
            && manager.getNotificationChannel(CHANNEL) == null) {
            manager.createNotificationChannel(NotificationChannel(
                CHANNEL, "S.A.N.T.O background tasks", NotificationManager.IMPORTANCE_LOW))
        }

        val open = Intent(this, StandaloneActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP)
        val flags = PendingIntent.FLAG_UPDATE_CURRENT or
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) PendingIntent.FLAG_IMMUTABLE else 0
        val content = PendingIntent.getActivity(this, 0, open, flags)

        val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            Notification.Builder(this, CHANNEL)
        } else {
            @Suppress("DEPRECATION")
            Notification.Builder(this)
        }
        val notification: Notification = builder
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle("S.A.N.T.O is working")
            .setContentText("Running your task in the background. Tap to return to S.A.N.T.O.")
            .setContentIntent(content)
            .setOngoing(true)
            .build()

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(NOTIFICATION_ID, notification,
                ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
        } else {
            startForeground(NOTIFICATION_ID, notification)
        }
    }

    companion object {
        private const val CHANNEL = "santo_tasks"
        private const val NOTIFICATION_ID = 8137

        fun start(context: Context) {
            val intent = Intent(context, SantoTaskService::class.java)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                context.startForegroundService(intent)
            } else {
                context.startService(intent)
            }
        }

        fun stop(context: Context) {
            // stopService is valid from the background; sending a start command
            // with a STOP action is not on Android 8 and later.
            context.stopService(Intent(context, SantoTaskService::class.java))
        }
    }
}
