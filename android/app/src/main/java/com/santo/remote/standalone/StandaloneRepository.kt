package com.santo.remote.standalone

import android.content.Context
import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject
import java.io.File

/** Local, non-secret settings and conversation history for standalone mode. */
class StandaloneRepository(private val context: Context) {
    private val secure = SecureKeyStore(context)
    private val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    fun hasKey(): Boolean = secure.hasSecret()

    fun saveKey(value: String): Boolean = secure.saveSecret(value)

    fun loadKey(): String? = secure.loadSecret()

    fun keyError(): String = secure.lastError()

    /** Some phones have no RSA in AndroidKeyStore; disclose the weaker tier. */
    fun usesSoftwareFallback(): Boolean = secure.usesSoftwareFallback()

    fun clearKey() = secure.clearSecret()

    fun model(): String {
        val stored = prefs.getString(KEY_MODEL, DEFAULT_MODEL) ?: DEFAULT_MODEL
        return if (safeModel(stored)) stored else DEFAULT_MODEL
    }

    fun selectModel(value: String): Boolean {
        val clean = value.trim()
        if (!safeModel(clean)) return false
        prefs.edit().putString(KEY_MODEL, clean).apply()
        return true
    }

    /**
     * Pinned names plus names returned by the live model list. The regex keeps
     * the value safe to use as one URL path segment; without it a bad key check
     * could otherwise strand the app on a model it can never call.
     */
    private fun safeModel(value: String): Boolean =
        value.length <= 80 && value.matches(Regex("gemini-[A-Za-z0-9._-]+"))

    fun muted(): Boolean = prefs.getBoolean(KEY_MUTED, false)

    fun setMuted(value: Boolean) {
        prefs.edit().putBoolean(KEY_MUTED, value).apply()
    }

    fun history(): List<ChatMessage> {
        val raw = prefs.getString(KEY_HISTORY, null) ?: return emptyList()
        return try {
            val array = JSONArray(raw)
            val result = mutableListOf<ChatMessage>()
            for (i in 0 until array.length()) {
                val item = array.optJSONObject(i) ?: continue
                val role = item.optString("role")
                val text = item.optString("text")
                if ((role == "user" || role == "assistant") && text.isNotBlank()) {
                    result.add(ChatMessage(role, text, item.optLong("ts", System.currentTimeMillis())))
                }
            }
            result.takeLast(HISTORY_LIMIT)
        } catch (_: JSONException) {
            prefs.edit().remove(KEY_HISTORY).apply()
            emptyList()
        }
    }

    fun append(role: String, text: String) {
        val item = JSONObject()
            .put("role", if (role == "assistant") "assistant" else "user")
            .put("text", text.take(MAX_STORED_CHARS))
            .put("ts", System.currentTimeMillis())
        val current = JSONArray()
        for (message in history().takeLast(HISTORY_LIMIT - 1)) {
            current.put(JSONObject()
                .put("role", message.role)
                .put("text", message.text)
                .put("ts", message.ts))
        }
        current.put(item)
        prefs.edit().putString(KEY_HISTORY, current.toString()).apply()
    }

    fun clearHistory() = prefs.edit().remove(KEY_HISTORY).apply()

    // ── Optional local model and offline speech ──────────────────────────

    fun localEndpoint(): String = prefs.getString(KEY_LOCAL_ENDPOINT, "").orEmpty()

    fun setLocalEndpoint(value: String) {
        prefs.edit().putString(KEY_LOCAL_ENDPOINT, value.trim().take(500)).apply()
    }

    fun localModel(): String = prefs.getString(KEY_LOCAL_MODEL, "").orEmpty()

    fun setLocalModel(value: String) {
        prefs.edit().putString(KEY_LOCAL_MODEL, value.trim().take(120)).apply()
    }

    fun preferLocal(): Boolean = prefs.getBoolean(KEY_PREFER_LOCAL, false)

    fun setPreferLocal(value: Boolean) {
        prefs.edit().putBoolean(KEY_PREFER_LOCAL, value).apply()
    }

    fun localReady(): Boolean = preferLocal()
            && localEndpoint().isNotBlank() && localModel().isNotBlank()

    fun offlineSpeech(): Boolean = prefs.getBoolean(KEY_OFFLINE_SPEECH, true)

    fun setOfflineSpeech(value: Boolean) {
        prefs.edit().putBoolean(KEY_OFFLINE_SPEECH, value).apply()
    }

    // ── Stark Console data, kept on this phone ────────────────────────────

    private fun arrayPref(key: String): JSONArray {
        val raw = prefs.getString(key, null) ?: return JSONArray()
        return try { JSONArray(raw) } catch (_: JSONException) { JSONArray() }
    }

    private fun saveArray(key: String, value: JSONArray) {
        prefs.edit().putString(key, value.toString()).apply()
    }

    fun dailyTasks(): JSONArray = arrayPref(KEY_DAILY)

    fun dailyTask(id: String): JSONObject? {
        val items = dailyTasks()
        for (i in 0 until items.length()) {
            val item = items.optJSONObject(i) ?: continue
            if (item.optString("id") == id) return item
        }
        return null
    }

    fun addDailyTask(goal: String, time: String): JSONObject {
        val item = JSONObject()
            .put("id", System.currentTimeMillis().toString())
            .put("goal", goal.take(500))
            .put("time", time.take(5))
            .put("enabled", true)
            .put("runs", 0)
        val items = dailyTasks()
        items.put(item)
        saveArray(KEY_DAILY, items)
        return item
    }

    fun updateDailyTask(id: String, enabled: Boolean, ran: Boolean): Boolean {
        val items = dailyTasks()
        for (i in 0 until items.length()) {
            val item = items.optJSONObject(i) ?: continue
            if (item.optString("id") != id) continue
            item.put("enabled", enabled)
            if (ran) item.put("runs", item.optInt("runs") + 1)
            saveArray(KEY_DAILY, items)
            return true
        }
        return false
    }

    fun deleteDailyTask(id: String): Boolean {
        val items = dailyTasks()
        val keep = JSONArray()
        var removed = false
        for (i in 0 until items.length()) {
            val item = items.optJSONObject(i) ?: continue
            if (item.optString("id") == id) removed = true else keep.put(item)
        }
        if (removed) saveArray(KEY_DAILY, keep)
        return removed
    }

    fun consoleNotes(): JSONArray = arrayPref(KEY_NOTES)

    fun addConsoleNote(title: String, text: String): JSONObject {
        val item = JSONObject()
            .put("id", System.currentTimeMillis().toString())
            .put("title", title.take(120))
            .put("text", text.take(12_000))
            .put("created", System.currentTimeMillis())
        val items = consoleNotes()
        items.put(item)
        saveArray(KEY_NOTES, items)
        return item
    }

    fun deleteConsoleNote(id: String): Boolean {
        val items = consoleNotes()
        val keep = JSONArray()
        var removed = false
        for (i in 0 until items.length()) {
            val item = items.optJSONObject(i) ?: continue
            if (item.optString("id") == id) removed = true else keep.put(item)
        }
        if (removed) saveArray(KEY_NOTES, keep)
        return removed
    }

    /** A plain-language record of what the assistant actually did. */
    fun workLog(): JSONArray = arrayPref(KEY_WORKLOG)

    fun recordWork(title: String, detail: String, status: String, result: String,
                   steps: JSONArray = JSONArray()): JSONObject {
        val item = JSONObject()
            .put("id", System.currentTimeMillis().toString() + "-" + (Math.random() * 1_000_000).toInt())
            .put("title", title.take(160))
            .put("detail", detail.take(2_000))
            .put("steps", steps)
            .put("status", if (status in setOf("running", "done", "failed")) status else "done")
            .put("result", result.take(2_000))
            .put("created", System.currentTimeMillis())
            .put("updated", System.currentTimeMillis())
        val items = workLog()
        items.put(item)
        val keep = JSONArray()
        for (i in maxOf(0, items.length() - WORK_LIMIT) until items.length()) {
            items.optJSONObject(i)?.let { keep.put(it) }
        }
        saveArray(KEY_WORKLOG, keep)
        return item
    }

    fun updateWork(id: String, status: String, result: String, extraStep: String = ""): Boolean {
        val items = workLog()
        var changed = false
        for (i in 0 until items.length()) {
            val item = items.optJSONObject(i) ?: continue
            if (item.optString("id") != id) continue
            item.put("status", if (status in setOf("running", "done", "failed")) status else "done")
            if (result.isNotBlank()) item.put("result", result.take(2_000))
            if (extraStep.isNotBlank()) {
                val steps = item.optJSONArray("steps") ?: JSONArray()
                steps.put(extraStep.take(400))
                item.put("steps", steps)
            }
            item.put("updated", System.currentTimeMillis())
            changed = true
        }
        if (changed) saveArray(KEY_WORKLOG, items)
        return changed
    }

    fun clearWorkLog() {
        prefs.edit().remove(KEY_WORKLOG).apply()
    }

    /** A readable markdown report saved in the app's own S.A.N.T.O folder. */
    fun writeReport(title: String, body: String): String {
        val dir = File(context.getExternalFilesDir(null), "santo/reports").apply { mkdirs() }
        val stamp = System.currentTimeMillis()
        val safe = title.replace(Regex("[^A-Za-z0-9._-]+"), "-").take(60).trim('-')
            .ifBlank { "report" }
        val file = File(dir, "$safe-$stamp.md")
        file.writeText("# ${title.take(200)}\n\nSaved by S.A.N.T.O on this phone at $stamp.\n\n"
            + body.take(60_000) + "\n", Charsets.UTF_8)
        return file.absolutePath
    }

    fun consoleState(): JSONObject = JSONObject()
        .put("dailyTasks", dailyTasks())
        .put("notes", consoleNotes())
        .put("workLog", workLog())
        .put("airGestures", JSONObject().put("enabled", prefs.getBoolean(KEY_AIR_GESTURES, false)))
        .put("local", JSONObject()
            .put("endpoint", localEndpoint())
            .put("model", localModel())
            .put("prefer", preferLocal())
            .put("ready", localReady()))
        .put("offlineSpeech", offlineSpeech())

    fun setAirGestureEnabled(value: Boolean) {
        prefs.edit().putBoolean(KEY_AIR_GESTURES, value).apply()
    }

    fun airGestureEnabled(): Boolean = prefs.getBoolean(KEY_AIR_GESTURES, false)

    fun status(): JSONObject = JSONObject()
        .put("ok", true)
        .put("hasKey", hasKey())
        .put("model", model())
        .put("muted", muted())
        .put("standalone", true)
        .put("models", JSONArray(MODELS))
        .put("local", JSONObject()
            .put("endpoint", localEndpoint())
            .put("model", localModel())
            .put("prefer", preferLocal())
            .put("ready", localReady()))
        .put("offlineSpeech", offlineSpeech())

    private companion object {
        const val PREFS = "santo_standalone"
        const val KEY_MODEL = "model"
        const val KEY_MUTED = "muted"
        const val KEY_HISTORY = "history"
        const val KEY_DAILY = "console_daily"
        const val KEY_NOTES = "console_notes"
        const val KEY_AIR_GESTURES = "air_gestures"
        const val KEY_LOCAL_ENDPOINT = "local_endpoint"
        const val KEY_LOCAL_MODEL = "local_model"
        const val KEY_PREFER_LOCAL = "prefer_local"
        const val KEY_OFFLINE_SPEECH = "offline_speech"
        const val KEY_WORKLOG = "worklog"
        const val DEFAULT_MODEL = "gemini-3.5-flash-lite"
        const val HISTORY_LIMIT = 80
        const val WORK_LIMIT = 80
        const val MAX_STORED_CHARS = 12_000
        val MODELS = GeminiClient.MODELS
    }
}
