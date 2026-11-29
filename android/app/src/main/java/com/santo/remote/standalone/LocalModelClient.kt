package com.santo.remote.standalone

import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.net.HttpURLConnection
import java.net.URL
import java.nio.charset.StandardCharsets

/**
 * Optional OpenAI-compatible local model server (Ollama, LM Studio, llama.cpp,
 * vLLM, a Termux server on the same phone). Nothing is bundled: the user chooses
 * the address and model in Settings. Requests stay on the network they chose;
 * when the server is unreachable the bridge says so and can fall back to Gemini.
 *
 * This is plain chat completion, not Gemini function calling. A local model
 * answers and explains; native phone tools still need Gemini. That boundary is
 * stated in the UI instead of pretending an offline model can tap Android APIs.
 */
class LocalModelClient {
    data class Reply(val text: String, val model: String)

    fun reply(endpoint: String, model: String, prompt: String,
              history: List<ChatMessage>): Reply {
        val url = endpointUrl(endpoint)
            ?: throw IllegalArgumentException("Set a valid http:// or https:// local model address.")
        val cleanModel = model.trim().take(120)
        if (cleanModel.isBlank()) throw IllegalArgumentException("Set a local model name.")
        val messages = JSONArray()
        messages.put(JSONObject().put("role", "system").put("content",
            "You are S.A.N.T.O running on an Android phone with a local model. " +
                "Answer in plain language under 160 words. Be accurate and say when you do not know. " +
                "You have no phone tools in this request; never claim you acted on the phone."))
        for (item in history.takeLast(10)) {
            messages.put(JSONObject().put("role", item.role).put("content", item.text.take(4_000)))
        }
        messages.put(JSONObject().put("role", "user").put("content", prompt.take(8_000)))

        val body = JSONObject()
            .put("model", cleanModel)
            .put("messages", messages)
            .put("temperature", 0.4)
            .put("max_tokens", 800)
            .put("stream", false)
        val connection = url.openConnection() as HttpURLConnection
        connection.requestMethod = "POST"
        connection.connectTimeout = CONNECT_MS
        connection.readTimeout = READ_MS
        connection.setRequestProperty("Content-Type", "application/json")
        connection.setRequestProperty("Accept", "application/json")
        connection.doOutput = true
        try {
            connection.outputStream.use { it.write(body.toString().toByteArray(StandardCharsets.UTF_8)) }
            val code = connection.responseCode
            if (code !in 200..299) {
                val detail = read(connection.errorStream).take(240)
                throw IllegalStateException("Local model returned HTTP $code. $detail".trim())
            }
            val raw = read(connection.inputStream)
            val parsed = try { JSONObject(raw) } catch (_: Exception) {
                throw IllegalStateException("The local server did not return JSON.")
            }
            val choice = parsed.optJSONArray("choices")?.optJSONObject(0)
            val text = choice?.optJSONObject("message")?.optString("content").orEmpty()
                .ifBlank { choice?.optString("text").orEmpty() }
                .ifBlank { parsed.optString("response").orEmpty() }
            if (text.isBlank()) throw IllegalStateException("The local model returned an empty answer.")
            return Reply(text.trim(), parsed.optString("model").ifBlank { cleanModel })
        } finally {
            connection.disconnect()
        }
    }

    /** A live check that never stores a key and never pretends a model exists. */
    fun check(endpoint: String, model: String): JSONObject = try {
        val reply = reply(endpoint, model, "Reply with exactly: SANTO LOCAL OK", emptyList())
        JSONObject().put("ok", reply.text.contains("OK", true))
            .put("text", if (reply.text.contains("OK", true)) {
                "Local model ${reply.model} answered from ${endpointUrl(endpoint)?.host}."
            } else "The local server answered, but not as expected: ${reply.text.take(160)}")
            .put("model", reply.model)
    } catch (e: Exception) {
        JSONObject().put("ok", false)
            .put("text", "Local model check failed: ${e.message ?: "the server could not be reached"}")
    }

    private fun read(stream: java.io.InputStream?): String {
        if (stream == null) return ""
        val out = ByteArrayOutputStream()
        stream.use { input ->
            val buffer = ByteArray(8_192)
            var total = 0
            while (true) {
                val count = input.read(buffer)
                if (count < 0) break
                total += count
                if (total > MAX_RESPONSE_BYTES) throw IllegalStateException("The local server answered too much data.")
                out.write(buffer, 0, count)
            }
        }
        return out.toString(StandardCharsets.UTF_8.name())
    }

    private fun endpointUrl(raw: String): URL? {
        var value = raw.trim().trimEnd('/')
        if (value.isBlank() || value.length > 500) return null
        if (!value.contains("://")) value = "http://$value"
        when {
            value.endsWith("/v1/chat/completions", true) -> Unit
            value.endsWith("/v1", true) -> value += "/chat/completions"
            else -> value += "/v1/chat/completions"
        }
        val url = try { URL(value) } catch (_: Exception) { return null }
        if (url.protocol !in setOf("http", "https") || url.host.isNullOrBlank()
            || !url.userInfo.isNullOrBlank()) return null
        return url
    }

    companion object {
        private const val CONNECT_MS = 6_000
        private const val READ_MS = 25_000
        private const val MAX_RESPONSE_BYTES = 300_000
    }
}
