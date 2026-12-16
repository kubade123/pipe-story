package app.pipestory.companion

import java.security.MessageDigest

/** One sleep session (`count` null) or one clock hour of steps, ready to send. */
data class HealthItem(val type: String, val key: String, val start: Long, val end: Long, val count: Long?) {
  fun id(deviceId: String): String = MessageDigest.getInstance("SHA-1")
    .digest("$deviceId|$type|$key".toByteArray()).joinToString("") { "%02x".format(it) }
}

/** Sleep and steps: what is new and what a pause keeps back (pure Kotlin: unit-tested on the JVM). */
object HealthRules {
  private const val HOUR = 3_600_000L
  private const val WINDOW_MS = 72 * HOUR // re-read every time: watches write sleep late
  private const val QUEUE_MS = 14L * 24 * HOUR // an older PC never takes them: dropped after 14 days

  fun windowStart(now: Long): Long = (now - WINDOW_MS) / HOUR * HOUR

  /** Anything touching a pause stays on the phone, whole (a cut sleep would invent a bedtime). */
  fun outsidePause(items: List<HealthItem>, wins: List<PauseWindow>): List<HealthItem> =
    items.filter { !PauseRules.overlaps(it.start, it.end, wins) }

  /** -> (items not sent yet or changed since, id -> value of everything read now). */
  fun changed(items: List<HealthItem>, deviceId: String, sent: Map<String, String>): Pair<List<HealthItem>, Map<String, String>> {
    val now = items.associate { it.id(deviceId) to "${it.start}:${it.end}:${it.count ?: ""}" }
    return items.filter { sent[it.id(deviceId)] != now[it.id(deviceId)] } to now
  }

  /** A queue file `health-<ms>-<uuid>.json` older than 14 days. */
  fun expired(fileName: String, now: Long): Boolean =
    (fileName.split('-').getOrNull(1)?.toLongOrNull() ?: 0L) < now - QUEUE_MS
}
