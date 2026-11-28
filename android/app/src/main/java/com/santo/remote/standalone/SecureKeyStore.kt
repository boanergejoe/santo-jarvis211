package com.santo.remote.standalone

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.KeyStore
import java.security.SecureRandom
import java.security.spec.MGF1ParameterSpec
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.OAEPParameterSpec
import javax.crypto.spec.PSource
import javax.crypto.spec.SecretKeySpec

/**
 * BYOK storage for standalone mode.
 *
 * The model key is encrypted with a random AES-GCM key; that AES key is wrapped
 * by a non-exportable RSA key in the Android Keystore. SharedPreferences only
 * ever holds ciphertext. The key is returned to native callers only, never to
 * WebView JavaScript, and is never written to logs or bundled in the APK.
 */
class SecureKeyStore(context: Context) {
    private val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
    private var lastError: String = ""

    /** Why the last save failed, in words the user can act on. */
    fun lastError(): String = lastError

    fun hasSecret(): Boolean = !loadSecret().isNullOrBlank()

    fun saveSecret(value: String): Boolean {
        val secret = value.trim()
        if (secret.isEmpty()) {
            clearSecret()
            lastError = "No key was entered."
            return false
        }
        lastError = ""
        return try {
            val entry = rsaEntry()
            val aesKey = ByteArray(32).also { SecureRandom().nextBytes(it) }
            try {
                val wrapped = Cipher.getInstance(RSA_TRANSFORMATION).apply {
                    init(Cipher.ENCRYPT_MODE, entry.certificate.publicKey, oaepSpec())
                }.doFinal(aesKey)

                val aes = Cipher.getInstance(AES_TRANSFORMATION).apply {
                    init(Cipher.ENCRYPT_MODE, SecretKeySpec(aesKey, "AES"))
                }
                val iv = aes.iv
                val cipherText = aes.doFinal(secret.toByteArray(Charsets.UTF_8))

                prefs.edit()
                    .putString(KEY_WRAPPED, b64(wrapped))
                    .putString(KEY_IV, b64(iv))
                    .putString(KEY_CIPHER, b64(cipherText))
                    .apply()
                true
            } finally {
                aesKey.fill(0)
            }
        } catch (e: Exception) {
            clearSecret()
            lastError = "Android Keystore refused to store the key: " +
                (e.message ?: e.javaClass.simpleName)
            false
        }
    }

    fun loadSecret(): String? {
        val wrapped = prefs.getString(KEY_WRAPPED, null) ?: return null
        val iv = prefs.getString(KEY_IV, null) ?: return null
        val cipherText = prefs.getString(KEY_CIPHER, null) ?: return null
        return try {
            val entry = rsaEntry()
            val aesKey = Cipher.getInstance(RSA_TRANSFORMATION).apply {
                init(Cipher.DECRYPT_MODE, entry.privateKey, oaepSpec())
            }.doFinal(unb64(wrapped))
            try {
                val plain = Cipher.getInstance(AES_TRANSFORMATION).apply {
                    init(Cipher.DECRYPT_MODE, SecretKeySpec(aesKey, "AES"),
                        GCMParameterSpec(GCM_TAG_BITS, unb64(iv)))
                }.doFinal(unb64(cipherText))
                String(plain, Charsets.UTF_8)
            } finally {
                aesKey.fill(0)
            }
        } catch (e: Exception) {
            // A restored backup or changed keystore can leave unreadable data.
            // Removing it makes the UI show the honest "add key" state.
            clearSecret()
            null
        }
    }

    fun clearSecret() {
        prefs.edit()
            .remove(KEY_WRAPPED)
            .remove(KEY_IV)
            .remove(KEY_CIPHER)
            .apply()
    }

    private fun rsaEntry(): KeyStore.PrivateKeyEntry {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        if (!store.containsAlias(RSA_ALIAS)) {
            val spec = KeyGenParameterSpec.Builder(
                RSA_ALIAS,
                KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT
            )
                .setBlockModes(KeyProperties.BLOCK_MODE_ECB)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_RSA_OAEP)
                .setDigests(KeyProperties.DIGEST_SHA256)
                .setKeySize(2048)
                .build()
            KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_RSA, "AndroidKeyStore")
                .apply { init(spec) }
                .generateKey()
        }
        return store.getEntry(RSA_ALIAS, null) as? KeyStore.PrivateKeyEntry
            ?: throw IllegalStateException("Android Keystore entry unavailable")
    }

    private fun oaepSpec(): OAEPParameterSpec = OAEPParameterSpec(
        "SHA-256", "MGF1", MGF1ParameterSpec.SHA256, PSource.PSpecified.DEFAULT
    )

    private fun b64(bytes: ByteArray): String =
        Base64.encodeToString(bytes, Base64.NO_WRAP)

    private fun unb64(value: String): ByteArray = Base64.decode(value, Base64.NO_WRAP)

    private companion object {
        const val PREFS = "santo_standalone_secure"
        const val RSA_ALIAS = "santo_standalone_byok"
        const val KEY_WRAPPED = "wrapped_key"
        const val KEY_IV = "iv"
        const val KEY_CIPHER = "cipher_text"
        const val RSA_TRANSFORMATION = "RSA/ECB/OAEPWithSHA-256AndMGF1Padding"
        const val AES_TRANSFORMATION = "AES/GCM/NoPadding"
        const val GCM_TAG_BITS = 128
    }
}
