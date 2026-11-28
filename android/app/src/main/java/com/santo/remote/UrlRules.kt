package com.santo.remote

import android.net.Uri

/**
 * The wrapper only ever talks to one dashboard origin. That is the whole
 * security boundary: no arbitrary URLs, no userinfo, and no TLS-downgrade
 * escape hatch. Debug builds may use http://localhost because `adb reverse`
 * makes the test dashboard a loopback secure context; release builds never do.
 */
object UrlRules {
    class InvalidDashboardUrl(message: String) : IllegalArgumentException(message)

    fun normalize(input: String): String {
        var value = input.trim().trimEnd('/')
        if (value.isEmpty()) throw InvalidDashboardUrl("Empty dashboard address")
        if (!value.contains("://")) value = "https://$value"

        val uri = Uri.parse(value)
        val scheme = (uri.scheme ?: "").lowercase()
        val host = uri.host
        if (host.isNullOrEmpty()) throw InvalidDashboardUrl("No host in dashboard address")
        if (uri.userInfo != null) throw InvalidDashboardUrl("Credentials in dashboard address are not allowed")
        if (scheme != "https" && scheme != "http") {
            throw InvalidDashboardUrl("Only HTTPS dashboard addresses are accepted")
        }
        if (scheme == "http" && !isDebugLocalhost(host)) {
            throw InvalidDashboardUrl("HTTPS is required")
        }

        val defaultPort = if (scheme == "https") 443 else 80
        val port = uri.port
        val suffix = if (port != -1 && port != defaultPort) ":$port" else ""
        return "$scheme://$host$suffix"
    }

    fun manualTarget(input: String): String = "${normalize(input)}/login"

    /** QR codes from the desktop carry a full URL, often /auto-login?key=… */
    fun scannedTarget(contents: String): Pair<String, String> {
        val value = contents.trim()
        val origin = normalize(value)
        // A QR code without a scheme must still produce a loadable URL.
        // Rebuilding it from the validated origin avoids handing WebView a
        // bare "host/auto-login?key=…" string, which it treats as a search.
        val uri = Uri.parse(if (value.contains("://")) value else "https://$value")
        val path = uri.path ?: ""
        if (!path.startsWith("/auto-login")) return origin to "$origin/login"
        val query = uri.query?.let { "?$it" } ?: ""
        val fragment = uri.fragment?.let { "#$it" } ?: ""
        return origin to "$origin$path$query$fragment"
    }

    fun sameOrigin(url: String, origin: String): Boolean {
        val u = Uri.parse(url)
        val o = Uri.parse(origin)
        // "https://attacker@trusted" parses with a trusted host but is not a
        // URL the dashboard ever produced. Refuse userinfo in either side.
        if (u.userInfo != null || o.userInfo != null) return false
        val us = (u.scheme ?: "").lowercase()
        val os = (o.scheme ?: "").lowercase()
        val uh = u.host ?: return false
        val oh = o.host ?: return false
        return us == os && uh.equals(oh, ignoreCase = true) && portOf(u, us) == portOf(o, os)
    }

    private fun portOf(uri: Uri, scheme: String): Int {
        val explicit = uri.port
        if (explicit != -1) return explicit
        return if (scheme == "https") 443 else 80
    }

    private fun isDebugLocalhost(host: String): Boolean =
        BuildConfig.ALLOW_DEBUG_HTTP_LOCALHOST && host.equals("localhost", ignoreCase = true)
}
