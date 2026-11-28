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
        val aesKey = ByteArray(32)
        // One flat try: the earlier nested version lost its finally block and
        // sent the Kotlin compiler's control-flow checker into an infinite
        // recursion. Keeping the AES bytes inside this block also guarantees
        // they are wiped on every path.
        val saved = try {
            // Hold the old ciphertext until the new one is on disk. A failed
            // replacement must not destroy a key that worked before.
            val previousWrapped = prefs.getString(KEY_WRAPPED, null)
            val previousIv = prefs.getString(KEY_IV, null)
            val previousCipher = prefs.getString(KEY_CIPHER, null)

            SecureRandom().nextBytes(aesKey)
            val entry = rsaEntry()
            val wrapped = Cipher.getInstance(RSA_TRANSFORMATION).apply {
                init(Cipher.ENCRYPT_MODE, entry.certificate.publicKey, oaepSpec())
            }.doFinal(aesKey)

            val aes = Cipher.getInstance(AES_TRANSFORMATION).apply {
                init(Cipher.ENCRYPT_MODE, SecretKeySpec(aesKey, "AES"))
            }
            val iv = aes.iv
            val cipherText = aes.doFinal(secret.toByteArray(Charsets.UTF_8))

            // commit(), not apply(): a "saved" key that has not reached disk
            // can vanish when the app is killed a moment later.
            val written = prefs.edit()
                .putString(KEY_WRAPPED, b64(wrapped))
                .putString(KEY_IV, b64(iv))
                .putString(KEY_CIPHER, b64(cipherText))
                .commit()
            if (!written) {
                prefs.edit()
                    .putString(KEY_WRAPPED, previousWrapped)
                    .putString(KEY_IV, previousIv)
                    .putString(KEY_CIPHER, previousCipher)
                    .commit()
                lastError = "Android could not write the key to this phone."
            }
            written
        } catch (e: Exception) {
            lastError = "Android Keystore refused to store the key: " +
                (e.message ?: e.javaClass.simpleName)
            false
        } finally {
            aesKey.fill(0)
        }
        return saved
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
            // A locked keystore, a restored backup or a transient hardware
            // failure can make a GOOD key temporarily unreadable. Deleting the
            // ciphertext here used to turn that into a permanently lost key:
            // the UI showed "add key" and the next save overwrote it. Report
            // the problem instead and leave the stored bytes untouched.
            lastError = "The stored key could not be read just now: " +
                (e.message ?: e.javaClass.simpleName)
            null
        }
    }

    fun clearSecret() {
        prefs.edit()
            .remove(KEY_WRAPPED)
            .remove(KEY_IV)
            .remove(KEY_CIPHER)
            .commit()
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
