package app.pipestory.companion

import android.accounts.Account
import android.content.Context
import com.google.android.gms.auth.api.identity.AuthorizationRequest
import com.google.android.gms.auth.api.identity.AuthorizationResult
import com.google.android.gms.auth.api.identity.ClearTokenRequest
import com.google.android.gms.auth.api.identity.Identity
import com.google.android.gms.common.api.ApiException
import com.google.android.gms.common.api.Scope
import com.google.android.gms.tasks.Tasks
import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.util.concurrent.ExecutionException
import java.util.concurrent.TimeUnit

/**
 * Google sign-in for the relay (docs/RELAY.md §8), with Google Play services' AuthorizationClient: the
 * scope `drive.appdata` only. The app holds no client id: Google matches the Android OAuth client of the
 * owner's Cloud project by package name + signing certificate SHA-1 (docs/GOOGLE_SETUP.md). Access tokens
 * are short-lived and kept by Play services, never by the app. Call from a background thread.
 */
object GoogleAuth {
  const val SCOPE = "https://www.googleapis.com/auth/drive.appdata"

  private fun request(email: String?): AuthorizationRequest =
    AuthorizationRequest.Builder().setRequestedScopes(listOf(Scope(SCOPE)))
      .apply { if (!email.isNullOrBlank()) setAccount(Account(email, "com.google")) }.build()

  /** The answer as is: `hasResolution()` = the owner must agree once (the UI shows Google's screen). */
  fun authorize(ctx: Context, email: String?): AuthorizationResult = try {
    Tasks.await(Identity.getAuthorizationClient(ctx.applicationContext).authorize(request(email)), 30, TimeUnit.SECONDS)
  } catch (e: ExecutionException) {
    val api = e.cause as? ApiException
    // 7 = NETWORK_ERROR; anything else (no Play services, the Cloud project not set up): a plain failure
    if (api?.statusCode == 7) throw RelayException(RelayException.Kind.OFFLINE)
    throw RelayException(RelayException.Kind.FAILED, "Google sign-in: ${api?.statusCode ?: e.cause?.javaClass?.simpleName}")
  } catch (e: java.util.concurrent.TimeoutException) {
    throw RelayException(RelayException.Kind.OFFLINE)
  }

  /** A token for this cycle, without any screen: sign-in needed again = [RelayException.Kind.SIGN_IN]. */
  fun token(ctx: Context, email: String?): String {
    val r = authorize(ctx, email)
    if (r.hasResolution() || r.accessToken.isNullOrEmpty() || SCOPE !in r.grantedScopes) throw RelayException(RelayException.Kind.SIGN_IN)
    return r.accessToken!!
  }

  /** Drive said 401: Play services drops the cached token, the next cycle gets a fresh one. */
  fun clear(ctx: Context, token: String) {
    try { Tasks.await(Identity.getAuthorizationClient(ctx.applicationContext).clearToken(ClearTokenRequest.builder().setToken(token).build()), 10, TimeUnit.SECONDS) } catch (e: Exception) { }
  }
}

/**
 * The `gdrive` backend (docs/RELAY.md §3/§8): Drive v3 REST in `appDataFolder`, one file per blob whose
 * name is the whole relay path. One `files.list` per cycle; a blob's version is its md5 (else modifiedTime),
 * so an unchanged manifest or `ready` marker is never downloaded again. The phone only creates outbox
 * blobs (multipart up to 5 MiB, resumable above) and reads published ones.
 */
class DriveBackend(private val token: String, private val onUnauthorized: () -> Unit = {}) : RelayBackend {
  private val ids = HashMap<String, String>()

  override fun list(): List<RelayEntry> {
    val out = LinkedHashMap<String, Pair<RelayEntry, String>>()
    var page: String? = null
    do {
      val q = "spaces=appDataFolder&pageSize=1000&fields=" + enc("nextPageToken,files(id,name,size,modifiedTime,md5Checksum)") +
        (page?.let { "&pageToken=" + enc(it) } ?: "")
      val r = JSONObject(String(http("GET", "$API/files?$q"), Charsets.UTF_8))
      val files = r.optJSONArray("files")
      for (i in 0 until (files?.length() ?: 0)) {
        val f = files!!.getJSONObject(i)
        val name = f.optString("name")
        val mod = f.optString("modifiedTime")
        // the same name twice should not happen; the newest wins
        if (out[name]?.second?.let { it >= mod } == true) continue
        out[name] = RelayEntry(name, f.optString("md5Checksum", "").ifEmpty { mod } + "|" + mod, f.optString("size", "0").toLongOrNull() ?: 0L) to f.optString("id")
      }
      page = r.optString("nextPageToken", "").ifEmpty { null }
    } while (page != null)
    ids.clear()
    out.forEach { (name, v) -> ids[name] = v.second }
    return out.values.map { it.first }
  }

  override fun get(path: String): ByteArray? {
    val id = ids[path] ?: return null
    return try { http("GET", "$API/files/${enc(id)}?alt=media") } catch (e: DriveHttp) { if (e.code == 404) null else throw e.relay() }
  }

  override fun create(path: String, bytes: ByteArray) {
    val meta = JSONObject().put("name", path).put("parents", org.json.JSONArray().put("appDataFolder")).toString()
    try {
      if (bytes.size <= 5 * 1024 * 1024) {
        val b = "pipestory" + RelayKey.rand32()
        val body = ("--$b\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n$meta\r\n--$b\r\nContent-Type: application/octet-stream\r\n\r\n").toByteArray() +
          bytes + "\r\n--$b--\r\n".toByteArray()
        http("POST", "$UPLOAD/files?uploadType=multipart&fields=id", body, "multipart/related; boundary=$b")
      } else {
        val loc = http("POST", "$UPLOAD/files?uploadType=resumable", meta.toByteArray(), "application/json; charset=UTF-8", wantLocation = true)
        http("PUT", String(loc), bytes, "application/octet-stream")
      }
    } catch (e: DriveHttp) {
      throw e.relay()
    }
  }

  private class DriveHttp(val code: Int, val body: String) : Exception("Drive $code") {
    fun relay(): RelayException = when {
      code == 401 -> RelayException(RelayException.Kind.SIGN_IN)
      code == 403 && body.contains("storageQuotaExceeded") -> RelayException(RelayException.Kind.DRIVE_FULL)
      code == 403 && (body.contains("insufficient", ignoreCase = true) || body.contains("PERMISSION_DENIED")) -> RelayException(RelayException.Kind.SIGN_IN)
      else -> RelayException(RelayException.Kind.FAILED, "Google Drive $code")
    }
  }

  private fun http(method: String, url: String, body: ByteArray? = null, type: String? = null, wantLocation: Boolean = false): ByteArray {
    val c = try { URL(url).openConnection() as HttpURLConnection } catch (e: IOException) { throw RelayException(RelayException.Kind.OFFLINE) }
    try {
      c.connectTimeout = 15_000
      c.readTimeout = 60_000
      c.requestMethod = method
      c.setRequestProperty("Authorization", "Bearer $token")
      if (body != null) {
        c.doOutput = true
        c.setFixedLengthStreamingMode(body.size)
        type?.let { c.setRequestProperty("Content-Type", it) }
        c.outputStream.use { it.write(body) }
      }
      val code = c.responseCode
      if (code !in 200..299) {
        val err = c.errorStream?.use { String(it.readBytes(), Charsets.UTF_8) } ?: ""
        if (code == 401) onUnauthorized()
        throw DriveHttp(code, err.take(2000)).let { if (method == "GET" && code != 404) it.relay() else it }
      }
      if (wantLocation) return (c.getHeaderField("Location") ?: throw RelayException(RelayException.Kind.FAILED, "Drive: no upload address")).toByteArray()
      return c.inputStream.use { it.readBytes() }
    } catch (e: IOException) {
      throw RelayException(RelayException.Kind.OFFLINE, e.javaClass.simpleName)
    } finally {
      c.disconnect()
    }
  }

  companion object {
    private const val API = "https://www.googleapis.com/drive/v3"
    private const val UPLOAD = "https://www.googleapis.com/upload/drive/v3"
    private fun enc(s: String) = URLEncoder.encode(s, "UTF-8")
  }
}
