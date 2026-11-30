package app.pipestory.companion

import java.net.InetSocketAddress
import java.net.Socket

/**
 * Which of the PC's addresses answers: a plain TCP connect to each (nothing is sent),
 * so a PC with several adapters (Wi-Fi, Ethernet, WSL, VPN) is found on the one that
 * shares the phone's network. Throws the "not reachable" error the screens explain.
 */
object Reach {
  private const val PROBE_MS = 2500

  fun pick(hosts: List<String>, port: Int): String {
    for (h in hosts) {
      try {
        Socket().use { it.connect(InetSocketAddress(h, port), PROBE_MS) }
        return h
      } catch (e: Exception) {
        // next address
      }
    }
    throw SyncException(
      "PC not reachable at ${hosts.joinToString(" / ") { "$it:$port" }} (timed out). " +
        "The phone's connection never reached PipeStory on the PC.", -1,
    )
  }
}
