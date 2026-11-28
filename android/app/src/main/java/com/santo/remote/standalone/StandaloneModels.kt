package com.santo.remote.standalone

data class ChatMessage(
    val role: String,
    val text: String,
    val ts: Long = System.currentTimeMillis()
)

data class ModelReply(
    val text: String,
    val model: String
)

class ModelFailure(
    message: String,
    val status: Int? = null,
    val retryable: Boolean = false
) : Exception(message)
