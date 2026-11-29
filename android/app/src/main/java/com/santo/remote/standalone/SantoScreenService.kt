package com.santo.remote.standalone

import android.accessibilityservice.AccessibilityService
import android.os.Handler
import android.os.Looper
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import org.json.JSONObject
import java.util.ArrayDeque
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

/**
 * User-enabled screen reading and call-button tapping for standalone tasks.
 *
 * Android Accessibility is the only normal-app API that can read the text of
 * whatever is on screen, or tap a visible control in another app. It stays OFF
 * until the user switches it on in Android settings. The reading half keeps one
 * in-memory snapshot of visible text; it does not record video, take
 * screenshots, store history or report anything until a model tool call asks
 * for the screen in response to a user request.
 *
 * The tapping half is deliberately narrow. It never types, scrolls, navigates,
 * fills a form or dismisses a dialog. It only performs ACTION_CLICK on a visible,
 * enabled control whose label is an allow-listed call/voice/video/join phrase,
 * and it refuses to click an "end", "hang up", "decline" or "cancel" control.
 * It can only work while the user has enabled S.A.N.T.O as an accessibility
 * service and has the target chat or meeting on screen. Apps change their
 * layouts, so a failed search is reported honestly rather than guessed at.
 */
class SantoScreenService : AccessibilityService() {
    override fun onServiceConnected() {
        super.onServiceConnected()
        Snapshot.active = true
        Click.instance = this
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
        if (Click.instance === this) Click.instance = null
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

    /** Runs on the accessibility main thread; never called from JavaScript. */
    private fun tapCallButton(mode: String, packageHint: String): JSONObject {
        val root = try {
            rootInActiveWindow
        } catch (_: Exception) {
            null
        } ?: return result(false, "I cannot see an open app right now. Open the chat or meeting first.")
        val owner = root.packageName?.toString().orEmpty().take(120)
        if (owner.equals(packageName, true)) {
            return result(false, "S.A.N.T.O is in front. Open the chat or meeting you want to call, then ask me again.")
        }
        if (packageHint.isNotBlank() && !owner.contains(packageHint, true)) {
            return result(false, "$owner is in front, not $packageHint. Open the right app first.")
        }

        val queue = ArrayDeque<AccessibilityNodeInfo>()
        queue.add(root)
        val candidates = mutableListOf<Pair<AccessibilityNodeInfo, String>>()
        var visited = 0
        while (queue.isNotEmpty() && visited < MAX_NODES && candidates.size < MAX_NODES) {
            val node = queue.removeFirst()
            visited++
            if (try { node.isPassword } catch (_: Exception) { false }) continue
            val label = try {
                node.text?.toString()?.trim().orEmpty().ifBlank {
                    node.contentDescription?.toString()?.trim().orEmpty()
                }
            } catch (_: Exception) {
                ""
            }
            val clickable = try { node.isClickable && node.isEnabled } catch (_: Exception) { false }
            if (clickable && label.isNotBlank()) {
                val score = score(label, mode)
                if (score > 0) candidates.add(node to label.take(80))
            }
            for (i in 0 until node.childCount) {
                val child = try { node.getChild(i) } catch (_: Exception) { null }
                if (child != null) queue.add(child)
            }
        }
        val best = candidates.sortedByDescending { score(it.second, mode) }.firstOrNull()
            ?: return result(false, "I could not find a visible call or join button in $owner. Apps change their layout; tap it yourself if you can see it.")
        val tapped = try {
            best.first.performAction(AccessibilityNodeInfo.ACTION_CLICK)
        } catch (_: Exception) {
            false
        }
        return if (tapped) result(true, "Tapped “${best.second}” in $owner. The call is now in that app; I cannot confirm it connected.")
        else result(false, "I found “${best.second}” in $owner but Android would not let me tap it.")
    }

    private fun score(label: String, mode: String): Int {
        val text = label.lowercase()
        if (BLOCKED.any { text.contains(it) }) return 0
        return when (mode.lowercase()) {
            "video" -> when {
                text.contains("video call") || text.contains("video") -> 5
                text.contains("call") || text.contains("join") -> 3
                else -> 0
            }
            "join" -> when {
                text.contains("join") -> 5
                text.contains("call") || text.contains("start") -> 3
                else -> 0
            }
            else -> when {
                text == "call" || text.contains("voice call") || text.contains("audio call") -> 5
                text.contains("call") || text.contains("join") || text.contains("dial") -> 3
                else -> 0
            }
        }
    }

    private fun result(ok: Boolean, text: String): JSONObject =
        JSONObject().put("ok", ok).put("text", text)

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

    /**
     * Entrypoint used by PhoneTools from a worker thread. The click itself runs
     * on Android's main/accessibility thread and is bounded so a stalled app
     * cannot leave the assistant hanging.
     */
    object Click {
        @Volatile var instance: SantoScreenService? = null
        private val main = Handler(Looper.getMainLooper())

        fun request(mode: String, packageHint: String): JSONObject {
            val service = instance ?: return JSONObject()
                .put("ok", false)
                .put("text", "Screen access is off. Open Settings → Phone access → Screen access and turn on S.A.N.T.O, then try again.")
            val box = arrayOfNulls<JSONObject>(1)
            val latch = CountDownLatch(1)
            main.post {
                try {
                    box[0] = service.tapCallButton(mode.trim().ifEmpty { "voice" },
                        packageHint.trim().take(80))
                } catch (e: Exception) {
                    box[0] = JSONObject().put("ok", false)
                        .put("text", "The call button could not be tapped: ${e.message ?: "Android refused"}")
                } finally {
                    latch.countDown()
                }
            }
            if (!latch.await(4, TimeUnit.SECONDS)) {
                return JSONObject().put("ok", false)
                    .put("text", "The open app did not respond in time. I did not tap anything.")
            }
            return box[0] ?: JSONObject().put("ok", false)
                .put("text", "Android returned no result. I did not tap anything.")
        }
    }

    companion object {
        const val SERVICE_SUFFIX = ".standalone.SantoScreenService"
        private const val MAX_CHARS = 12_000
        private const val MAX_NODES = 300
        private const val MAX_DEPTH = 24
        private val BLOCKED = listOf(
            "end call", "hang up", "decline", "reject", "cancel", "delete",
            "remove", "block", "report", "mute video", "turn off camera"
        )
    }
}
