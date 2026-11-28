package com.santo.remote.standalone

import org.json.JSONArray
import org.json.JSONObject

data class ChatMessage(
    val role: String,
    val text: String,
    val ts: Long = System.currentTimeMillis()
)

data class ModelReply(
    val text: String,
    val model: String,
    val actions: JSONArray = JSONArray()
)

/** Executes one native phone tool call and returns {ok, text} to the model. */
interface ToolExecutor {
    fun execute(name: String, args: JSONObject): JSONObject
}

class ModelFailure(
    message: String,
    val status: Int? = null,
    val retryable: Boolean = false
) : Exception(message)
