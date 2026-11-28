package com.santo.remote.standalone

import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.nio.charset.StandardCharsets

/**
 * Direct HTTPS generateContent client for standalone mode, with native phone
 * tools. There is no desktop bridge here: the phone talks to Gemini itself.
 * Calls run off the UI thread with finite connect/read timeouts, and errors are
 * turned into short user-readable sentences. The API key travels only in the
 * x-goog-api-key header of this request and is redacted from error text.
 */
class GeminiClient(private val apiKey: String) {
    private data class Parsed(val parts: JSONArray, val text: String)

    /** The model the key can actually use, returned by the live check. */
    data class Validation(val model: String)

    fun generate(
        prompt: String,
        history: List<ChatMessage>,
        model: String,
        tools: JSONArray? = null,
        executor: ToolExecutor? = null
    ): ModelReply {
        var lastFailure: ModelFailure? = null
        for (candidate in ladder(model)) {
            try {
                return generateWithTools(prompt, history, candidate, tools, executor)
            } catch (e: ModelFailure) {
                lastFailure = e
                if (!e.retryable) throw e
            }
        }
        throw lastFailure ?: ModelFailure("Gemini could not answer that request.")
    }

    /**
     * A tiny live request made the moment a key is entered. Asking the API which
     * models this key can reach is both cheaper and more reliable than guessing
     * three model names: a valid key whose first rung is retired or rate-limited
     * must not be rejected. A generation probe is kept as a fallback for API
     * versions that do not expose the models list.
     */
    fun validate(model: String): Validation {
        val ordered = ladder(model)
        try {
            val available = listModels()
            val usable = ordered.firstOrNull { it in available }
                ?: throw ModelFailure("This key cannot use any supported Gemini model.",
                    retryable = false)
            return Validation(usable)
        } catch (e: ModelFailure) {
            if (!e.retryable) throw e
            // The models list is unavailable; prove the key with a real turn.
        }

        val contents = buildContents("Reply with OK.", emptyList())
        var lastFailure: ModelFailure? = null
        for (candidate in ordered) {
            try {
                generateOnce(contents, candidate, null,
                    connectMs = CHECK_CONNECT_MS, readMs = CHECK_READ_MS)
                return Validation(candidate)
            } catch (e: ModelFailure) {
                lastFailure = e
                if (!e.retryable) throw e
            }
        }
        throw lastFailure ?: ModelFailure("Gemini could not verify that key.")
    }

    private fun ladder(model: String): List<String> {
        val chosen = if (model in MODELS) model else MODELS.first()
        // Enough rungs to get past retired and rate-limited models without
        // turning one answer into a multi-minute tour of the whole list.
        return (listOf(chosen) + MODELS.filter { it != chosen }).distinct().take(6)
    }

    /** Live model list for this key. Names arrive as "models/<name>". */
    private fun listModels(): Set<String> {
        val connection = URL(ENDPOINT).openConnection() as HttpURLConnection
        return try {
            connection.requestMethod = "GET"
            connection.connectTimeout = CHECK_CONNECT_MS
            connection.readTimeout = CHECK_READ_MS
            connection.setRequestProperty("Accept", "application/json")
            connection.setRequestProperty("x-goog-api-key", apiKey)
            val code = connection.responseCode
            val raw = (if (code in 200..299) connection.inputStream else connection.errorStream)
                ?.bufferedReader(StandardCharsets.UTF_8)?.use { it.readText() }.orEmpty()
            if (code !in 200..299) throw httpFailure(code, raw)
            val root = try {
                JSONObject(raw)
            } catch (_: JSONException) {
                throw ModelFailure("Gemini returned an unreadable model list.", retryable = true)
            }
            val names = HashSet<String>()
            val array = root.optJSONArray("models") ?: JSONArray()
            for (i in 0 until array.length()) {
                val name = array.optJSONObject(i)?.optString("name").orEmpty()
                    .removePrefix("models/")
                if (name.isNotBlank()) names.add(name)
            }
            names
        } finally {
            connection.disconnect()
        }
    }

    private fun generateWithTools(
        prompt: String,
        history: List<ChatMessage>,
        model: String,
        tools: JSONArray?,
        executor: ToolExecutor?
    ): ModelReply {
        val contents = buildContents(prompt, history)
        val actions = JSONArray()
        repeat(MAX_TOOL_ROUNDS + 1) {
            val parsed = generateOnce(contents, model, tools)
            val calls = mutableListOf<Pair<String, JSONObject>>()
            val modelParts = JSONArray()
            for (i in 0 until parsed.parts.length()) {
                val part = parsed.parts.optJSONObject(i) ?: continue
                modelParts.put(part)
                val call = part.optJSONObject("functionCall") ?: continue
                val name = call.optString("name")
                if (name.isNotBlank()) {
                    calls.add(name to (call.optJSONObject("args") ?: JSONObject()))
                }
            }
            if (calls.isEmpty()) {
                val text = parsed.text.ifBlank { "I used the phone but have nothing to add." }
                return ModelReply(text, model, actions)
            }

            contents.put(JSONObject().put("role", "model").put("parts", modelParts))
            val responses = JSONArray()
            for ((name, args) in calls) {
                val result = executor?.execute(name, args)
                    ?: JSONObject().put("ok", false).put("text", "Phone tools are unavailable in this session.")
                val ok = result.optBoolean("ok", false)
                val text = result.optString("text")
                actions.put(JSONObject().put("name", name).put("ok", ok).put("text", text))
                responses.put(JSONObject().put("functionResponse", JSONObject()
                    .put("name", name)
                    .put("response", JSONObject().put("ok", ok).put("text", text))))
            }
            contents.put(JSONObject().put("role", "user").put("parts", responses))
        }
        throw ModelFailure("I used too many phone actions for one answer. Ask me again in a shorter way.",
            retryable = true)
    }

    private fun buildContents(prompt: String, history: List<ChatMessage>): JSONArray {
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
        return contents
    }

    private fun generateOnce(
        contents: JSONArray,
        model: String,
        tools: JSONArray?,
        connectMs: Int = CONNECT_MS,
        readMs: Int = READ_MS
    ): Parsed {
        val connection = URL("$ENDPOINT/${encode(model)}:generateContent").openConnection() as HttpURLConnection
        return try {
            connection.requestMethod = "POST"
            connection.connectTimeout = connectMs
            connection.readTimeout = readMs
            connection.setRequestProperty("Content-Type", "application/json; charset=utf-8")
            connection.setRequestProperty("Accept", "application/json")
            connection.setRequestProperty("x-goog-api-key", apiKey)
            connection.doOutput = true
            connection.outputStream.use {
                it.write(requestBody(contents, tools).toString().toByteArray(StandardCharsets.UTF_8))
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

    private fun requestBody(contents: JSONArray, tools: JSONArray?): JSONObject {
        val body = JSONObject()
            .put("systemInstruction", JSONObject().put(
                "parts", JSONArray().put(JSONObject().put("text", systemPrompt(tools != null)))))
            .put("contents", contents)
            .put("generationConfig", JSONObject()
                .put("temperature", 0.7)
                .put("maxOutputTokens", 1200))
        if (tools != null && tools.length() > 0) {
            body.put("tools", JSONArray().put(JSONObject().put("functionDeclarations", tools)))
        }
        return body
    }

    private fun parseResponse(raw: String, model: String): Parsed {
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
        var hasToolCall = false
        for (i in 0 until parts.length()) {
            val part = parts.optJSONObject(i) ?: continue
            if (part.has("functionCall")) {
                hasToolCall = true
                continue
            }
            val value = part.optString("text")
            if (value.isNotBlank()) text.append(value)
        }
        val answer = text.toString().trim()
        if (answer.isEmpty() && !hasToolCall) {
            throw ModelFailure("Gemini returned an empty answer. Try again.")
        }
        return Parsed(parts, answer)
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

    private fun systemPrompt(withTools: Boolean): String {
        val base = """
You are S.A.N.T.O, a helpful voice assistant running directly on this Android phone.
Answer in plain language, usually under 120 words. Be warm, direct and honest.
When the user asks for a structured review or a quiz, answer with ONLY JSON shaped
like one of these, with no markdown fence:
{"santo_panel":{"kind":"review","title":"...","summary":"...","findings":[{"title":"...","detail":"...","severity":"caution"}]}}
{"santo_panel":{"kind":"quiz","title":"...","questions":[{"question":"...","options":["A","B"],"answer":"A","note":"..."}]}}
Otherwise answer as plain text, not JSON.
""".trimIndent()
        if (!withTools) return "$base\nYou have no phone tools in this request."

        val names = PhoneTools.TOOLS.joinToString(", ") { it.name }
        return """$base

You have native tools that act on this phone: $names.
Call a tool whenever the user asks you to do something on the phone rather than
just answer a question. Use the tool's result as the only evidence of what
happened. If result.ok is false, say what stopped it and never claim success.
If a tool says a permission is off, tell the user to open Settings → Phone access
and enable it; do not pretend the action succeeded.
Actions marked as needing approval show the user an Allow / Deny dialog. If the
user denies it, say that plainly. File tools only reach the app's own S.A.N.T.O
folder; never claim access to other folders.
Never describe a tool call as something you did unless its result says it worked.
"""
    }

    companion object {
        const val ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models"
        const val CONNECT_MS = 10_000
        const val READ_MS = 30_000
        const val CHECK_CONNECT_MS = 8_000
        const val CHECK_READ_MS = 12_000
        const val HISTORY_LIMIT = 20
        const val MAX_INPUT_CHARS = 8_000
        private const val MAX_TOOL_ROUNDS = 4

        // The configured model is tried first; alternates absorb 404/429/503.
        // Kept in step with core.gemini's measured text ladder so a key that
        // cannot reach the first rung still finds one that answers.
        val MODELS = listOf(
            "gemini-3.5-flash-lite",
            "gemini-flash-lite-latest",
            "gemini-3.1-flash-lite",
            "gemini-3.5-flash",
            "gemini-3.6-flash",
            "gemini-3.8-flash",
            "gemini-flash-latest",
            "gemini-3.7-flash",
            "gemini-3-flash-preview",
            "gemini-2.5-flash-lite",
            "gemini-2.5-flash"
        )
    }
}
