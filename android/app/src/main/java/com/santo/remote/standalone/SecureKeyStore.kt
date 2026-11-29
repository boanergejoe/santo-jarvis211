package com.santo.remote.standalone

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.Key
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
 * The model key is always AES-GCM encrypted before it reaches SharedPreferences.
 * Normally the AES key is wrapped by a non-exportable RSA key in the Android
 * Keystore. Some phones have no RSA in that provider (the error is literally
 * "no such algorithm: RSA for provider AndroidKeyStore"); on those devices the
 * app falls back to a Keystore AES key, then to a device-local AES key stored
 * beside the ciphertext. The last tier is not hardware-backed and is disclosed
 * to the user. No tier ever stores the plaintext key. It is returned to native
 * callers only, never to WebView JavaScript, and is never written to logs.
 */
class SecureKeyStore(context: Context) {
    private val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
    private var lastError: String = ""

    /** Why the last save failed, in words the user can act on. */
    fun lastError(): String = lastError

    /** True when this phone needed the weaker, non-Keystore storage tier. */
    fun usesSoftwareFallback(): Boolean =
        prefs.getString(KEY_SCHEME, SCHEME_RSA) == SCHEME_SOFTWARE_AES

    fun hasSecret(): Boolean = !loadSecret().isNullOrBlank()

    fun saveSecret(value: String): Boolean {
        val secret = value.trim()
        if (secret.isEmpty()) {
            clearSecret()
            lastError = "No key was entered."
            return false
        }
        lastError = ""
        val scratch = ByteArray(32)
        val saved = try {
            // Hold the old record until the new one is on disk. A failed
            // replacement must not destroy a key that worked before.
            val previous = Stored(
                prefs.getString(KEY_SCHEME, SCHEME_RSA) ?: SCHEME_RSA,
                prefs.getString(KEY_WRAPPED, null).orEmpty(),
                prefs.getString(KEY_IV, null).orEmpty(),
                prefs.getString(KEY_CIPHER, null).orEmpty()
            )
            val stored = encrypt(secret, scratch)

            // commit(), not apply(): a "saved" key that has not reached disk
            // can vanish when the app is killed a moment later.
            val written = prefs.edit()
                .putString(KEY_SCHEME, stored.scheme)
                .putString(KEY_WRAPPED, stored.wrapped)
                .putString(KEY_IV, stored.iv)
                .putString(KEY_CIPHER, stored.cipher)
                .commit()
            if (!written) {
                prefs.edit()
                    .putString(KEY_SCHEME, previous.scheme)
                    .putString(KEY_WRAPPED, previous.wrapped)
                    .putString(KEY_IV, previous.iv)
                    .putString(KEY_CIPHER, previous.cipher)
                    .commit()
                lastError = "Android could not write the key to this phone."
            }
            written
        } catch (e: Exception) {
            lastError = "Android could not protect the key on this phone: " +
                (e.message ?: e.javaClass.simpleName)
            false
        } finally {
            scratch.fill(0)
        }
        return saved
    }

    /** Try the strongest tier this phone supports; never persist plaintext. */
    private fun encrypt(secret: String, scratch: ByteArray): Stored {
        val plain = secret.toByteArray(Charsets.UTF_8)
        try {
            SecureRandom().nextBytes(scratch)
            val entry = rsaEntry()
            val wrapped = Cipher.getInstance(RSA_TRANSFORMATION).apply {
                init(Cipher.ENCRYPT_MODE, entry.certificate.publicKey, oaepSpec())
            }.doFinal(scratch)
            val aes = aesCipher(Cipher.ENCRYPT_MODE, SecretKeySpec(scratch, "AES"), null)
            return Stored(SCHEME_RSA, b64(wrapped), b64(aes.iv), b64(aes.doFinal(plain)))
        } catch (_: Exception) {
            // This device's AndroidKeyStore has no RSA. Try its AES key.
        }
        try {
            val aes = aesCipher(Cipher.ENCRYPT_MODE, keystoreAesKey(), null)
            return Stored(SCHEME_KEYSTORE_AES, "", b64(aes.iv), b64(aes.doFinal(plain)))
        } catch (_: Exception) {
            // No usable Keystore AES either. Keep the key usable on this phone.
        }
        SecureRandom().nextBytes(scratch)
        val aes = aesCipher(Cipher.ENCRYPT_MODE, SecretKeySpec(scratch, "AES"), null)
        return Stored(SCHEME_SOFTWARE_AES, b64(scratch), b64(aes.iv), b64(aes.doFinal(plain)))
    }

    fun loadSecret(): String? {
        val scheme = prefs.getString(KEY_SCHEME, SCHEME_RSA) ?: SCHEME_RSA
        val wrapped = prefs.getString(KEY_WRAPPED, null) ?: return null
        val iv = prefs.getString(KEY_IV, null) ?: return null
        val cipherText = prefs.getString(KEY_CIPHER, null) ?: return null
        return try {
            // Unwrap with the same tier that wrote the record. Old installs
            // have no scheme field, so RSA stays the default for them.
            val (keyBytes, key) = when (scheme) {
                SCHEME_RSA -> {
                    val entry = rsaEntry()
                    val bytes = Cipher.getInstance(RSA_TRANSFORMATION).apply {
                        init(Cipher.DECRYPT_MODE, entry.privateKey, oaepSpec())
                    }.doFinal(unb64(wrapped))
                    Pair(bytes, SecretKeySpec(bytes, "AES") as Key)
                }
                SCHEME_KEYSTORE_AES -> Pair(ByteArray(0), keystoreAesKey())
                SCHEME_SOFTWARE_AES -> {
                    val bytes = unb64(wrapped)
                    Pair(bytes, SecretKeySpec(bytes, "AES") as Key)
                }
                else -> throw IllegalStateException("Unknown key storage scheme")
            }
            try {
                val clear = aesCipher(
                    Cipher.DECRYPT_MODE, key, GCMParameterSpec(GCM_TAG_BITS, unb64(iv))
                ).doFinal(unb64(cipherText))
                String(clear, Charsets.UTF_8)
            } finally {
                keyBytes.fill(0)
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
            .remove(KEY_SCHEME)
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

    private fun keystoreAesKey(): Key {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        if (!store.containsAlias(AES_ALIAS)) {
            val spec = KeyGenParameterSpec.Builder(
                AES_ALIAS,
                KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT
            )
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .build()
            KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
                .apply { init(spec) }
                .generateKey()
        }
        return store.getKey(AES_ALIAS, null)
            ?: throw IllegalStateException("Android Keystore AES entry unavailable")
    }

    private fun aesCipher(mode: Int, key: Key, spec: GCMParameterSpec?): Cipher =
        Cipher.getInstance(AES_TRANSFORMATION).apply {
            if (spec == null) init(mode, key) else init(mode, key, spec)
        }

    private fun oaepSpec(): OAEPParameterSpec = OAEPParameterSpec(
        "SHA-256", "MGF1", MGF1ParameterSpec.SHA256, PSource.PSpecified.DEFAULT
    )

    private fun b64(bytes: ByteArray): String =
        Base64.encodeToString(bytes, Base64.NO_WRAP)

    private fun unb64(value: String): ByteArray = Base64.decode(value, Base64.NO_WRAP)

    private data class Stored(
        val scheme: String,
        val wrapped: String,
        val iv: String,
        val cipher: String
    )

    private companion object {
        const val PREFS = "santo_standalone_secure"
        const val RSA_ALIAS = "santo_standalone_byok"
        const val AES_ALIAS = "santo_standalone_byok_aes"
        const val KEY_SCHEME = "scheme"
        const val KEY_WRAPPED = "wrapped_key"
        const val KEY_IV = "iv"
        const val KEY_CIPHER = "cipher_text"
        const val SCHEME_RSA = "rsa"
        const val SCHEME_KEYSTORE_AES = "keystore_aes"
        const val SCHEME_SOFTWARE_AES = "software_aes"
        const val RSA_TRANSFORMATION = "RSA/ECB/OAEPWithSHA-256AndMGF1Padding"
        const val AES_TRANSFORMATION = "AES/GCM/NoPadding"
        const val GCM_TAG_BITS = 128
    }
}
