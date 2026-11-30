package app.pipestory.companion

import android.net.Uri

/** `pipestory-pair:v1?h=192.168.1.20&p=47823&s=<secret>&f=<SHA-256 pin>&n=<PC name>&i=<pc id>` */
data class PairingCode(val host: String, val port: Int, val secret: String, val pin: String, val pcName: String, val pcId: String) {
  companion object {
    private val HEX64 = Regex("^[0-9A-Fa-f]{64}$")
    private val SECRET = Regex("^[0-9a-f]{16,64}$")

    fun parse(text: String): PairingCode {
      val t = text.trim()
      require(t.startsWith("pipestory-pair:v1?")) { "This is not a PipeStory pairing code." }
      val q = Uri.parse("http://x/?" + t.substringAfter("?"))
      val host = q.getQueryParameter("h")?.trim('[', ']').orEmpty()
      val port = q.getQueryParameter("p")?.toIntOrNull() ?: 0
      val secret = q.getQueryParameter("s").orEmpty()
      val pin = q.getQueryParameter("f").orEmpty()
      require(host.isNotEmpty() && port in 1..65535) { "The pairing code has no PC address." }
      require(SECRET.matches(secret)) { "The pairing code is incomplete." }
      require(HEX64.matches(pin)) { "The pairing code has no certificate fingerprint." }
      return PairingCode(host, port, secret, pin.uppercase(), q.getQueryParameter("n") ?: "PC", q.getQueryParameter("i") ?: "pc")
    }
  }
}
