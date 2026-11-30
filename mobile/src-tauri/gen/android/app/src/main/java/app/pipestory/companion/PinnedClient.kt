package app.pipestory.companion

import org.json.JSONObject
import java.io.IOException
import java.net.ConnectException
import java.net.NoRouteToHostException
import java.net.SocketTimeoutException
import java.net.URL
import java.net.UnknownHostException
import java.security.MessageDigest
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLException
import javax.net.ssl.X509TrustManager

class SyncException(message: String, val code: Int = 0) : IOException(message)

/**
 * HTTPS to the paired PC only. The certificate is trusted if and only if its SHA-256
 * equals the pin from the QR code: no CA store, no hostname check (the PC has a
 * self-signed certificate on a LAN address).
 */
class PinnedClient(private val host: String, private val port: Int, private val pin: String) {
  private val trust = object : X509TrustManager {
    override fun checkClientTrusted(chain: Array<out X509Certificate>?, authType: String?) =
      throw CertificateException("no client certificates")

    override fun checkServerTrusted(chain: Array<out X509Certificate>?, authType: String?) {
      val leaf = chain?.firstOrNull() ?: throw CertificateException("no certificate")
      val fp = MessageDigest.getInstance("SHA-256").digest(leaf.encoded).joinToString("") { "%02X".format(it) }
      if (!MessageDigest.isEqual(fp.toByteArray(), pin.uppercase().toByteArray())) throw CertificateException("PIN_MISMATCH")
    }

    override fun getAcceptedIssuers(): Array<X509Certificate> = arrayOf()
  }

  private val ssl: SSLContext = SSLContext.getInstance("TLS").apply { init(null, arrayOf(trust), null) }

  fun call(method: String, path: String, token: String?, body: JSONObject? = null, timeoutMs: Int = 15000): JSONObject {
    val h = if (host.contains(':')) "[$host]" else host
    val conn = URL("https://$h:$port$path").openConnection() as HttpsURLConnection
    conn.sslSocketFactory = ssl.socketFactory
    conn.hostnameVerifier = javax.net.ssl.HostnameVerifier { _, _ -> true } // the pin is the trust
    conn.connectTimeout = 5000
    conn.readTimeout = timeoutMs
    conn.requestMethod = method
    conn.setRequestProperty("Accept", "application/json")
    token?.let { conn.setRequestProperty("Authorization", "Bearer $it") }
    try {
      if (body != null) {
        val bytes = body.toString().toByteArray(Charsets.UTF_8)
        conn.doOutput = true
        conn.setFixedLengthStreamingMode(bytes.size)
        conn.setRequestProperty("Content-Type", "application/json")
        conn.outputStream.use { it.write(bytes) }
      }
      val code = conn.responseCode
      val stream = if (code in 200..299) conn.inputStream else conn.errorStream
      val text = stream?.bufferedReader()?.use { it.readText() } ?: ""
      val json = try { JSONObject(text) } catch (e: Exception) { JSONObject() }
      if (code !in 200..299) throw SyncException(json.optString("error", I18n.msg("pc_answered", "code" to code)), code)
      return json
    } catch (e: SyncException) {
      throw e
    } catch (e: SSLException) {
      if (generateSequence(e as Throwable) { it.cause }.any { it.message?.contains("PIN_MISMATCH") == true })
        throw SyncException(I18n.msg("cert_changed"), 495)
      throw SyncException(I18n.msg("tls", "error" to e.message))
    } catch (e: ConnectException) {
      throw SyncException(I18n.msg("unreachable_refused", "address" to "$host:$port"))
    } catch (e: SocketTimeoutException) {
      throw SyncException(I18n.msg("unreachable_timeout", "address" to "$host:$port"))
    } catch (e: NoRouteToHostException) {
      throw SyncException(I18n.msg("unreachable_network", "address" to "$host:$port"))
    } catch (e: UnknownHostException) {
      throw SyncException(I18n.msg("no_host", "host" to host))
    } finally {
      conn.disconnect()
    }
  }
}
