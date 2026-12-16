package app.pipestory.companion

import com.google.crypto.tink.aead.internal.InsecureNonceXChaCha20Poly1305
import com.google.crypto.tink.subtle.Hkdf
import org.json.JSONObject
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.fail
import org.junit.Test
import java.io.File
import java.util.Base64

/**
 * docs/RELAY.md §2 on the phone against the vector the Rust side made (tests/vectors/relay.json,
 * tools/relay-vector: RustCrypto chacha20poly1305 + ring). The PC's crypto.rs checks the same file.
 */
class RelayCryptoTest {
  companion object {
    /** The shared vector, found from the module folder (Gradle) or the repo root. */
    fun vector(): JSONObject {
      var d: File? = File("").absoluteFile
      while (d != null) {
        val f = File(d, "tests/vectors/relay.json")
        if (f.exists()) return JSONObject(f.readText())
        d = d.parentFile
      }
      throw AssertionError("tests/vectors/relay.json not found")
    }

    fun hexBytes(s: String) = ByteArray(s.length / 2) { s.substring(it * 2, it * 2 + 2).toInt(16).toByte() }
  }

  private val v = vector()
  private val k = Base64.getDecoder().decode(v.getString("key_b64"))
  private val key = RelayKey(k)

  @Test fun keyIdAndSubkeys() {
    assertEquals(v.getString("key_id"), key.keyIdHex)
    assertEquals(v.getString("blob_key_hex"), RelayKey.hex(Hkdf.computeHkdf("HMACSHA256", k, "pipestory-relay-v1".toByteArray(), "blob".toByteArray(), 32)))
    assertEquals(v.getString("name_key_hex"), RelayKey.hex(Hkdf.computeHkdf("HMACSHA256", k, "pipestory-relay-v1".toByteArray(), "name".toByteArray(), 32)))
  }

  @Test fun names() {
    val names = v.getJSONArray("names")
    for (i in 0 until names.length()) {
      val n = names.getJSONObject(i)
      assertEquals(n.getString("label"), n.getString("name"), key.name(n.getString("label")))
    }
    assertEquals(v.getString("device_folder"), key.deviceFolder(v.getString("device_id")))
    assertEquals("published/" + key.name("pub:ready"), key.published("ready"))
  }

  @Test fun opensTheRustBlobs() {
    val blobs = v.getJSONArray("blobs")
    for (i in 0 until blobs.length()) {
      val b = blobs.getJSONObject(i)
      val bytes = Base64.getDecoder().decode(b.getString("blob_b64"))
      assertEquals(b.getString("plaintext"), String(key.open(b.getString("path"), bytes), Charsets.UTF_8))
    }
  }

  @Test fun sameBytesWithTheSameNonce() {
    // the phone's construction gives the Rust bytes exactly (Tink's fixed-nonce primitive, tests only)
    val blobKey = Hkdf.computeHkdf("HMACSHA256", k, "pipestory-relay-v1".toByteArray(), "blob".toByteArray(), 32)
    val blobs = v.getJSONArray("blobs")
    for (i in 0 until blobs.length()) {
      val b = blobs.getJSONObject(i)
      val head = "PSR1".toByteArray() + key.keyId
      val nonce = hexBytes(b.getString("nonce_hex"))
      val ct = InsecureNonceXChaCha20Poly1305(blobKey).encrypt(nonce, b.getString("plaintext").toByteArray(), head + b.getString("path").toByteArray())
      assertArrayEquals(Base64.getDecoder().decode(b.getString("blob_b64")), head + nonce + ct)
    }
  }

  @Test fun roundTripAndFreshNonce() {
    val path = "outbox/${key.deviceFolder("android-x")}/${RelayKey.rand32()}"
    val a = key.seal(path, "hello".toByteArray())
    val b = key.seal(path, "hello".toByteArray())
    assertNotEquals(RelayKey.hex(a), RelayKey.hex(b))
    assertEquals("hello", String(key.open(path, a)))
  }

  @Test fun tamperedMovedOrForeignBlobsDoNotOpen() {
    val b = v.getJSONArray("blobs").getJSONObject(0)
    val path = b.getString("path")
    val bytes = Base64.getDecoder().decode(b.getString("blob_b64"))
    for (i in listOf(0, 5, 20, bytes.size - 1)) {
      val t = bytes.copyOf().also { it[i] = (it[i].toInt() xor 1).toByte() }
      expectBad { key.open(path, t) }
    }
    expectBad { key.open("published/" + "0".repeat(32), bytes) } // copied to another place
    expectBad { RelayKey(ByteArray(32) { 9 }).open(path, bytes) } // another key
    expectBad { key.open(path, bytes.copyOf(30)) }
  }

  private fun expectBad(f: () -> Unit) {
    try { f(); fail("opened") } catch (e: RelayBadBlob) { }
  }

  @Test fun outboxNames() {
    val r = RelayKey.rand32()
    assert(Regex("^[0-9a-f]{32}$").matches(r))
    assertNotEquals(r, RelayKey.rand32())
    assert(Regex("^[0-9a-f]{16}$").matches(key.deviceFolder("android-0123456789abcdef")))
  }
}
