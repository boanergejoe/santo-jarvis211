package com.santo.remote

import android.content.Intent
import android.os.Bundle
import android.widget.Button
import android.widget.EditText
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import com.google.zxing.integration.android.IntentIntegrator
import com.santo.remote.standalone.StandaloneActivity

/**
 * Launcher / mode chooser. Standalone runs entirely on the phone; the remote
 * path keeps collecting the desktop dashboard address (or scanning its QR code)
 * and hands it to [RemoteActivity], which owns the locked-down remote WebView.
 */
class MainActivity : AppCompatActivity() {
    companion object {
        const val EXTRA_ORIGIN = "santo_origin"
        const val EXTRA_TARGET = "santo_target"
        private const val PREFS = "santo_remote"
        private const val KEY_ORIGIN = "origin"
    }

    private lateinit var urlField: EditText

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_setup)

        urlField = findViewById(R.id.url)
        urlField.setText(savedOrigin())

        findViewById<Button>(R.id.standalone).setOnClickListener {
            startActivity(Intent(this, StandaloneActivity::class.java))
            finish()
        }

        findViewById<Button>(R.id.connect).setOnClickListener {
            try {
                val origin = UrlRules.normalize(urlField.text.toString())
                open(origin, "$origin/login")
            } catch (e: UrlRules.InvalidDashboardUrl) {
                showError(e)
            }
        }

        findViewById<Button>(R.id.scan).setOnClickListener {
            IntentIntegrator(this)
                .setDesiredBarcodeFormats(IntentIntegrator.QR_CODE)
                .setPrompt("Scan the S.A.N.T.O desktop QR code")
                .setBeepEnabled(false)
                .initiateScan()
        }
    }

    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        val scanned = IntentIntegrator.parseActivityResult(requestCode, resultCode, data)
        if (scanned == null) {
            super.onActivityResult(requestCode, resultCode, data)
            return
        }
        val contents = scanned.contents
        if (contents.isNullOrEmpty()) return
        try {
            val (origin, target) = UrlRules.scannedTarget(contents)
            open(origin, target)
        } catch (e: UrlRules.InvalidDashboardUrl) {
            showError(e)
        }
    }

    private fun savedOrigin(): String =
        getSharedPreferences(PREFS, MODE_PRIVATE).getString(KEY_ORIGIN, "") ?: ""

    private fun open(origin: String, target: String) {
        getSharedPreferences(PREFS, MODE_PRIVATE).edit().putString(KEY_ORIGIN, origin).apply()
        startActivity(Intent(this, RemoteActivity::class.java)
            .putExtra(EXTRA_ORIGIN, origin)
            .putExtra(EXTRA_TARGET, target))
        finish()
    }

    private fun showError(error: Exception) {
        val message = if (error.message?.contains("HTTPS", ignoreCase = true) == true) {
            getString(R.string.http_rejected)
        } else {
            getString(R.string.bad_url)
        }
        Toast.makeText(this, message, Toast.LENGTH_LONG).show()
    }
}
