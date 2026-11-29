package com.santo.remote.standalone

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Build
import java.util.concurrent.Executors

/**
 * Runs a daily assignment at its chosen local time, with no desktop involved.
 *
 * The receiver records the run and puts the goal into local chat history before
 * doing anything else, so a failed model call cannot erase the fact that the
 * task fired. With a saved key it asks the model for the result and updates the
 * visible notification and the conversation. The result is never invented: a
 * missing key or a failed call is reported as such.
 */
class DailyTaskReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val app = context.applicationContext
        if (intent.action == Intent.ACTION_BOOT_COMPLETED ||
            intent.action == ACTION_LOCKED_BOOT) {
            DailyTaskScheduler.reschedule(app)
            return
        }
        if (intent.action != DailyTaskScheduler.ACTION_DAILY) return
        val id = intent.getStringExtra(DailyTaskScheduler.EXTRA_ID) ?: return
        val repository = StandaloneRepository(app)
        val task = repository.dailyTask(id) ?: return
        if (!task.optBoolean("enabled", true)) return
        val goal = task.optString("goal").trim()
        if (goal.isEmpty()) return

        val pending = goAsync()
        repository.updateDailyTask(id, true, true)
        repository.append("user", "[DAILY " + task.optString("time") + "] " + goal)
        notify(app, "Daily task: $goal", "Started at " + task.optString("time") + ".")
        DailyTaskScheduler.reschedule(app)

        val key = repository.loadKey()
        val model = repository.model()
        val workId = repository.recordWork("Daily task", goal, "running", "",
            org.json.JSONArray().put("Scheduled local time: " + task.optString("time")))
            .optString("id", "")
        WORKER.execute {
            try {
                val answer: String
                val engine: String
                when {
                    repository.localReady() -> {
                        val reply = LocalModelClient().reply(repository.localEndpoint(),
                            repository.localModel(), goal, emptyList())
                        answer = reply.text
                        engine = "local model ${reply.model}"
                    }
                    !key.isNullOrBlank() -> {
                        val reply = GeminiClient(key).generate(goal, emptyList(), model)
                        answer = reply.text
                        engine = reply.model
                    }
                    else -> {
                        answer = "Add a Gemini key or set up a local model in S.A.N.T.O so this task can answer."
                        engine = "no model configured"
                    }
                }
                repository.append("assistant", answer)
                val report = repository.writeReport("Daily task: $goal",
                    "Scheduled time: ${task.optString("time")}\nEngine: $engine\n\nResult:\n$answer")
                repository.updateWork(workId, if (engine == "no model configured") "failed" else "done",
                    answer.take(2_000), "Report saved: $report")
                notify(app, "Daily task: $goal", answer.take(180))
            } catch (e: Exception) {
                val message = "Could not run: " + (e.message ?: "unknown error")
                repository.updateWork(workId, "failed", message.take(2_000))
                notify(app, "Daily task: $goal", message.take(180))
            } finally {
                pending.finish()
            }
        }
    }

    private fun notify(context: Context, title: String, body: String) {
        val manager = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O &&
            manager.getNotificationChannel(CHANNEL) == null) {
            manager.createNotificationChannel(NotificationChannel(
                CHANNEL, "S.A.N.T.O daily tasks", NotificationManager.IMPORTANCE_DEFAULT))
        }
        val open = Intent(context, StandaloneActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP)
        val flags = PendingIntent.FLAG_UPDATE_CURRENT or
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) PendingIntent.FLAG_IMMUTABLE else 0
        val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            Notification.Builder(context, CHANNEL)
        } else {
            @Suppress("DEPRECATION")
            Notification.Builder(context)
        }
        val notification: Notification = builder
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle(title.take(120))
            .setContentText(body)
            .setContentIntent(PendingIntent.getActivity(context, 0, open, flags))
            .setAutoCancel(true)
            .build()
        @Suppress("MissingPermission")
        manager.notify(NOTIFICATION_ID, notification)
    }

    private companion object {
        const val ACTION_LOCKED_BOOT = "android.intent.action.LOCKED_BOOT_COMPLETED"
        const val CHANNEL = "santo_daily"
        const val NOTIFICATION_ID = 8231
        val WORKER = Executors.newSingleThreadExecutor { r ->
            Thread(r, "santo-daily-task")
        }
    }
}
