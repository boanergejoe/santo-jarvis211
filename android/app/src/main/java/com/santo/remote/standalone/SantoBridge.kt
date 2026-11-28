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
import java.util.concurrent.Executors

/**
 * Narrow native bridge for standalone mode.
 *
 * JavaScript can ask for a model answer, local history, settings and voice
 * actions. It never receives the API key and cannot open arbitrary URLs, read
 * files or start the desktop remote transport directly.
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
    private val voice = StandaloneVoice(activity) { payload -> fire("__santoVoice", payload) }

    @JavascriptInterface
    fun status(): String = okJson()
        .put("state", repository.status())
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
        val saved = repository.saveKey(value)
        return json(saved, if (saved) "Key saved on this device." else "That key could not be saved.")
            .put("hasKey", repository.hasKey())
            .toString()
    }

    @JavascriptInterface
    fun hasKey(): String = json(true).put("hasKey", repository.hasKey()).toString()

    @JavascriptInterface
    fun clearKey(): String {
        repository.clearKey()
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

    @JavascriptInterface
    fun sendPrompt(prompt: String, requestId: String) {
        val id = cleanId(requestId)
        val text = prompt.trim().take(MAX_PROMPT_CHARS)
        if (text.isEmpty()) {
            result(id, json(false, "Type a message first."))
            return
        }
        val key = repository.loadKey()
        if (key.isNullOrBlank()) {
            result(id, json(false, "Add your Gemini API key in Settings first."))
            return
        }

        repository.append("user", text)
        val prior = repository.history()
        val model = repository.model()
        modelThread.execute {
            try {
                val reply = GeminiClient(key).generate(text, prior, model)
                repository.append("assistant", reply.text)
                result(id, json(true)
                    .put("text", reply.text)
                    .put("model", reply.model))
            } catch (e: Exception) {
                result(id, json(false, e.message ?: "S.A.N.T.O could not answer that request."))
            }
        }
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

    fun shutdown() {
        modelThread.shutdownNow()
        voice.shutdown()
    }

    private fun result(requestId: String, payload: JSONObject) {
        val js = "window.__santoNativeResult && window.__santoNativeResult(" +
            JSONObject.quote(requestId) + ", " + JSONObject.quote(payload.toString()) + ");"
        web.post { web.evaluateJavascript(js, null) }
    }

    private fun fire(global: String, payload: JSONObject) {
        val js = "window.$global && window.$global(" + JSONObject.quote(payload.toString()) + ");"
        web.post { web.evaluateJavascript(js, null) }
    }

    private fun okJson(): JSONObject = json(true)

    private fun json(ok: Boolean, error: String? = null): JSONObject = JSONObject()
        .put("ok", ok)
        .put("error", error.orEmpty())

    private fun cleanId(value: String): String {
        val cleaned = value.trim().take(64).replace(Regex("[^A-Za-z0-9_-]"), "")
        return cleaned.ifEmpty { "0" }
    }

    companion object {
        const val REQ_MIC = 2204
        private const val MAX_PROMPT_CHARS = 8_000
        private const val MAX_SPEECH_CHARS = 3_000
    }
}
