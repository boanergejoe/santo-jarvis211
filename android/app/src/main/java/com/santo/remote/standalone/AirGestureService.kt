package com.santo.remote.standalone

import android.content.Context
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.media.AudioManager
import android.view.KeyEvent

/**
 * Proximity-sensor air gestures for the standalone APK.
 *
 * This is the Android half of the reference app's gesture contract: the method
 * names mirror the `com.privateagent/accessibility` channel
 * (startAirGestures / stopAirGestures / isAirGesturesArmed / onAirGesture) so a
 * Flutter front end can be attached later without rewriting the sensor code.
 * The WebView reaches the same methods through SantoBridge.
 *
 * A hand passing the sensor gives a wave. Two passes inside 1.2 seconds give a
 * double wave; holding a palm over it gives a hover. Media keys are dispatched
 * through the system AudioManager, so the action reaches whatever music or
 * video app the user is in without stealing focus.
 */
class AirGestureService(
    context: Context,
    private val onGesture: (String, Int, String) -> Unit
) : SensorEventListener {
    private val manager = context.getSystemService(Context.SENSOR_SERVICE) as SensorManager
    private val proximity: Sensor? = manager.getDefaultSensor(Sensor.TYPE_PROXIMITY)
    private val audio = context.getSystemService(Context.AUDIO_SERVICE) as AudioManager
    @Volatile private var armed = false
    private var nearAt = 0L
    private var lastWaveAt = 0L

    fun supported(): Boolean = proximity != null

    fun start(): Boolean {
        val sensor = proximity ?: return false
        if (armed) return true
        armed = manager.registerListener(this, sensor, SensorManager.SENSOR_DELAY_NORMAL)
        return armed
    }

    fun stop(): Boolean {
        if (armed) manager.unregisterListener(this)
        armed = false
        nearAt = 0L
        return true
    }

    fun isArmed(): Boolean = armed

    /** MethodChannel-compatible entry point used by the bridge and future clients. */
    fun call(method: String): Any? = when (method) {
        "startAirGestures" -> start()
        "stopAirGestures" -> stop()
        "isAirGesturesArmed" -> isArmed()
        "supported" -> supported()
        else -> null
    }

    override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) = Unit

    override fun onSensorChanged(event: SensorEvent) {
        if (!armed || event.sensor.type != Sensor.TYPE_PROXIMITY) return
        val threshold = (event.sensor.maximumRange * 0.6f).coerceAtLeast(1f)
        val near = event.values[0] < threshold
        val now = System.currentTimeMillis()
        if (near) {
            if (nearAt == 0L) nearAt = now
            return
        }
        if (nearAt == 0L) return
        val duration = (now - nearAt).toInt().coerceAtMost(10_000)
        nearAt = 0L
        val gesture = when {
            duration > 700 -> "palm_hover"
            now - lastWaveAt < 1200 -> "double_wave"
            else -> "wave"
        }
        lastWaveAt = now
        onGesture(gesture, duration, action(gesture))
    }

    /** The same allow-listed mapping the desktop console uses. */
    fun action(gesture: String): String = when (gesture.lowercase()) {
        "wave", "swipe_left", "swipe" -> {
            dispatch(KeyEvent.KEYCODE_MEDIA_NEXT)
            "Next media track"
        }
        "swipe_right" -> {
            dispatch(KeyEvent.KEYCODE_MEDIA_PREVIOUS)
            "Previous media track"
        }
        "palm_hover", "hover" -> {
            dispatch(KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE)
            "Play / pause toggled"
        }
        "double_wave", "double" -> {
            // Android does not grant ordinary apps screen capture without an
            // accessibility service, so this reports the gesture instead of
            // pretending a screenshot was taken.
            "Screenshot requested — grant screen access to capture"
        }
        else -> "Proximity pulse registered"
    }

    private fun dispatch(code: Int) {
        val down = KeyEvent(KeyEvent.ACTION_DOWN, code)
        val up = KeyEvent(KeyEvent.ACTION_UP, code)
        @Suppress("DEPRECATION")
        audio.dispatchMediaKeyEvent(down)
        @Suppress("DEPRECATION")
        audio.dispatchMediaKeyEvent(up)
    }
}
