package com.santo.remote.standalone

import android.Manifest
import android.annotation.SuppressLint
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import org.json.JSONObject
import java.util.Locale

/** Phone-local speech input and output. No audio or text goes through a desktop. */
class StandaloneVoice(
    context: Context,
    private val emit: (JSONObject) -> Unit
) {
    private val app = context.applicationContext
    private var recognizer: SpeechRecognizer? = null
    private var tts: TextToSpeech? = null
    private var ttsReady = false
    private var pendingStart = false
    private var pendingSpeech: String? = null
    private var utterance = 0
    @Volatile private var preferOffline = true

    /** Persisted in the repository; the UI must say when no offline engine exists. */
    fun setOffline(value: Boolean) {
        preferOffline = value
    }

    fun speechStatus(): JSONObject {
        val voices = try { tts?.voices?.toList().orEmpty() } catch (_: Exception) { emptyList() }
        val locale = Locale.getDefault().language
        val offlineVoice = voices.firstOrNull {
            it.locale.language.equals(locale, true) && !it.isNetworkConnectionRequired
        }
        return JSONObject()
            .put("available", SpeechRecognizer.isRecognitionAvailable(app))
            .put("preferOffline", preferOffline)
            .put("offlineVoice", offlineVoice?.name.orEmpty())
            .put("note", if (preferOffline && offlineVoice == null) {
                "This phone has no installed offline voice for ${Locale.getDefault().displayLanguage}. Speech may still use the internet."
            } else if (preferOffline) {
                "Using the phone's on-device speech engines."
            } else {
                "Using the phone's default speech engines; they may use the internet."
            })
    }

    fun start(requestPermission: () -> Unit) {
        when {
            app.checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED ->
                startNow()
            SpeechRecognizer.isRecognitionAvailable(app) -> {
                pendingStart = true
                requestPermission()
            }
            else -> emit(JSONObject().put("ok", false)
                .put("error", "Voice input is not available on this device."))
        }
    }

    fun onPermissionResult(granted: Boolean) {
        if (!pendingStart) return
        pendingStart = false
        if (granted) startNow()
        else emit(JSONObject().put("ok", false)
            .put("error", "Microphone permission is off for S.A.N.T.O."))
    }

    @SuppressLint("MissingPermission")
    private fun startNow() {
        val engine = recognizer() ?: return
        emit(JSONObject().put("ok", true).put("state", "listening"))
        val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
            .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            .putExtra(RecognizerIntent.EXTRA_LANGUAGE, Locale.getDefault().language)
            .putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
            .putExtra(RecognizerIntent.EXTRA_PREFER_OFFLINE, preferOffline)
            .putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1)
        try {
            engine.startListening(intent)
        } catch (e: Exception) {
            emit(JSONObject().put("ok", false)
                .put("error", "Voice input could not start: ${e.message ?: "unknown error"}"))
        }
    }

    fun stopListening() {
        pendingStart = false
        try {
            recognizer?.stopListening()
        } catch (_: Exception) {
            // The engine may already have finished.
        }
        emit(JSONObject().put("ok", true).put("state", "idle"))
    }

    fun speak(text: String) {
        val clean = text
            .replace(Regex("```[a-zA-Z]*"), "")
            .replace("*", "")
            .replace(Regex("\\[([^]]+)]\\([^)]+\\)"), "$1")
            .trim()
            .take(MAX_SPEECH_CHARS)
        if (clean.isEmpty()) return
        if (ttsReady && tts != null) {
            speakNow(clean)
        } else {
            pendingSpeech = clean
            ensureTts()
        }
    }

    fun stopSpeaking() {
        pendingSpeech = null
        try {
            tts?.stop()
        } catch (_: Exception) {
            // Ignore a stop issued before the engine exists.
        }
    }

    fun shutdown() {
        pendingSpeech = null
        pendingStart = false
        try {
            recognizer?.destroy()
        } catch (_: Exception) {
        }
        recognizer = null
        try {
            tts?.shutdown()
        } catch (_: Exception) {
        }
        tts = null
        ttsReady = false
    }

    private fun recognizer(): SpeechRecognizer? {
        if (!SpeechRecognizer.isRecognitionAvailable(app)) {
            emit(JSONObject().put("ok", false)
                .put("error", "Voice input is not available on this device."))
            return null
        }
        if (recognizer == null) {
            recognizer = SpeechRecognizer.createSpeechRecognizer(app).apply {
                setRecognitionListener(object : RecognitionListener {
                    override fun onReadyForSpeech(params: Bundle?) {
                        emit(JSONObject().put("ok", true).put("state", "listening"))
                    }

                    override fun onBeginningOfSpeech() = Unit

                    override fun onRmsChanged(rmsdB: Float) = Unit

                    override fun onBufferReceived(buffer: ByteArray?) = Unit

                    override fun onEndOfSpeech() {
                        emit(JSONObject().put("ok", true).put("state", "processing"))
                    }

                    override fun onError(error: Int) {
                        emit(JSONObject().put("ok", false).put("error", errorText(error)))
                    }

                    override fun onResults(results: Bundle?) {
                        val text = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                            ?.firstOrNull().orEmpty().trim()
                        if (text.isEmpty()) {
                            emit(JSONObject().put("ok", false)
                                .put("error", "I didn't catch that. Try again."))
                        } else {
                            emit(JSONObject().put("ok", true).put("text", text))
                        }
                    }

                    override fun onPartialResults(partialResults: Bundle?) = Unit

                    override fun onEvent(eventType: Int, params: Bundle?) = Unit
                })
            }
        }
        return recognizer
    }

    private fun ensureTts() {
        if (tts != null) return
        tts = TextToSpeech(app) { status ->
            if (status == TextToSpeech.SUCCESS) {
                ttsReady = true
                tts?.setLanguage(Locale.getDefault())
                if (preferOffline && Build.VERSION.SDK_INT >= Build.VERSION_CODES.LOLLIPOP) {
                    val local = try {
                        tts?.voices?.firstOrNull {
                            it.locale.language.equals(Locale.getDefault().language, true)
                                && !it.isNetworkConnectionRequired
                        }
                    } catch (_: Exception) {
                        null
                    }
                    if (local != null) tts?.voice = local
                }
                tts?.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
                    override fun onStart(utteranceId: String?) {
                        emit(JSONObject().put("ok", true).put("speaking", true))
                    }

                    override fun onDone(utteranceId: String?) {
                        emit(JSONObject().put("ok", true).put("speaking", false))
                    }

                    override fun onError(utteranceId: String?) {
                        emit(JSONObject().put("ok", true).put("speaking", false))
                    }
                })
                pendingSpeech?.let { speakNow(it) }
                pendingSpeech = null
            } else {
                ttsReady = false
                pendingSpeech = null
                emit(JSONObject().put("ok", false)
                    .put("error", "Speech playback is not available on this device."))
            }
        }
    }

    private fun speakNow(text: String) {
        val id = "santo-${utterance++}"
        try {
            val result = tts?.speak(text, TextToSpeech.QUEUE_FLUSH, null, id)
            if (result != TextToSpeech.SUCCESS) {
                emit(JSONObject().put("ok", false)
                    .put("error", "Speech playback could not start."))
            }
        } catch (_: Exception) {
            emit(JSONObject().put("ok", false)
                .put("error", "Speech playback could not start."))
        }
    }

    private fun errorText(error: Int): String = when (error) {
        SpeechRecognizer.ERROR_NO_MATCH,
        SpeechRecognizer.ERROR_SPEECH_TIMEOUT -> "I didn't hear a command. Try again."
        SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS -> "Microphone permission is off for S.A.N.T.O."
        SpeechRecognizer.ERROR_NETWORK,
        SpeechRecognizer.ERROR_NETWORK_TIMEOUT -> "Voice recognition needs an internet connection."
        SpeechRecognizer.ERROR_RECOGNIZER_BUSY -> "Voice input is still starting. Try again."
        else -> "Voice input failed. Please try again."
    }

    private companion object {
        const val MAX_SPEECH_CHARS = 3_000
    }
}
