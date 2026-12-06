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
    throw SyncException(I18n.msg("unreachable_timeout", "address" to hosts.joinToString(" / ") { "$it:$port" }), -1)
  }
}

/** Wait before the next probe of a PC that did not answer: 5 s, 10 s, 20 s ... at most 5 minutes. */
object Backoff {
  fun delayMs(failures: Int): Long = if (failures <= 0) 0L else minOf(300_000L, 5_000L shl minOf(failures - 1, 6))
}

/**
 * One cached answer to "is the PC there?", shared by every screen and every sync, so nothing
 * probes per request. A quick probe (all addresses at once, 1.5 s); a PC that does not answer is
 * not probed again until the backoff is over. [reset] (app resume, network change, pull to refresh)
 * forgets the backoff so the next call probes at once.
 */
object PcState {
  private const val PROBE_MS = 1500
  private const val UP_TTL_MS = 60_000L
  private val lock = Any()
  private var host: String? = null
  private var upAtMs = 0L
  private var failures = 0
  private var retryAtMs = 0L

  fun reset() = synchronized(lock) { failures = 0; retryAtMs = 0L; upAtMs = 0L }

  fun markUp(h: String) = synchronized(lock) { host = h; upAtMs = System.currentTimeMillis(); failures = 0; retryAtMs = 0L }

  fun markDown() = synchronized(lock) {
    failures++
    retryAtMs = System.currentTimeMillis() + Backoff.delayMs(failures)
    upAtMs = 0L
  }

  /** For screens: the address last found answering, else null. Never probes, never waits. */
  fun peek(store: Store): String? = synchronized(lock) { host?.takeIf { upAtMs > 0 && it in store.hosts } }

  /** The address to use. Without [force] a PC known to be down fails at once (no waiting); an unknown one is probed. */
  fun pick(store: Store, force: Boolean = false): String {
    val now = System.currentTimeMillis()
    val hosts = store.hosts
    synchronized(lock) {
      if (!force && retryAtMs > now) throw unreachable(hosts, store.port)
      val h = host
      if (h != null && h in hosts && now - upAtMs < UP_TTL_MS) return h
    }
    val found = probe(hosts, store.port)
    if (found == null) { markDown(); throw unreachable(hosts, store.port) }
    markUp(found)
    return found
  }

  private fun unreachable(hosts: List<String>, port: Int) =
    SyncException(I18n.msg("unreachable_timeout", "address" to hosts.joinToString(" / ") { "$it:$port" }), -1)

  /** A plain TCP connect to every address at the same time; the first that answers wins. */
  private fun probe(hosts: List<String>, port: Int): String? {
    val winner = java.util.concurrent.atomic.AtomicReference<String?>(null)
    val threads = hosts.map { h ->
      Thread {
        try {
          Socket().use { it.connect(InetSocketAddress(h, port), PROBE_MS) }
          winner.compareAndSet(null, h)
        } catch (e: Exception) { }
      }.apply { isDaemon = true; start() }
    }
    val end = System.currentTimeMillis() + PROBE_MS + 200
    while (winner.get() == null && threads.any { it.isAlive } && System.currentTimeMillis() < end) Thread.sleep(10)
    return winner.get()
  }
}
