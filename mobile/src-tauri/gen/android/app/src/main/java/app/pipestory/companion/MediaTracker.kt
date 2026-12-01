package app.pipestory.companion

import org.json.JSONArray
import org.json.JSONObject
import java.security.MessageDigest

/** What one media session says right now (Android's MediaController). */
data class NowPlaying(val pkg: String, val title: String, val artist: String, val album: String, val playing: Boolean)

/** One closed play: the song, its app and when it played (UTC epoch ms). */
data class Play(val pkg: String, val title: String, val artist: String, val album: String, val start: Long, val end: Long, val reason: String) {
  fun id(deviceId: String): String =
    MessageDigest.getInstance("SHA-1").digest("$deviceId|$pkg|$start|$title".toByteArray()).joinToString("") { "%02x".format(it) }
}

/**
 * 0.15 music: snapshots of the media sessions in, closed plays out (the same rules as
 * the PC collector, collector/src/media.rs). Only time while a session is playing
 * counts; a pause, a new song, a closed session, Pause tracking or Music turned off
 * ends it. Pure Kotlin: unit-tested on the JVM.
 */
class MediaTracker {
  private val open = LinkedHashMap<String, Pair<NowPlaying, Long>>()

  val openCount: Int get() = open.size

  private fun same(a: NowPlaying, b: NowPlaying) = a.title == b.title && a.artist == b.artist && a.album == b.album

  /** `allowed` = Music on and not paused; skipped apps (PipeStory itself) are never recorded. */
  fun observe(now: Long, sessions: List<NowPlaying>, allowed: Boolean): List<Play> {
    val out = mutableListOf<Play>()
    val playing = if (!allowed) emptyMap() else sessions.filter { it.playing && it.title.isNotBlank() }.associateBy { it.pkg }
    for (pkg in open.keys.toList()) {
      val (np, start) = open[pkg]!!
      val cur = playing[pkg]
      if (cur != null && same(cur, np)) continue
      open.remove(pkg)
      val s = sessions.firstOrNull { it.pkg == pkg }
      val reason = when {
        !allowed -> "off"
        s == null -> "closed"
        !s.playing -> "paused"
        else -> "changed"
      }
      if (now > start) out.add(Play(np.pkg, np.title, np.artist, np.album, start, now, reason))
    }
    for ((pkg, np) in playing) if (pkg !in open) open[pkg] = np to now
    return out
  }

  fun finish(now: Long): List<Play> {
    val out = open.values.filter { now > it.second }.map { (np, s) -> Play(np.pkg, np.title, np.artist, np.album, s, now, "stop") }
    open.clear()
    return out
  }

  companion object {
    const val MIN_MS = 30_000L
    private const val MAX_TEXT = 200

    /** The upload body of `/v1/media`. Plays under 30 s are not sent (the PC drops them too). */
    fun batch(deviceId: String, batchId: String, plays: List<Play>, label: (String) -> String?): JSONObject {
      val tracks = JSONArray()
      plays.filter { it.end - it.start >= MIN_MS }.forEach {
        tracks.put(JSONObject().put("id", it.id(deviceId)).put("package", it.pkg).put("label", label(it.pkg) ?: JSONObject.NULL)
          .put("title", it.title.take(MAX_TEXT)).put("artist", it.artist.take(MAX_TEXT).ifBlank { null } ?: JSONObject.NULL)
          .put("album", it.album.take(MAX_TEXT).ifBlank { null } ?: JSONObject.NULL)
          .put("start_ms", it.start).put("end_ms", it.end))
      }
      return JSONObject().put("batch_id", batchId).put("tracks", tracks)
    }
  }
}

/** What to do with the queued songs after `POST /v1/media` (old PC / PC with phone music off). */
enum class MediaOutcome { SENT, PC_OFF, OLD_PC, RETRY }

object MediaSync {
  /** `code` = HTTP status (200 ok; 404 = a PC from before 0.15), `music` = the PC's `music` flag. */
  fun outcome(code: Int, music: Boolean?): MediaOutcome = when {
    code == 404 -> MediaOutcome.OLD_PC // the PC cannot take songs: drop them, sync the rest as before
    code in 200..299 && music == false -> MediaOutcome.PC_OFF
    code in 200..299 -> MediaOutcome.SENT
    else -> MediaOutcome.RETRY
  }
}
