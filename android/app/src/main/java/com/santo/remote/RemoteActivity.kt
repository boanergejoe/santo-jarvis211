package com.santo.remote

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.app.DownloadManager
import android.content.ContentValues
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Environment
import android.provider.MediaStore
import android.util.Base64
import android.util.Log
import android.webkit.JsPromptResult
import android.webkit.PermissionRequest
import android.webkit.SslErrorHandler
import android.webkit.URLUtil
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream

class RemoteActivity : AppCompatActivity() {
    companion object {
        private const val REQ_FILE = 1201
        private const val REQ_MIC = 1202
        private const val DOWNLOAD_PROMPT = "santo-download"
        private const val TAG = "SantoWrapper"
        // prompt() crosses the WebView IPC as one string; keep authenticated
        // downloads small enough that a blob cannot stall or exhaust it.
        private const val MAX_DOWNLOAD_BYTES = 20L * 1024 * 1024
        private const val MAX_DOWNLOAD_CHARS = MAX_DOWNLOAD_BYTES * 4 / 3 + 1024
    }

    private lateinit var web: WebView
    private lateinit var origin: String
    private var filePathCallback: ValueCallback<Array<Uri>>? = null
    private var pendingMicRequest: PermissionRequest? = null

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_remote)

        origin = intent.getStringExtra(MainActivity.EXTRA_ORIGIN) ?: ""
        val target = intent.getStringExtra(MainActivity.EXTRA_TARGET) ?: ""
        if (origin.isEmpty() || target.isEmpty() || !UrlRules.sameOrigin(target, origin)) {
            Toast.makeText(this, R.string.bad_url, Toast.LENGTH_LONG).show()
            finish()
            return
        }

        findViewById<TextView>(R.id.server).text = origin.replace("https://", "").replace("http://", "")
        findViewById<Button>(R.id.change).setOnClickListener {
            startActivity(Intent(this, MainActivity::class.java))
            finish()
        }

        WebView.setWebContentsDebuggingEnabled(BuildConfig.DEBUG)

        web = findViewById(R.id.web)
        web.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            databaseEnabled = true
            mediaPlaybackRequiresUserGesture = false
            mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
            allowFileAccess = false
            allowContentAccess = true
            setGeolocationEnabled(false)
            cacheMode = WebSettings.LOAD_DEFAULT
            userAgentString = "$userAgentString SantoRemote/1.0"
        }

        web.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                val url = request.url.toString()
                // blob: URLs are created by the selected page itself (worker
                // scripts, authenticated download blobs). data: is allowed only
                // for subresources — a top-level data: document would escape
                // the origin lock with a fresh script context.
                if (url == "about:blank" || url.startsWith("blob:")) return false
                if (url.startsWith("data:") && !request.isForMainFrame) return false
                if (UrlRules.sameOrigin(url, origin)) return false
                Toast.makeText(this@RemoteActivity, R.string.navigation_blocked, Toast.LENGTH_LONG).show()
                return true
            }

            override fun onReceivedSslError(view: WebView, handler: SslErrorHandler, error: android.net.http.SslError?) {
                // Never proceed() on a certificate error.
                handler.cancel()
                Toast.makeText(this@RemoteActivity, R.string.certificate_rejected, Toast.LENGTH_LONG).show()
            }

            override fun onPageFinished(view: WebView, url: String) {
                Log.d(TAG, "page finished: $url")
                installDownloadHook(view)
            }
        }

        web.webChromeClient = object : WebChromeClient() {
            override fun onPermissionRequest(request: PermissionRequest) {
                val wanted = request.resources
                Log.d(TAG, "WebView permission request: ${wanted.joinToString()}")
                if (wanted.any { it != PermissionRequest.RESOURCE_AUDIO_CAPTURE }) {
                    Log.w(TAG, "Denied non-microphone WebView resource")
                    request.deny()
                    return
                }
                if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
                    Log.d(TAG, "Granting WebView microphone")
                    request.grant(arrayOf(PermissionRequest.RESOURCE_AUDIO_CAPTURE))
                } else {
                    pendingMicRequest = request
                    requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), REQ_MIC)
                }
            }

            override fun onShowFileChooser(
                view: WebView,
                callback: ValueCallback<Array<Uri>>,
                params: FileChooserParams
            ): Boolean {
                filePathCallback?.onReceiveValue(null)
                filePathCallback = callback
                val chooser = Intent(Intent.ACTION_GET_CONTENT).apply {
                    type = "*/*"
                    addCategory(Intent.CATEGORY_OPENABLE)
                    if (params.mode == FileChooserParams.MODE_OPEN_MULTIPLE) {
                        putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true)
                    }
                }
                startActivityForResult(Intent.createChooser(chooser, "Choose a file"), REQ_FILE)
                return true
            }

            override fun onJsPrompt(
                view: WebView,
                url: String,
                message: String,
                defaultValue: String,
                result: JsPromptResult
            ): Boolean {
                if (message != DOWNLOAD_PROMPT) return super.onJsPrompt(view, url, message, defaultValue, result)
                // Only the selected dashboard frame may ask the native bridge
                // to write a file. An embedded cross-origin frame must not be
                // able to reach it through prompt().
                if (!UrlRules.sameOrigin(url, origin)) {
                    Log.w(TAG, "Denied download bridge from $url")
                    result.cancel()
                    return true
                }
                try {
                    if (defaultValue.length > MAX_DOWNLOAD_CHARS) {
                        throw IllegalStateException("download exceeds limit")
                    }
                    val payload = JSONObject(defaultValue)
                    Log.d(TAG, "Saving WebView download ${payload.getString("name")}")
                    saveBase64Download(payload.getString("name"), payload.getString("data"))
                    result.confirm()
                } catch (e: Exception) {
                    Log.e(TAG, "WebView download failed", e)
                    val message = if (e.message?.contains("limit") == true) {
                        R.string.download_too_large
                    } else {
                        R.string.download_failed
                    }
                    Toast.makeText(this@RemoteActivity, message, Toast.LENGTH_LONG).show()
                    result.cancel()
                }
                return true
            }
        }

        web.setDownloadListener { url, _, contentDisposition, mimeType, _ ->
            if (!UrlRules.sameOrigin(url, origin)) {
                Toast.makeText(this, R.string.navigation_blocked, Toast.LENGTH_LONG).show()
                return@setDownloadListener
            }
            val name = safeName(URLUtil.guessFileName(url, contentDisposition, mimeType))
            val request = DownloadManager.Request(Uri.parse(url))
                .setTitle(name)
                .setMimeType(mimeType ?: "application/octet-stream")
                .setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
                .setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, name)
            getSystemService(DownloadManager::class.java).enqueue(request)
        }

        web.loadUrl(target)
    }

    override fun onRequestPermissionsResult(
        requestCode: Int,
        permissions: Array<String>,
        grantResults: IntArray
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode != REQ_MIC) return
        val granted = grantResults.isNotEmpty() && grantResults[0] == PackageManager.PERMISSION_GRANTED
        Log.d(TAG, "Runtime microphone permission granted=$granted")
        val request = pendingMicRequest
        pendingMicRequest = null
        if (request == null) return
        try {
            if (granted) request.grant(arrayOf(PermissionRequest.RESOURCE_AUDIO_CAPTURE))
            else request.deny()
        } catch (_: Exception) {
            // The page navigated away while the permission dialog was open.
        }
    }

    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        if (requestCode != REQ_FILE) {
            super.onActivityResult(requestCode, resultCode, data)
            return
        }
        val callback = filePathCallback
        filePathCallback = null
        if (callback == null) return
        val uris = if (resultCode == Activity.RESULT_OK && data != null) {
            val clip = data.clipData
            when {
                clip != null && clip.itemCount > 0 ->
                    Array(clip.itemCount) { clip.getItemAt(it).uri }
                data.data != null -> arrayOf(data.data!!)
                else -> emptyArray()
            }
        } else {
            emptyArray()
        }
        callback.onReceiveValue(uris)
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        if (::web.isInitialized && web.canGoBack()) web.goBack() else super.onBackPressed()
    }

    private fun installDownloadHook(view: WebView) {
        // The PWA's authenticated downloads are blob URLs. A prompt() is used
        // as the bridge because evaluateJavascript cannot await a Promise on
        // older WebViews; onJsPrompt above intercepts it without any UI.
        view.evaluateJavascript(
            """(function(){
              window.__santoWrapper = true;
              window.__santoDownloadHook = function(name, url) {
                var limit = ${MAX_DOWNLOAD_BYTES};
                console.log('SantoWrapper hook called for ' + name);
                fetch(url).then(function(r) { return r.blob(); })
                  .then(function(b) {
                    if (b.size > limit) throw new Error('download exceeds limit');
                    return new Promise(function(resolve) {
                      var reader = new FileReader();
                      reader.onload = function() { resolve(reader.result); };
                      reader.readAsDataURL(b);
                    });
                  })
                  .then(function(data) {
                    if (data.length > ${MAX_DOWNLOAD_CHARS}) throw new Error('download exceeds limit');
                    window.prompt('santo-download',
                      JSON.stringify({ name: name, data: data }));
                  })
                  .catch(function(e) {
                    console.log('SantoWrapper download skipped: ' + e.message);
                  });
              };
              console.log('SantoWrapper hook installed');
              return true;
            })()""") { value -> Log.d(TAG, "hook install result=$value") }
    }

    private fun saveBase64Download(rawName: String, dataUrl: String) {
        val comma = dataUrl.indexOf(',')
        if (comma == -1) throw IllegalStateException("malformed download payload")
        val payload = dataUrl.substring(comma + 1)
        if (payload.length > MAX_DOWNLOAD_CHARS) {
            throw IllegalStateException("download exceeds limit")
        }
        val bytes = Base64.decode(payload, Base64.DEFAULT)
        if (bytes.size > MAX_DOWNLOAD_BYTES) {
            throw IllegalStateException("download exceeds limit")
        }
        val name = safeName(rawName)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            val values = ContentValues().apply {
                put(MediaStore.Downloads.DISPLAY_NAME, name)
                put(MediaStore.Downloads.MIME_TYPE, "application/octet-stream")
                put(MediaStore.Downloads.RELATIVE_PATH, "${Environment.DIRECTORY_DOWNLOADS}/Santo")
                put(MediaStore.MediaColumns.IS_PENDING, 1)
            }
            val uri = contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
                ?: throw IllegalStateException("Downloads collection unavailable")
            try {
                contentResolver.openOutputStream(uri)?.use { it.write(bytes) }
                    ?: throw IllegalStateException("Could not open download stream")
                values.clear()
                values.put(MediaStore.MediaColumns.IS_PENDING, 0)
                contentResolver.update(uri, values, null, null)
            } catch (e: Exception) {
                // Do not leave a zero-byte pending row in Downloads on failure.
                contentResolver.delete(uri, null, null)
                throw e
            }
        } else {
            val dir = Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS)
            dir.mkdirs()
            val file = File(dir, name)
            try {
                FileOutputStream(file).use { it.write(bytes) }
            } catch (e: Exception) {
                file.delete()
                throw e
            }
        }
        Toast.makeText(this, R.string.download_saved, Toast.LENGTH_LONG).show()
    }

    private fun safeName(name: String): String {
        val cleaned = File(name).name
            .replace(Regex("[/\\\\:]"), "_")
            .map { ch -> if (ch.code in 0..31 || ch.code == 127) '_' else ch }
            .joinToString("")
            .trim()
            .trimStart('.')
            .take(120)
        return cleaned.ifEmpty { "santo-download" }
    }
}
