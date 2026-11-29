package com.santo.remote.standalone

import android.annotation.SuppressLint
import android.content.Intent
import android.os.Bundle
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import com.santo.remote.BuildConfig
import com.santo.remote.MainActivity
import com.santo.remote.R

/** Hosts the bundled standalone assistant shell. No desktop URL is involved. */
class StandaloneActivity : AppCompatActivity() {
    private lateinit var web: WebView
    private lateinit var bridge: SantoBridge

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_standalone)

        WebView.setWebContentsDebuggingEnabled(BuildConfig.DEBUG)
        web = findViewById(R.id.web)
        web.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            databaseEnabled = true
            allowFileAccess = true
            allowContentAccess = false
            mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
            setGeolocationEnabled(false)
            cacheMode = WebSettings.LOAD_NO_CACHE
            userAgentString = "$userAgentString SantoStandalone/1.0"
        }
        web.settings.setAllowUniversalAccessFromFileURLs(false)
        web.settings.setAllowFileAccessFromFileURLs(false)

        bridge = SantoBridge(this, web, StandaloneRepository(this))
        web.addJavascriptInterface(bridge, "SantoBridge")
        // Rebuild local daily alarms after an update or a restart. Unchanged
        // tasks get a fresh alarm for the next chosen time; paused ones do not.
        DailyTaskScheduler.reschedule(applicationContext)
        web.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                val url = request.url.toString()
                if (url == "about:blank" || url.startsWith(ASSET_ROOT)) return false
                Toast.makeText(this@StandaloneActivity, R.string.navigation_blocked, Toast.LENGTH_LONG).show()
                return true
            }
        }

        web.loadUrl(ASSET_ROOT + "index.html")
    }

    override fun onResume() {
        super.onResume()
        inForeground = true
    }

    override fun onPause() {
        super.onPause()
        inForeground = false
    }

    override fun onRequestPermissionsResult(
        requestCode: Int,
        permissions: Array<String>,
        grantResults: IntArray
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == SantoBridge.REQ_MIC) {
            bridge.onMicrophonePermissionResult(grantResults)
        } else if (requestCode == PhoneTools.REQ_TOOL) {
            bridge.onToolPermissionResult(permissions, grantResults)
        }
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        startActivity(Intent(this, MainActivity::class.java))
        finish()
    }

    override fun onDestroy() {
        if (::bridge.isInitialized) bridge.shutdown()
        if (::web.isInitialized) web.destroy()
        super.onDestroy()
    }

    companion object {
        const val ASSET_ROOT = "file:///android_asset/standalone/"

        /** Used to refuse invisible Allow/Deny prompts while the app is behind other apps. */
        @Volatile var inForeground: Boolean = false
    }
}
