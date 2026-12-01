package app.pipestory.companion

import org.json.JSONArray
import org.json.JSONObject

/** One paused stretch on the phone (UTC epoch ms; `until` = FOREVER while it runs until resumed). */
data class PauseWindow(val from: Long, val until: Long)

/**
 * 0.16 Pause for PC + phone, the phone's rules (pure Kotlin: unit-tested on the JVM).
 *
 * * The phone keeps its own paused windows. Usage is read later from Android, so every
 *   session and song is cut to the time outside them before it is queued or sent.
 * * The PC keeps the shared state (`GET /v1/pause`, app/src-tauri/src/sync/pause.rs). The
 *   phone takes the PC's phone side over when its `updated_ms` is newer than the last
 *   one it applied, so a pause or resume set on the PC reaches the phone on its next sync.
 * * A PC before 0.16 answers 404: the phone's own pause still works, the PC's is unknown.
 */
object PauseRules {
  const val FOREVER = Long.MAX_VALUE
  private const val KEEP_MS = 4L * 24 * 3600 * 1000 // usage is read at most 3 days back

  fun paused(untilMs: Long, now: Long) = untilMs > now

  /** `minutes` null or <= 0 = until resumed. */
  fun untilFor(minutes: Int?, now: Long): Long = if (minutes != null && minutes > 0) now + minutes * 60_000L else FOREVER

  /** A new pause from `from` (a running one ends there). Old windows are forgotten. */
  fun pause(wins: List<PauseWindow>, from: Long, until: Long, now: Long): List<PauseWindow> =
    (end(wins, from) + PauseWindow(from, until)).filter { it.until > now - KEEP_MS }

  /** Resume at `now`: what still runs ends now. */
  fun resume(wins: List<PauseWindow>, now: Long): List<PauseWindow> = end(wins, now).filter { it.until > now - KEEP_MS }

  private fun end(wins: List<PauseWindow>, at: Long) =
    wins.mapNotNull { w -> if (w.until > at) (if (w.from < at) w.copy(until = at) else null) else w }

  /** The parts of [start, end) outside every window. */
  fun clip(start: Long, end: Long, wins: List<PauseWindow>): List<Pair<Long, Long>> {
    val parts = mutableListOf<Pair<Long, Long>>()
    var cur = start
    for (w in wins.sortedBy { it.from }) {
      if (w.until <= cur) continue
      if (w.from >= end) break
      if (w.from > cur) parts.add(cur to w.from)
      cur = maxOf(cur, w.until)
      if (cur >= end) break
    }
    if (cur < end) parts.add(cur to end)
    return parts
  }

  fun overlaps(start: Long, end: Long, wins: List<PauseWindow>) = clip(start, end, wins) != listOf(start to end)

  fun toJson(wins: List<PauseWindow>): String =
    JSONArray().apply { wins.forEach { put(JSONObject().put("from", it.from).put("until", it.until)) } }.toString()

  fun fromJson(s: String?): List<PauseWindow> = try {
    val a = JSONArray(s ?: "[]")
    (0 until a.length()).map { a.getJSONObject(it).let { o -> PauseWindow(o.getLong("from"), o.getLong("until")) } }
  } catch (e: Exception) { emptyList() }

  /** One side of the PC's answer -> until (0 = recording, FOREVER, or an instant). */
  fun untilOf(side: JSONObject?): Long = when {
    side == null || !side.optBoolean("paused", false) -> 0L
    side.optBoolean("forever", false) || side.isNull("until_ms") -> FOREVER
    else -> side.optLong("until_ms", 0L)
  }

  /** What the phone does with the PC's phone side. */
  sealed class Adopt {
    object Keep : Adopt()
    data class Pause(val from: Long, val until: Long) : Adopt()
    object Resume : Adopt()
  }

  /** The PC changed the phone's pause after the last change the phone applied: take it over. */
  fun adopt(phone: JSONObject?, seenMs: Long, now: Long): Adopt {
    val updated = phone?.optLong("updated_ms", 0L) ?: 0L
    if (phone == null || updated <= seenMs) return Adopt.Keep
    val until = untilOf(phone)
    if (until == 0L) return Adopt.Resume
    val from = if (phone.isNull("from_ms")) now else minOf(phone.optLong("from_ms", now), now)
    return Adopt.Pause(from, until)
  }

  /** The body of `POST /v1/pause`. */
  fun command(scope: String, pause: Boolean, until: Long, at: Long): JSONObject {
    require(scope in listOf("both", "pc", "phone")) { "bad scope" }
    val c = JSONObject().put("scope", scope).put("action", if (pause) "pause" else "resume").put("at_ms", at)
    if (pause) c.put("until_ms", if (until == FOREVER) JSONObject.NULL else until)
    return c
  }
}
