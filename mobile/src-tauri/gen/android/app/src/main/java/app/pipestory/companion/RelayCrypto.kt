package app.pipestory.companion

import com.google.crypto.tink.subtle.Hkdf
import com.google.crypto.tink.subtle.XChaCha20Poly1305
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec

/** A relay blob that does not open: tampered, moved, or sealed with another key (docs/RELAY.md §2). */
class RelayBadBlob(message: String) : Exception(message)

/**
 * The relay's crypto (docs/RELAY.md §2), the same as the PC's `sync/relay/crypto.rs`: XChaCha20-Poly1305
 * and HKDF-SHA256 from Tink, HMAC-SHA256 from the JDK. Nothing home-made. Checked against the shared
 * vector `tests/vectors/relay.json` (RelayCryptoTest). Plain JVM code.
 *
 *     blob = "PSR1" | key_id (8) | nonce (24) | ciphertext + tag (16)
 *     aad  = "PSR1" | key_id | relay path (UTF-8)
 */
class RelayKey(key: ByteArray) {
  private val k = key.copyOf()
  init { require(k.size == 32) { "relay key must be 32 bytes" } }

  val keyId: ByteArray = hmac(k, "pipestory relay key id".toByteArray()).copyOf(8)
  val keyIdHex: String = hex(keyId)
  private val blobKey = Hkdf.computeHkdf("HMACSHA256", k, SALT, "blob".toByteArray(), 32)
  private val nameKey = Hkdf.computeHkdf("HMACSHA256", k, SALT, "name".toByteArray(), 32)

  /** `hex(HMAC-SHA256(name key, label))[..32]`: an opaque name; the label is never stored. */
  fun name(label: String): String = hex(hmac(nameKey, label.toByteArray(Charsets.UTF_8))).substring(0, 32)

  /** This device's outbox folder name: `name("device:" + id)[..16]`. */
  fun deviceFolder(deviceId: String): String = name("device:$deviceId").substring(0, 16)

  /** Where the PC publishes `label` (`manifest`, `ready`, ...). */
  fun published(label: String): String = "published/" + name("pub:$label")

  private fun head(): ByteArray = MAGIC + keyId

  private fun aad(path: String): ByteArray = head() + path.toByteArray(Charsets.UTF_8)

  /** Seal `plain` for the relay path `path` (a fresh random nonce). */
  fun seal(path: String, plain: ByteArray): ByteArray = head() + XChaCha20Poly1305(blobKey).encrypt(plain, aad(path))

  /** Open a blob read from `path`; any changed byte, another path or another key fails ([RelayBadBlob]). */
  fun open(path: String, blob: ByteArray): ByteArray {
    if (blob.size < 12 + 24 + 16) throw RelayBadBlob("short")
    if (!blob.copyOfRange(0, 4).contentEquals(MAGIC)) throw RelayBadBlob("magic")
    if (!blob.copyOfRange(4, 12).contentEquals(keyId)) throw RelayBadBlob("key")
    return try {
      XChaCha20Poly1305(blobKey).decrypt(blob.copyOfRange(12, blob.size), aad(path))
    } catch (e: java.security.GeneralSecurityException) {
      throw RelayBadBlob("tag")
    }
  }

  companion object {
    private val SALT = "pipestory-relay-v1".toByteArray()
    private val MAGIC = "PSR1".toByteArray()

    fun hmac(key: ByteArray, msg: ByteArray): ByteArray =
      Mac.getInstance("HmacSHA256").apply { init(SecretKeySpec(key, "HmacSHA256")) }.doFinal(msg)

    fun hex(b: ByteArray): String = b.joinToString("") { "%02x".format(it) }

    /** 16 random bytes, hex: the name of one outbox blob. */
    fun rand32(): String = hex(ByteArray(16).also { java.security.SecureRandom().nextBytes(it) })
  }
}
