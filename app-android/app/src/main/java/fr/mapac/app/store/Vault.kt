package fr.mapac.app.store

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/** Coffre local : valeurs chiffrées AES-256-GCM avec une clé non exportable de l'Android Keystore. */
interface Vault {
    fun get(key: String): String?
    fun put(key: String, value: String?)
    fun clear()

    companion object {
        const val URL = "server_url"
        const val DEVICE_ID = "device_id"
        const val DEVICE_SECRET = "device_secret"
        const val TOKEN = "session_token"
        const val LAST_ALERT = "last_alert_id"
    }
}

class KeystoreVault(context: Context) : Vault {
    private val prefs = context.getSharedPreferences("mapac_vault", Context.MODE_PRIVATE)
    private val alias = "mapac_vault_key"

    private fun key(): SecretKey {
        val ks = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (ks.getKey(alias, null) as? SecretKey)?.let { return it }
        val gen = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        gen.init(KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .setKeySize(256).build())
        return gen.generateKey()
    }

    @Synchronized override fun get(key: String): String? {
        val stored = prefs.getString(key, null) ?: return null
        return try {
            val raw = Base64.decode(stored, Base64.NO_WRAP)
            val c = Cipher.getInstance("AES/GCM/NoPadding")
            c.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, raw, 0, 12))
            String(c.doFinal(raw, 12, raw.size - 12), Charsets.UTF_8)
        } catch (e: Exception) {
            null
        }
    }

    @Synchronized override fun put(key: String, value: String?) {
        if (value == null) { prefs.edit().remove(key).apply(); return }
        val out = try { encrypt(value) } catch (e: Exception) {
            // Clé du Keystore devenue inutilisable (restauration, changement de verrouillage) : on la recrée une fois.
            runCatching { KeyStore.getInstance("AndroidKeyStore").apply { load(null) }.deleteEntry(alias) }
            encrypt(value)
        }
        prefs.edit().putString(key, Base64.encodeToString(out, Base64.NO_WRAP)).apply()
    }

    private fun encrypt(value: String): ByteArray {
        val c = Cipher.getInstance("AES/GCM/NoPadding")
        c.init(Cipher.ENCRYPT_MODE, key())
        return c.iv + c.doFinal(value.toByteArray(Charsets.UTF_8))
    }

    @Synchronized override fun clear() { prefs.edit().clear().apply() }
}

/** Coffre en mémoire (tests). */
class MemoryVault : Vault {
    private val m = HashMap<String, String>()
    override fun get(key: String) = m[key]
    override fun put(key: String, value: String?) { if (value == null) m.remove(key) else m[key] = value }
    override fun clear() = m.clear()
}
