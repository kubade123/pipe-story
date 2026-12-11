package app.pipestory.companion

import android.util.Base64
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

/**
 * 0.16.1 episode photos on the phone. The PC serves the owner's picture list and each
 * picture (`/v1/episodes/<date>/photos`, `/photo/<shot|mine>/<file>`); the phone keeps
 * what it fetched under `episodes/photos/<date>/` so it still shows offline. At most
 * 12 per episode. Location data is already gone: the PC strips it when a picture is
 * added, and screenshots are re-encoded by the collector.
 */
object Photos {
  const val MAX = 12
  private val DATE = Regex("^\\d{4}-\\d{2}-\\d{2}$")
  private val SHOT = Regex("^shot-\\d{8}T\\d{6}Z-[0-9a-f]{8}\\.jpg$")
  private val MINE = Regex("^mine-[0-9a-f]{12}\\.(jpg|png|gif)$")

  private fun dir(store: Store, date: String) = File(store.episodesDir, "photos/$date").apply { mkdirs() }

  /** `{date}` -> `{max, photos: [...]}` the owner's pictures (cached; the PC when reachable). */
  fun list(store: Store, client: PinnedClient?, date: String, refresh: Boolean = false): JSONObject {
    require(DATE.matches(date)) { "bad date" }
    val f = File(dir(store, date), "mine.json")
    if (client != null && (refresh || !f.exists())) {
      try {
        writeAtomic(f, client.call("GET", "/v1/episodes/$date/photos", store.token).toString())
      } catch (e: Exception) {
        // a PC before 0.16.1 (404) or out of reach: the cached list, else none
        if (!f.exists()) return JSONObject().put("date", date).put("max", MAX).put("photos", JSONArray())
      }
    }
    return if (f.exists()) JSONObject(f.readText()) else JSONObject().put("date", date).put("max", MAX).put("photos", JSONArray())
  }

  private fun mimeOf(file: String) = when {
    file.endsWith(".png") -> "image/png"
    file.endsWith(".gif") -> "image/gif"
    else -> "image/jpeg"
  }

  private fun fetch(client: PinnedClient, store: Store, path: String): ByteArray {
    val a = client.call("GET", path, store.token, timeoutMs = 30000)
    val bytes = Base64.decode(a.optString("data"), Base64.DEFAULT)
    require(bytes.isNotEmpty()) { "empty picture" }
    return bytes
  }

  /**
   * One picture as a file on the phone (the app shows it through a file URL, no base64 through the
   * bridge). `thumb`: the small copy (about 480 px) the PC makes for lists and the reader; a PC
   * from before 0.20 has none (404) and the full picture is used. Fetched once, then kept.
   */
  fun file(store: Store, client: PinnedClient?, date: String, kind: String, file: String, thumb: Boolean = false): File {
    require(DATE.matches(date)) { "bad date" }
    require((kind == "shot" && SHOT.matches(file)) || (kind == "mine" && MINE.matches(file))) { "bad picture" }
    val full = File(dir(store, date), file)
    if (thumb) {
      val small = File(dir(store, date), "thumb-$file.jpg")
      if (small.exists()) return small
      if (client != null) {
        try {
          writeAtomic(small, fetch(client, store, "/v1/episodes/$date/thumb/$kind/$file"))
          return small
        } catch (e: SyncException) {
          if (e.code != 404 && e.code != 400) throw e // not a PC without thumbnails: the retry button
        }
      }
      if (full.exists()) return full
    }
    if (!full.exists()) {
      requireNotNull(client) { I18n.msg("episode_missing") }
      writeAtomic(full, fetch(client, store, "/v1/episodes/$date/photo/$kind/$file"))
    }
    return full
  }

  /** The same picture as a data URL (a fallback when the file URL is not available to the web view). */
  fun read(store: Store, client: PinnedClient?, date: String, kind: String, file: String, thumb: Boolean = false): String {
    val f = file(store, client, date, kind, file, thumb)
    val mime = if (f.name.startsWith("thumb-")) "image/jpeg" else mimeOf(f.name)
    return "data:$mime;base64," + Base64.encodeToString(f.readBytes(), Base64.NO_WRAP)
  }

  /**
   * In the background after a sync: the small copies of the first 12 pictures of one episode, best
   * effort (the app fetches the rest, and any full picture, when it is opened). `after` runs after
   * every picture fetched from the PC (the caller paces itself with it).
   */
  fun prefetch(store: Store, client: PinnedClient, date: String, episode: JSONObject, refresh: Boolean = false, after: () -> Unit = {}) {
    try {
      var n = 0
      val shots = episode.optJSONArray("photos") ?: JSONArray()
      for (i in 0 until shots.length()) {
        val p = shots.getJSONObject(i)
        if (p.optString("kind") != "shot" || n >= MAX) continue
        n++
        grab(store, client, date, "shot", p.optString("image").removePrefix("shots/"), after)
      }
      val mine = list(store, client, date, refresh).optJSONArray("photos") ?: JSONArray()
      for (i in 0 until mine.length()) {
        if (n >= MAX) break
        n++
        grab(store, client, date, "mine", mine.getJSONObject(i).optString("file"), after)
      }
    } catch (e: SyncException) {
      if (e.code <= 0) throw e // the PC went away: the caller stops
      // best effort: opening the episode retries each picture
    } catch (e: Exception) {
      // best effort: opening the episode retries each picture
    }
  }

  private fun grab(store: Store, client: PinnedClient, date: String, kind: String, file: String, after: () -> Unit) {
    val had = File(dir(store, date), "thumb-$file.jpg").exists() || File(dir(store, date), file).exists()
    try {
      file(store, client, date, kind, file, thumb = true)
    } catch (e: SyncException) {
      if (e.code <= 0) throw e
    } catch (e: Exception) {
      // one bad picture does not stop the others
    }
    if (!had) after()
  }

  /** Drop the pictures of days older than `cutoff` (`yyyy-MM-dd`); they are fetched again when opened. */
  fun trim(store: Store, cutoff: String) {
    File(store.episodesDir, "photos").listFiles()?.forEach { d ->
      if (DATE.matches(d.name) && d.name < cutoff) d.deleteRecursively()
    }
  }
}
