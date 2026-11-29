package com.santo.remote.standalone

import android.app.AlarmManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import java.util.Calendar

/**
 * Local alarm schedule for the standalone console's daily assignments.
 *
 * The phone keeps its own copy of the console, so the desktop routine engine is
 * not available here. Each enabled task gets one repeating-by-hand alarm: the
 * receiver runs the task, then asks for the same local time tomorrow. Alarms
 * are cancelled and rebuilt whenever the list changes, and again on boot, so a
 * deleted or paused task cannot fire.
 *
 * The alarm is inexact but doze-tolerant (`setAndAllowWhileIdle`). Android may
 * deliver it shortly after the chosen time while the phone is asleep; that is
 * deliberate. An exact alarm would need a permission ordinary apps cannot grant
 * themselves, and a task that silently never fires is worse than one that runs
 * a few minutes late.
 */
object DailyTaskScheduler {
    private const val PREFS = "santo_daily_alarms"
    private const val KEY_IDS = "scheduled_ids"
    const val ACTION_DAILY = "com.santo.remote.standalone.DAILY_TASK"
    const val EXTRA_ID = "task_id"

    /** Accept a real wall-clock time only, and store it in a stable HH:MM form. */
    fun normalise(value: String): String? {
        val match = Regex("^(\\d{1,2}):(\\d{2})$").matchEntire(value.trim()) ?: return null
        val hour = match.groupValues[1].toIntOrNull() ?: return null
        val minute = match.groupValues[2].toIntOrNull() ?: return null
        if (hour !in 0..23 || minute !in 0..59) return null
        return hour.toString().padStart(2, '0') + ":" + minute.toString().padStart(2, '0')
    }

    /** Cancel every old alarm and rebuild the schedule from the stored tasks. */
    fun reschedule(context: Context) {
        val app = context.applicationContext
        val manager = app.getSystemService(Context.ALARM_SERVICE) as AlarmManager
        val alarms = app.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        for (id in alarms.getStringSet(KEY_IDS, emptySet()).orEmpty()) {
            manager.cancel(pending(app, id))
        }
        val keep = mutableSetOf<String>()
        val tasks = StandaloneRepository(app).dailyTasks()
        for (i in 0 until tasks.length()) {
            val task = tasks.optJSONObject(i) ?: continue
            val id = task.optString("id")
            val time = normalise(task.optString("time")) ?: continue
            if (id.isEmpty() || !task.optBoolean("enabled", true)) continue
            schedule(app, id, time)
            keep.add(id)
        }
        alarms.edit().putStringSet(KEY_IDS, keep).apply()
    }

    /** One alarm for one task. The receiver calls reschedule after it fires. */
    internal fun schedule(context: Context, id: String, time: String) {
        val clean = normalise(time) ?: return
        val app = context.applicationContext
        val manager = app.getSystemService(Context.ALARM_SERVICE) as AlarmManager
        val parts = clean.split(":")
        val hour = parts[0].toInt()
        val minute = parts[1].toInt()
        val now = Calendar.getInstance()
        val then = Calendar.getInstance().apply {
            set(Calendar.HOUR_OF_DAY, hour)
            set(Calendar.MINUTE, minute)
            set(Calendar.SECOND, 0)
            set(Calendar.MILLISECOND, 0)
        }
        if (!then.after(now)) then.add(Calendar.DAY_OF_YEAR, 1)
        manager.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, then.timeInMillis,
            pending(app, id))
    }

    private fun pending(context: Context, id: String): PendingIntent {
        val intent = Intent(context, DailyTaskReceiver::class.java)
            .setAction(ACTION_DAILY)
            .putExtra(EXTRA_ID, id)
        val flags = PendingIntent.FLAG_UPDATE_CURRENT or
            if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.M)
                PendingIntent.FLAG_IMMUTABLE else 0
        return PendingIntent.getBroadcast(context, requestCode(id), intent, flags)
    }

    /** Stable across restarts, so rescheduling cancels exactly the old alarm. */
    private fun requestCode(id: String): Int = Math.abs(id.hashCode() % 1_000_000)
}
