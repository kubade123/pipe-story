package app.pipestory.companion

import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.fail
import org.junit.Test
import java.net.ServerSocket
import java.util.Collections

/**
 * DriveBackend against a tiny local HTTP server: a 401 (an access token that expired early) is
 * retried once with a fresh token and does not end the sign-in; a token refused twice is SIGN_IN
 * without `consent` (the phone stays connected).
 */
class RelayDriveTest {
  private val server = ServerSocket(0)
  private val seen: MutableList<String> = Collections.synchronizedList(mutableListOf())
  @Volatile private var good = "fresh"

  init {
    Thread {
      while (!server.isClosed) {
        val s = try { server.accept() } catch (e: Exception) { break }
        s.use { sock ->
          val r = sock.getInputStream().bufferedReader(Charsets.ISO_8859_1)
          val line = r.readLine() ?: return@use
          var auth = ""; var len = 0
          while (true) {
            val h = r.readLine() ?: break
            if (h.isEmpty()) break
            if (h.startsWith("Authorization:", true)) auth = h.substringAfter(":").trim()
            if (h.startsWith("Content-Length:", true)) len = h.substringAfter(":").trim().toInt()
          }
          repeat(len) { r.read() }
          seen.add("$line $auth")
          val ok = auth == "Bearer $good"
          val body = if (ok) """{"files":[{"id":"1","name":"published/x","size":"3","modifiedTime":"t","md5Checksum":"m"}]}""" else """{"error":{"code":401}}"""
          val out = "HTTP/1.1 ${if (ok) "200 OK" else "401 Unauthorized"}\r\nContent-Type: application/json\r\nContent-Length: ${body.toByteArray().size}\r\nConnection: close\r\n\r\n$body"
          sock.getOutputStream().apply { write(out.toByteArray()); flush() }
        }
      }
    }.apply { isDaemon = true }.start()
  }

  @After fun stop() = server.close()

  private val base = "http://127.0.0.1:${server.localPort}"

  private inner class Tokens(var current: String) : DriveTokens {
    val renewed = mutableListOf<String>()
    override fun get() = current
    override fun renew(stale: String): String { renewed.add(stale); current = good; return current }
  }

  @Test fun aStaleTokenIsRenewedOnceAndTheCallGoesThrough() {
    val t = Tokens("stale")
    val list = DriveBackend(t, api = base, upload = base).list()
    assertEquals(listOf("published/x"), list.map { it.path })
    assertEquals(listOf("stale"), t.renewed)
    assertEquals(2, seen.size)
  }

  @Test fun aTokenRefusedTwiceIsSignInWithoutConsent() {
    good = "never"
    val t = object : DriveTokens {
      override fun get() = "a"
      override fun renew(stale: String) = "b"
    }
    try {
      DriveBackend(t, api = base, upload = base).list(); fail("no error")
    } catch (e: RelayException) {
      assertEquals(RelayException.Kind.SIGN_IN, e.kind)
      assertEquals(false, e.consent)
    }
    assertEquals(2, seen.size) // once, then once more: never a loop
  }
}
