package com.santo.remote.standalone

import android.accessibilityservice.AccessibilityService
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import org.json.JSONObject

/**
 * User-enabled screen reading for standalone tasks.
 *
 * Android Accessibility is the only normal-app API that can read the text of
 * whatever is on screen. It stays OFF until the user switches it on in Android
 * settings. The service keeps one in-memory snapshot of visible text; it does
 * not record video, take screenshots, store history or report anything until a
 * model tool call asks for the screen in response to a user request.
 */
class SantoScreenService : AccessibilityService() {
    override fun onServiceConnected() {
        super.onServiceConnected()
        Snapshot.active = true
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {
        val root = try {
            rootInActiveWindow
        } catch (_: Exception) {
            null
        } ?: return
        val owner = root.packageName?.toString().orEmpty().take(120)
        // Never snapshot our own settings: the BYOK field is on that screen.
        if (owner == packageName) {
            Snapshot.packageName = owner
            Snapshot.text = ""
            Snapshot.updatedAt = System.currentTimeMillis()
            return
        }
        val lines = ArrayList<String>()
        collect(root, lines, 0)
        val text = lines.joinToString("\n").trim()
        Snapshot.packageName = owner
        Snapshot.text = text.take(MAX_CHARS)
        Snapshot.updatedAt = System.currentTimeMillis()
        Snapshot.active = true
    }

    override fun onInterrupt() {
        Snapshot.active = false
    }

    override fun onDestroy() {
        Snapshot.active = false
        Snapshot.text = ""
        super.onDestroy()
    }

    private fun collect(node: AccessibilityNodeInfo?, lines: MutableList<String>, depth: Int) {
        if (node == null || depth > MAX_DEPTH || lines.size >= MAX_NODES) return
        // Password fields are never part of a screen reading, even if the user
        // has Screen access on while typing into another app.
        if (try { node.isPassword } catch (_: Exception) { false }) return
        val label = try {
            node.text?.toString()?.trim().orEmpty()
        } catch (_: Exception) {
            ""
        }
        val description = try {
            node.contentDescription?.toString()?.trim().orEmpty()
        } catch (_: Exception) {
            ""
        }
        val value = label.ifBlank { description }
        if (value.isNotBlank() && !lines.contains(value)) lines.add(value.take(240))
        for (i in 0 until node.childCount) {
            collect(try { node.getChild(i) } catch (_: Exception) { null }, lines, depth + 1)
        }
    }

    /** Native-only: WebView JavaScript cannot reach this object. */
    object Snapshot {
        @Volatile var active: Boolean = false
        @Volatile var text: String = ""
        @Volatile var packageName: String = ""
        @Volatile var updatedAt: Long = 0L

        fun read(): JSONObject = JSONObject()
            .put("active", active)
            .put("text", text)
            .put("package", packageName)
            .put("updatedAt", updatedAt)
    }

    companion object {
        const val SERVICE_SUFFIX = ".standalone.SantoScreenService"
        private const val MAX_CHARS = 12_000
        private const val MAX_NODES = 300
        private const val MAX_DEPTH = 24
    }
}
