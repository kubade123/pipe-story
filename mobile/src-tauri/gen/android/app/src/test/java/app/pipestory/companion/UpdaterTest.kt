package app.pipestory.companion

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

/** Feed parsing, version compare and the checks an update APK must pass (Updater.kt). */
class UpdaterTest {
  private val sha = "a".repeat(64)
  private val cert = "0f".repeat(32)
  private val feedJson = """{"version":"0.9.0","versionCode":900,"url":"https://github.com/kubade123/pipe-story/releases/download/v0.9.0-android-preview/PipeStory.apk",
    "sha256":"${sha.uppercase()}","signer_sha256":"${cert.chunked(2).joinToString(":").uppercase()}","package":"app.pipestory.companion",
    "min_sdk":26,"notes":"Updates in the app","notes_id":"Pembaruan di aplikasi","pub_date":"2026-12-01T12:00:00Z"}"""

  @Test fun parsesTheFeed() {
    val f = Updater.parseFeed(feedJson)
    assertEquals(900L, f.versionCode)
    assertEquals("0.9.0", f.versionName)
    assertEquals(sha, f.sha256)
    assertEquals(cert, f.signer)
    assertEquals("Updates in the app", f.notes["en"])
    assertEquals("Pembaruan di aplikasi", f.notes["id"])
    assertEquals(26, f.minSdk)
  }

  @Test fun refusesBrokenFeeds() {
    for (bad in listOf("not json", "{}", feedJson.replace("\"versionCode\":900", "\"versionCode\":0"),
      feedJson.replace(sha.uppercase(), "abc"), feedJson.replace("https://github.com", "http://github.com"),
      feedJson.replace("\"signer_sha256\"", "\"signer\""))) {
      try {
        Updater.parseFeed(bad)
        fail("accepted $bad")
      } catch (e: UpdateException) {
        assertEquals("feed", e.key)
      }
    }
  }

  @Test fun onlyNewerVersions() {
    assertTrue(Updater.isNewer(900, 800))
    assertFalse(Updater.isNewer(800, 800))
    assertFalse(Updater.isNewer(700, 800))
  }

  @Test fun hexIsNormalized() {
    assertEquals(cert, Updater.normHex(cert.chunked(2).joinToString(":").uppercase()))
    assertNull(Updater.normHex("12:34"))
    assertNull(Updater.normHex(null))
  }

  @Test fun verdictChecksHashPackageVersionAndSigner() {
    val f = Updater.parseFeed(feedJson)
    val own = "app.pipestory.companion"
    val ok = { s: String, p: String?, c: Long, signers: Set<String>, installed: Set<String> -> Updater.verdict(f, s, p, c, signers, own, 800, installed) }
    assertNull(ok(sha, own, 900, setOf(cert), setOf(cert)))
    assertEquals("hash", ok("b".repeat(64), own, 900, setOf(cert), setOf(cert)))
    assertEquals("package", ok(sha, "com.evil", 900, setOf(cert), setOf(cert)))
    assertEquals("older", ok(sha, own, 800, setOf(cert), setOf(cert)))
    assertEquals("older", ok(sha, own, 901, setOf(cert), setOf(cert)))
    // signed by someone else (feed and file agree, but not the installed app's key)
    val other = "1e".repeat(32)
    assertEquals("signer", ok(sha, own, 900, setOf(other), setOf(cert)))
    assertEquals("signer", ok(sha, own, 900, emptySet(), setOf(cert)))
  }

  @Test fun errorsCarryAMessageKey() {
    assertEquals("i18n:phone.updates.err.signer", UpdateException("signer").message)
    assertTrue(UpdateException("install", "INSTALL_FAILED").message!!.startsWith("i18n:phone.updates.err.install|"))
  }
}
