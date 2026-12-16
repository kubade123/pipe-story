package app.pipestory.companion

import android.content.SharedPreferences
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * The device token the PC gave at pairing, encrypted (AES-GCM) with a key that never
 * leaves the Android Keystore. A token kept in plain prefs by an older version is moved
 * over on first read. If the Keystore cannot be used at all, the plain token is kept
 * (the phone stays paired) and the move is tried again next time.
 */
object TokenBox {
  const val KEY = "token_enc"
  private const val PLAIN = "token"
  private const val ALIAS = "pipestory-token"
  @Volatile private var cached: String? = null

  fun read(prefs: SharedPreferences): String? {
    cached?.let { return it }
    synchronized(this) {
      cached?.let { return it }
      val enc = prefs.getString(KEY, null)
      if (enc != null) {
        val t = try { decrypt(enc) } catch (e: Exception) { null }
        if (t != null) { cached = t; return t }
      }
      val plain = prefs.getString(PLAIN, null) ?: return null
      write(prefs, plain)
      return plain
    }
  }

  fun write(prefs: SharedPreferences, token: String) = synchronized(this) {
    cached = token
    val enc = try { encrypt(token) } catch (e: Exception) { null }
    if (enc != null) prefs.edit().putString(KEY, enc).remove(PLAIN).commit()
    else prefs.edit().putString(PLAIN, token).remove(KEY).commit()
  }

  fun forget() { cached = null }

  private fun key(alias: String): SecretKey {
    val ks = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
    (ks.getEntry(alias, null) as? KeyStore.SecretKeyEntry)?.let { return it.secretKey }
    val g = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
    g.init(KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
      .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
      .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
      .setKeySize(256)
      .build())
    return g.generateKey()
  }

  /** `s` wrapped with the Keystore key `alias` (AES-GCM; the key never leaves the Keystore). */
  fun encrypt(s: String, alias: String = ALIAS): String {
    val c = Cipher.getInstance("AES/GCM/NoPadding")
    c.init(Cipher.ENCRYPT_MODE, key(alias))
    val ct = c.doFinal(s.toByteArray(Charsets.UTF_8))
    return Base64.encodeToString(c.iv, Base64.NO_WRAP) + ":" + Base64.encodeToString(ct, Base64.NO_WRAP)
  }

  fun decrypt(s: String, alias: String = ALIAS): String {
    val (iv, ct) = s.split(':', limit = 2).let { Base64.decode(it[0], Base64.NO_WRAP) to Base64.decode(it[1], Base64.NO_WRAP) }
    val c = Cipher.getInstance("AES/GCM/NoPadding")
    c.init(Cipher.DECRYPT_MODE, key(alias), GCMParameterSpec(128, iv))
    return String(c.doFinal(ct), Charsets.UTF_8)
  }
}
