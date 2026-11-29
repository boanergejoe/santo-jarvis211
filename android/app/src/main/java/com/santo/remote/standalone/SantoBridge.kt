package com.santo.remote.standalone

import android.Manifest
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Handler
import android.os.Looper
import android.webkit.JavascriptInterface
import android.webkit.WebView
import com.santo.remote.MainActivity
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger

/**
 * Native bridge for standalone mode.
 *
 * JavaScript can ask for a model answer, local history, settings, phone
 * permissions and voice actions. It never receives the API key. Privileged
 * phone actions run in [PhoneTools], which checks Android permissions; the
 * irreversible ones also wait for an on-screen Allow / Deny from the user.
 */
class SantoBridge(
    private val activity: Activity,
    private val web: WebView,
    private val repository: StandaloneRepository
) {
    private val main = Handler(Looper.getMainLooper())
    private val modelThread = Executors.newSingleThreadExecutor { r ->
        Thread(r, "santo-standalone-model")
    }
    private val app = activity.applicationContext
    private val tools = PhoneTools(activity)
    private val voice = StandaloneVoice(activity) { payload -> fire("__santoVoice", payload) }
    private val gestureCount = AtomicInteger()
    private val air = AirGestureService(app) { gesture, duration, action ->
        main.post {
            fire("__santoAirGesture", JSONObject()
                .put("gesture", gesture)
                .put("durationMs", duration)
                .put("action", action)
                .put("count", gestureCount.incrementAndGet()))
        }
    }
    private val confirmations = ConcurrentHashMap<String, Confirmation>()
    private val seq = AtomicInteger()
    private val activeTasks = AtomicInteger()
    // Only a key that passed the live check may be written. JavaScript is
    // untrusted code inside this WebView: it must not be able to skip the
    // verification step by calling setKey directly.
    @Volatile private var validatedKey: String = ""

    init {
        // A saved arm preference must survive a restart; otherwise the console
        // says gestures are armed while the sensor listener is gone.
        if (repository.airGestureEnabled()) air.start()
        voice.setOffline(repository.offlineSpeech())
    }

    private class Confirmation(val latch: CountDownLatch, val answer: AtomicBoolean)

    private enum class Approval { ALLOW, DENY, UNAVAILABLE }

    @JavascriptInterface
    fun status(): String = okJson()
        .put("state", repository.status()
            .put("permissions", tools.permissionStatus())
            .put("speech", voice.speechStatus())
            .put("toolCount", tools.descriptors().length()))
        .toString()

    @JavascriptInterface
    fun history(): String {
        val array = JSONArray()
        for (message in repository.history()) {
            array.put(JSONObject()
                .put("role", message.role)
                .put("text", message.text)
                .put("ts", message.ts))
        }
        return array.toString()
    }

    @JavascriptInterface
    fun setKey(value: String): String {
        val key = value.trim()
        val verified = validatedKey.isNotEmpty() && key == validatedKey
        if (!verified) {
            return json(false, "Check this key first before saving it.")
                .put("hasKey", repository.hasKey())
                .toString()
        }
        // checkKey has already stored it natively. Re-saving is redundant, but
        // the round trip must still report the truth rather than a guess.
        val hasKey = repository.hasKey()
        val saved = hasKey || repository.saveKey(key)
        val message = if (saved) "Key saved on this device."
        else "That key could not be saved. ${redact(repository.keyError(), key)}"
        return json(saved, message.trim())
            .put("hasKey", repository.hasKey())
            .toString()
    }

    /**
     * Save as soon as the user finishes entering a key. This is deliberately
     * independent of the live check: a connection problem must never leave a
     * pasted key lost when the field is cleared. The check still runs from the
     * SAVE KEY button and reports what Gemini actually said.
     */
    @JavascriptInterface
    fun saveKeyNow(value: String): String {
        val key = value.trim().take(200)
        if (key.isEmpty()) return json(false, "Paste a Gemini API key first.").toString()
        if (!repository.saveKey(key)) {
            return json(false, ("That key could not be saved. "
                + redact(repository.keyError(), key)).trim())
                .put("hasKey", repository.hasKey())
                .toString()
        }
        validatedKey = key
        val note = if (repository.usesSoftwareFallback())
            " This phone's Keystore has no RSA, so the key is encrypted with a device-local key instead."
        else ""
        return json(true, "Key saved on this phone." + note).put("hasKey", true).toString()
    }

    @JavascriptInterface
    fun hasKey(): String = json(true).put("hasKey", repository.hasKey()).toString()

    /** Live check made before a new key is accepted, so a bad key is rejected at once. */
    @JavascriptInterface
    fun checkKey(value: String, requestId: String) {
        val id = cleanId(requestId)
        val key = value.trim().take(200)
        if (key.isEmpty()) {
            result(id, json(false, "Paste a Gemini API key first.").put("valid", false))
            return
        }
        modelThread.execute {
            try {
                val validation = GeminiClient(key).validate(repository.model())
                // Persist natively: the JS round trip must never be the only
                // thing between a working key and a phone that can use it.
                if (!repository.saveKey(key)) {
                    result(id, json(false, ("That key could not be saved. "
                        + redact(repository.keyError(), key)).trim())
                        .put("valid", false).put("verified", false).put("hasKey", false))
                    return@execute
                }
                validatedKey = key
                repository.selectModel(validation.model)
                val payload = json(true)
                    .put("valid", validation.verified)
                    .put("verified", validation.verified)
                    .put("hasKey", true)
                    .put("model", repository.model())
                val fallbackNote = if (repository.usesSoftwareFallback())
                    "This phone's Keystore has no RSA, so the key is encrypted with a device-local key instead."
                else ""
                val note = listOf(validation.note, fallbackNote)
                    .filter { it.isNotBlank() }.joinToString(" ")
                if (note.isNotBlank()) payload.put("note", redact(note, key))
                result(id, payload)
            } catch (e: Throwable) {
                // Only an explicit 401/403 reaches here. A network failure is
                // handled inside validate() so a good key is still stored.
                result(id, json(false, safeError(e, key))
                    .put("valid", false).put("verified", false).put("hasKey", false))
            }
        }
    }

    @JavascriptInterface
    fun clearKey(): String {
        repository.clearKey()
        // Forget the verified key too. Otherwise JavaScript could call setKey
        // with the old value after a clear and restore it without a live check.
        validatedKey = ""
        return okJson().put("hasKey", false).toString()
    }

    @JavascriptInterface
    fun selectModel(value: String): String {
        val selected = repository.selectModel(value.trim())
        return json(selected, if (selected) "Model updated." else "That model is not in the allowed list.")
            .put("model", repository.model())
            .toString()
    }

    @JavascriptInterface
    fun setMuted(value: Boolean): String {
        repository.setMuted(value)
        if (value) voice.stopSpeaking()
        return okJson().put("muted", value).toString()
    }

    @JavascriptInterface
    fun clearHistory(): String {
        repository.clearHistory()
        return okJson().toString()
    }

    /** Arm, disarm, simulate or inspect proximity gestures from the console. */
    @JavascriptInterface
    fun airGesture(action: String): String {
        val what = action.trim().lowercase()
        val result = when (what) {
            "start", "arm" -> {
                val armed = air.start()
                repository.setAirGestureEnabled(armed)
                armed
            }
            "stop", "disarm" -> {
                air.stop()
                repository.setAirGestureEnabled(false)
                true
            }
            "test", "wave" -> {
                // A test must show what the user would see without changing a
                // real music track on the phone.
                main.post {
                    fire("__santoAirGesture", JSONObject()
                        .put("gesture", "wave")
                        .put("durationMs", 0)
                        .put("action", "Test pattern — no media key sent")
                        .put("count", gestureCount.incrementAndGet()))
                }
                true
            }
            else -> air.isArmed()
        }
        return okJson().put("ok", result)
            .put("armed", air.isArmed())
            .put("supported", air.supported())
            .put("count", gestureCount.get())
            .toString()
    }

    @JavascriptInterface
    fun airGestureStatus(): String = okJson()
        .put("armed", air.isArmed())
        .put("supported", air.supported())
        .put("count", gestureCount.get())
        .toString()

    // ── Stark Console bridge ──────────────────────────────────────────────
    @JavascriptInterface
    fun consoleState(): String = repository.consoleState()
        .put("airGestures", JSONObject()
            .put("enabled", air.isArmed())
            .put("supported", air.supported())
            .put("count", gestureCount.get()))
        .toString()

    @JavascriptInterface
    fun consoleAddTask(goal: String, time: String): String {
        val cleanGoal = goal.trim()
        if (cleanGoal.isEmpty()) return json(false, "Write the task first.").toString()
        val cleanTime = DailyTaskScheduler.normalise(time)
            ?: return json(false, "Choose a time like 08:30.").toString()
        val item = repository.addDailyTask(cleanGoal, cleanTime)
        DailyTaskScheduler.reschedule(app)
        return okJson().put("task", item).toString()
    }

    @JavascriptInterface
    fun consoleToggleTask(id: String, enabled: Boolean): String {
        val ok = repository.updateDailyTask(id.trim(), enabled, false)
        if (ok) DailyTaskScheduler.reschedule(app)
        return okJson().put("ok", ok).toString()
    }

    @JavascriptInterface
    fun consoleDeleteTask(id: String): String {
        val ok = repository.deleteDailyTask(id.trim())
        if (ok) DailyTaskScheduler.reschedule(app)
        return okJson().put("ok", ok).toString()
    }

    @JavascriptInterface
    fun consoleAddNote(title: String, text: String): String {
        if (title.trim().isEmpty() && text.trim().isEmpty()) {
            return json(false, "Write a note first.").toString()
        }
        return okJson().put("note", repository.addConsoleNote(title, text)).toString()
    }

    @JavascriptInterface
    fun consoleDeleteNote(id: String): String =
        okJson().put("ok", repository.deleteConsoleNote(id.trim())).toString()

    // ── Calls, research and work explanations from on-screen buttons ──────
    @JavascriptInterface
    fun consoleDial(number: String, app: String): String = runTool("dial_number",
        JSONObject().put("to", number.trim()).put("app", app.trim())).toString()

    @JavascriptInterface
    fun consoleOpenChat(app: String, recipient: String): String = runTool("open_chat",
        JSONObject().put("app", app.trim()).put("recipient", recipient.trim())).toString()

    @JavascriptInterface
    fun consoleCall(app: String, recipient: String, mode: String): String = runTool("call_in_app",
        JSONObject().put("app", app.trim()).put("recipient", recipient.trim())
            .put("mode", mode.trim().ifEmpty { "voice" })).toString()

    @JavascriptInterface
    fun consoleSearch(query: String): String = runTool("web_search",
        JSONObject().put("query", query.trim())).toString()

    @JavascriptInterface
    fun consoleFetch(url: String): String = runTool("fetch_page",
        JSONObject().put("url", url.trim())).toString()

    @JavascriptInterface
    fun consoleResearch(topic: String): String = runTool("research_topic",
        JSONObject().put("topic", topic.trim())).toString()

    @JavascriptInterface
    fun consoleWorkLog(): String = repository.workLog().toString()

    @JavascriptInterface
    fun consoleClearWorkLog(): String {
        repository.clearWorkLog()
        return okJson().toString()
    }

    @JavascriptInterface
    fun setLocalEndpoint(value: String): String {
        repository.setLocalEndpoint(value)
        return okJson().put("endpoint", repository.localEndpoint()).toString()
    }

    @JavascriptInterface
    fun setLocalModel(value: String): String {
        repository.setLocalModel(value)
        return okJson().put("model", repository.localModel()).toString()
    }

    @JavascriptInterface
    fun setPreferLocal(value: Boolean): String {
        repository.setPreferLocal(value)
        return okJson().put("prefer", repository.preferLocal()).toString()
    }

    @JavascriptInterface
    fun checkLocalModel(): String = LocalModelClient().check(
        repository.localEndpoint(), repository.localModel()).toString()

    @JavascriptInterface
    fun setOfflineSpeech(value: Boolean): String {
        repository.setOfflineSpeech(value)
        voice.setOffline(value)
        return okJson().put("offline", repository.offlineSpeech()).toString()
    }

    @JavascriptInterface
    fun permissions(): String = tools.permissionStatus().toString()

    @JavascriptInterface
    fun toolDescriptors(): String = tools.descriptors().toString()

    @JavascriptInterface
    fun requestPermission(key: String) {
        main.post {
            if (!tools.requestPermission(key.trim())) {
                val events = JSONArray().put(JSONObject()
                    .put("key", key)
                    .put("granted", false)
                    .put("error", "Android cannot request this permission on this phone."))
                fire("__santoPermissions", JSONObject().put("events", events))
            }
        }
    }

    /** Called by the on-screen Allow / Deny dialog. */
    @JavascriptInterface
    fun resolveConfirmation(id: String, allow: Boolean) {
        val confirmation = confirmations[cleanId(id)] ?: return
        confirmation.answer.set(allow)
        confirmation.latch.countDown()
    }

    @JavascriptInterface
    fun sendPrompt(prompt: String, requestId: String) {
        val id = cleanId(requestId)
        val text = prompt.trim().take(MAX_PROMPT_CHARS)
        if (text.isEmpty()) {
            result(id, json(false, "Type a message first."))
            return
        }
        val key = repository.loadKey()
        val localReady = repository.localReady()
        if (key.isNullOrBlank() && !localReady) {
            result(id, json(false, "Add a Gemini key in Settings, or set up a local model server there first."))
            return
        }

        repository.append("user", text)
        val prior = repository.history()
        val model = repository.model()
        val declarations = tools.descriptors()
        val workId = repository.recordWork("Ask S.A.N.T.O", text, "running", "") // tracked below
            .optString("id", "")
        modelThread.execute {
            beginTask()
            try {
                var reply: ModelReply
                if (localReady && repository.preferLocal()) {
                    val local = LocalModelClient()
                    try {
                        val answer = local.reply(repository.localEndpoint(), repository.localModel(),
                            text, prior)
                        repository.updateWork(workId, "done",
                            "Answered locally with ${answer.model}.", "Local model: ${answer.model}")
                        reply = ModelReply(answer.text, answer.model)
                    } catch (localError: Exception) {
                        if (key.isNullOrBlank()) throw localError
                        repository.updateWork(workId, "running", "",
                            "Local model failed: ${localError.message ?: "unreachable"}; falling back to Gemini")
                        reply = GeminiClient(key).generate(text, prior, model, declarations,
                            object : ToolExecutor {
                                override fun execute(name: String, args: JSONObject): JSONObject =
                                    runTool(name, args)
                            })
                        repository.updateWork(workId, "done", "Answered with Gemini after a local fallback.")
                    }
                } else {
                    reply = GeminiClient(key!!).generate(text, prior, model, declarations,
                        object : ToolExecutor {
                            override fun execute(name: String, args: JSONObject): JSONObject =
                                runTool(name, args)
                        })
                    repository.updateWork(workId, "done", "Answered with ${reply.model}.")
                }
                repository.append("assistant", reply.text)
                result(id, json(true)
                    .put("text", reply.text)
                    .put("model", reply.model)
                    .put("actions", reply.actions))
            } catch (e: Exception) {
                repository.updateWork(workId, "failed", e.message ?: "S.A.N.T.O could not answer.")
                result(id, json(false, e.message ?: "S.A.N.T.O could not answer that request."))
            } finally {
                endTask()
            }
        }
    }

    /** One approval path for model tool calls and console buttons. */
    private fun runTool(name: String, args: JSONObject): JSONObject {
        val approval = if (tools.needsConfirmation(name, args)) {
            confirm(name, tools.summary(name, args))
        } else {
            Approval.ALLOW
        }
        if (approval != Approval.ALLOW) {
            val denied = json(false, if (approval == Approval.UNAVAILABLE) {
                "This action needs your approval. Open S.A.N.T.O to allow or deny it."
            } else {
                "You declined ${tools.label(name)}."
            })
            fireTool(name, denied)
            repository.recordWork(tools.label(name), tools.summary(name, args), "failed",
                denied.optString("text"))
            return denied
        }
        val outcome = tools.run(name, args)
        fireTool(name, outcome)
        repository.recordWork(tools.label(name), tools.summary(name, args),
            if (outcome.optBoolean("ok", false)) "done" else "failed",
            outcome.optString("text"))
        return outcome
    }

    @JavascriptInterface
    fun startVoice() {
        main.post {
            voice.start {
                activity.requestPermissions(
                    arrayOf(Manifest.permission.RECORD_AUDIO), REQ_MIC
                )
            }
        }
    }

    @JavascriptInterface
    fun stopVoice() {
        main.post { voice.stopListening() }
    }

    @JavascriptInterface
    fun speak(text: String) {
        val value = text.trim().take(MAX_SPEECH_CHARS)
        if (value.isEmpty() || repository.muted()) return
        main.post { voice.speak(value) }
    }

    @JavascriptInterface
    fun stopSpeaking() {
        main.post { voice.stopSpeaking() }
    }

    @JavascriptInterface
    fun openRemote() {
        main.post {
            activity.startActivity(Intent(activity, MainActivity::class.java))
            activity.finish()
        }
    }

    fun onMicrophonePermissionResult(grantResults: IntArray) {
        val granted = grantResults.isNotEmpty() && grantResults[0] == PackageManager.PERMISSION_GRANTED
        voice.onPermissionResult(granted)
    }

    fun onToolPermissionResult(permissions: Array<String>, grantResults: IntArray) {
        fire("__santoPermissions", JSONObject()
            .put("events", tools.permissionEvents(permissions, grantResults)))
    }

    fun shutdown() {
        for (confirmation in confirmations.values) confirmation.latch.countDown()
        confirmations.clear()
        if (activeTasks.get() > 0) {
            activeTasks.set(0)
            SantoTaskService.stop(app)
        }
        air.stop()
        modelThread.shutdownNow()
        voice.shutdown()
    }

    /** One notification for any number of overlapping tasks. */
    private fun beginTask() {
        if (activeTasks.incrementAndGet() == 1) {
            // A start restriction must not turn into a failed user command.
            try { SantoTaskService.start(app) } catch (_: Exception) {}
        }
    }

    private fun endTask() {
        if (activeTasks.decrementAndGet() <= 0) {
            activeTasks.set(0)
            try { SantoTaskService.stop(app) } catch (_: Exception) {}
        }
    }

    private fun confirm(name: String, detail: String): Approval {
        // A dialog the user cannot see is not consent. Never approve by default
        // just because the app has been backgrounded mid-task.
        if (!StandaloneActivity.inForeground) return Approval.UNAVAILABLE
        val id = "c" + seq.incrementAndGet()
        val latch = CountDownLatch(1)
        val answer = AtomicBoolean(false)
        confirmations[id] = Confirmation(latch, answer)
        fire("__santoToolConfirm", JSONObject()
            .put("id", id)
            .put("name", name)
            .put("title", tools.label(name))
            .put("detail", detail))
        return try {
            if (!latch.await(CONFIRM_WAIT_SECONDS, TimeUnit.SECONDS)) Approval.DENY
            else if (answer.get()) Approval.ALLOW else Approval.DENY
        } finally {
            confirmations.remove(id)
        }
    }

    private fun fireTool(name: String, outcome: JSONObject) {
        fire("__santoTool", JSONObject()
            .put("name", name)
            .put("ok", outcome.optBoolean("ok", false))
            .put("text", outcome.optString("text")))
    }

    private fun result(requestId: String, payload: JSONObject) {
        val js = "window.__santoNativeResult && window.__santoNativeResult(" +
            JSONObject.quote(requestId) + ", " + JSONObject.quote(payload.toString()) + ");"
        eval(js)
    }

    private fun fire(global: String, payload: JSONObject) {
        val js = "window.$global && window.$global(" + JSONObject.quote(payload.toString()) + ");"
        eval(js)
    }

    /** Always deliver on the WebView thread, with one fallback if it is busy. */
    private fun eval(js: String) {
        web.post {
            try {
                web.evaluateJavascript(js, null)
            } catch (_: Exception) {
                activity.runOnUiThread {
                    try { web.evaluateJavascript(js, null) } catch (_: Exception) {}
                }
            }
        }
    }

    private fun okJson(): JSONObject = json(true)

    private fun json(ok: Boolean, error: String? = null): JSONObject = JSONObject()
        .put("ok", ok)
        .put("error", error.orEmpty())

    private fun cleanId(value: String): String {
        val cleaned = value.trim().take(64).replace(Regex("[^A-Za-z0-9_-]"), "")
        return cleaned.ifEmpty { "0" }
    }

    /** Error text goes to a toast — the key itself must never travel with it. */
    private fun redact(text: String, key: String): String {
        var out = text
        if (key.length >= 8) out = out.replace(key, "[redacted]")
        return out.replace(Regex("AIza[0-9A-Za-z_\\-]{10,}"), "[redacted]")
            .take(200)
    }

    private fun safeError(e: Throwable, key: String): String =
        redact(e.message ?: e.javaClass.simpleName, key).ifEmpty {
            "That key could not be verified."
        }

    companion object {
        const val REQ_MIC = 2204
        private const val MAX_PROMPT_CHARS = 8_000
        private const val MAX_SPEECH_CHARS = 3_000
        private const val CONFIRM_WAIT_SECONDS = 90L
    }
}
