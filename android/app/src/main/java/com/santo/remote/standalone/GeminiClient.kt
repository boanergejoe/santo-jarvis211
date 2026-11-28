package com.santo.remote.standalone

import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.nio.charset.StandardCharsets

/**
 * Direct HTTPS generateContent client for standalone mode.
 *
 * There is no desktop bridge here: the phone talks to Gemini itself. Calls run
 * off the UI thread with finite connect/read timeouts, and errors are turned
 * into short user-readable sentences. The API key travels only in the
 * x-goog-api-key header of this request and is redacted from error text.
 */
class GeminiClient(private val apiKey: String) {
    fun generate(prompt: String, history: List<ChatMessage>, model: String): ModelReply {
        val chosen = if (model in MODELS) model else MODELS.first()
        val ladder = (listOf(chosen) + MODELS.filter { it != chosen }).distinct().take(3)
        var lastFailure: ModelFailure? = null
        for (candidate in ladder) {
            try {
                return generateOnce(prompt, history, candidate)
            } catch (e: ModelFailure) {
                lastFailure = e
                if (!e.retryable) throw e
            }
        }
        throw lastFailure ?: ModelFailure("Gemini could not answer that request.")
    }

    private fun generateOnce(prompt: String, history: List<ChatMessage>, model: String): ModelReply {
        val connection = URL("$ENDPOINT/${encode(model)}:generateContent").openConnection() as HttpURLConnection
        return try {
            connection.requestMethod = "POST"
            connection.connectTimeout = CONNECT_MS
            connection.readTimeout = READ_MS
            connection.setRequestProperty("Content-Type", "application/json; charset=utf-8")
            connection.setRequestProperty("Accept", "application/json")
            connection.setRequestProperty("x-goog-api-key", apiKey)
            connection.doOutput = true
            connection.outputStream.use {
                it.write(requestBody(prompt, history).toString().toByteArray(StandardCharsets.UTF_8))
            }

            val code = connection.responseCode
            val raw = (if (code in 200..299) connection.inputStream else connection.errorStream)
                ?.bufferedReader(StandardCharsets.UTF_8)?.use { it.readText() }.orEmpty()
            if (code !in 200..299) throw httpFailure(code, raw)
            parseResponse(raw, model)
        } finally {
            connection.disconnect()
        }
    }

    private fun requestBody(prompt: String, history: List<ChatMessage>): JSONObject {
        val prior = history.takeLast(HISTORY_LIMIT).toMutableList()
        // The repository stores the outgoing message before the model call.
        // Drop it here so generateContent sees it exactly once.
        if (prior.lastOrNull()?.role == "user" && prior.last().text == prompt) {
            prior.removeAt(prior.lastIndex)
        }

        val contents = JSONArray()
        for (message in prior) {
            contents.put(JSONObject()
                .put("role", if (message.role == "assistant") "model" else "user")
                .put("parts", JSONArray().put(JSONObject().put("text", message.text.take(MAX_INPUT_CHARS)))))
        }
        contents.put(JSONObject()
            .put("role", "user")
            .put("parts", JSONArray().put(JSONObject().put("text", prompt.take(MAX_INPUT_CHARS)))))

        return JSONObject()
            .put("systemInstruction", JSONObject().put(
                "parts", JSONArray().put(JSONObject().put("text", SYSTEM_PROMPT))))
            .put("contents", contents)
            .put("generationConfig", JSONObject()
                .put("temperature", 0.7)
                .put("maxOutputTokens", 1200))
    }

    private fun parseResponse(raw: String, model: String): ModelReply {
        val root = try {
            JSONObject(raw)
        } catch (_: JSONException) {
            throw ModelFailure("Gemini returned an unreadable answer. Try again.")
        }
        val blockReason = root.optJSONObject("promptFeedback")?.optString("blockReason").orEmpty()
        if (blockReason.isNotBlank() && blockReason != "BLOCK_REASON_UNSPECIFIED") {
            throw ModelFailure("That request was blocked by the model's safety filter.")
        }
        val candidates = root.optJSONArray("candidates")
        if (candidates == null || candidates.length() == 0) {
            throw ModelFailure("Gemini returned no answer. Try again.")
        }
        val candidate = candidates.optJSONObject(0)
        val parts = candidate?.optJSONObject("content")?.optJSONArray("parts")
        if (parts == null || parts.length() == 0) {
            throw ModelFailure("Gemini returned an empty answer. Try again.")
        }
        val text = StringBuilder()
        for (i in 0 until parts.length()) {
            val part = parts.optJSONObject(i) ?: continue
            val value = part.optString("text")
            if (value.isNotBlank()) text.append(value)
        }
        val answer = text.toString().trim()
        if (answer.isEmpty()) {
            throw ModelFailure("Gemini returned an empty answer. Try again.")
        }
        return ModelReply(answer, model)
    }

    private fun httpFailure(code: Int, raw: String): ModelFailure {
        val detail = try {
            JSONObject(raw).optJSONObject("error")?.optString("message").orEmpty()
        } catch (_: JSONException) {
            raw
        }.replace(apiKey, "[redacted]")
            .replace(Regex("\\s+"), " ")
            .trim()
            .take(120)

        val outcome: Pair<String, Boolean> = when (code) {
            400 -> Pair("Gemini rejected the request. Check the selected model.", false)
            401, 403 -> Pair("Gemini rejected this API key. Replace it in Settings.", false)
            404 -> Pair("That model is not available for this key.", true)
            429 -> Pair("That model is rate-limited right now. Try again shortly.", true)
            500, 502, 503, 504 -> Pair("The model service is temporarily unavailable.", true)
            else -> Pair("Gemini request failed (HTTP $code).", code >= 500)
        }
        val (message, retryable) = outcome
        val full = if (detail.isNotBlank() && detail != message) "$message $detail" else message
        return ModelFailure(full, code, retryable)
    }

    private fun encode(value: String): String =
        URLEncoder.encode(value, StandardCharsets.UTF_8.name())

    companion object {
        const val ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models"
        const val CONNECT_MS = 10_000
        const val READ_MS = 30_000
        const val HISTORY_LIMIT = 20
        const val MAX_INPUT_CHARS = 8_000

        // Models current at the time standalone mode was added. The configured
        // model is tried first; two healthy alternates absorb 404/429/503.
        val MODELS = listOf(
            "gemini-3.5-flash-lite",
            "gemini-flash-lite-latest",
            "gemini-3.1-flash-lite",
            "gemini-3.5-flash",
            "gemini-3.8-flash"
        )

        val SYSTEM_PROMPT = """
You are S.A.N.T.O, a helpful voice assistant running directly on this Android phone.
Answer in plain language, usually under 120 words. Be warm, direct and honest.
You have no access to this phone's apps, files, microphone controls or any desktop
computer. If asked to control a computer or another app, say that standalone mode
cannot do it and that the desktop remote mode is separate.
When the user asks for a structured review or a quiz, answer with ONLY JSON shaped
like one of these, with no markdown fence:
{"santo_panel":{"kind":"review","title":"...","summary":"...","findings":[{"title":"...","detail":"...","severity":"caution"}]}}
{"santo_panel":{"kind":"quiz","title":"...","questions":[{"question":"...","options":["A","B"],"answer":"A","note":"..."}]}}
Otherwise answer as plain text, not JSON.
""".trimIndent()
    }
}
