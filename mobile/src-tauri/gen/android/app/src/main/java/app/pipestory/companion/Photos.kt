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
        f.writeText(client.call("GET", "/v1/episodes/$date/photos", store.token).toString())
      } catch (e: Exception) {
        // a PC before 0.16.1 (404) or out of reach: the cached list, else none
        if (!f.exists()) return JSONObject().put("date", date).put("max", MAX).put("photos", JSONArray())
      }
    }
    return if (f.exists()) JSONObject(f.readText()) else JSONObject().put("date", date).put("max", MAX).put("photos", JSONArray())
  }

  /** One picture as a data URL: the cached file, else fetched from the PC (errors reach the retry button). */
  fun read(store: Store, client: PinnedClient?, date: String, kind: String, file: String): String {
    require(DATE.matches(date)) { "bad date" }
    require((kind == "shot" && SHOT.matches(file)) || (kind == "mine" && MINE.matches(file))) { "bad picture" }
    val mime = when {
      file.endsWith(".png") -> "image/png"
      file.endsWith(".gif") -> "image/gif"
      else -> "image/jpeg"
    }
    val f = File(dir(store, date), file)
    if (!f.exists()) {
      requireNotNull(client) { I18n.msg("episode_missing") }
      val a = client.call("GET", "/v1/episodes/$date/photo/$kind/$file", store.token, timeoutMs = 30000)
      val bytes = Base64.decode(a.optString("data"), Base64.DEFAULT)
      require(bytes.isNotEmpty()) { "empty picture" }
      f.writeBytes(bytes)
    }
    return "data:$mime;base64," + Base64.encodeToString(f.readBytes(), Base64.NO_WRAP)
  }

  /** After a sync: the first 12 pictures of one episode, best effort (the app fetches the rest on demand). */
  fun prefetch(store: Store, client: PinnedClient, date: String, episode: JSONObject, refresh: Boolean = false) {
    try {
      var n = 0
      val shots = episode.optJSONArray("photos") ?: JSONArray()
      for (i in 0 until shots.length()) {
        val p = shots.getJSONObject(i)
        if (p.optString("kind") != "shot" || n >= MAX) continue
        n++
        read(store, client, date, "shot", p.optString("image").removePrefix("shots/"))
      }
      val mine = list(store, client, date, refresh).optJSONArray("photos") ?: JSONArray()
      for (i in 0 until mine.length()) {
        if (n >= MAX) break
        n++
        read(store, client, date, "mine", mine.getJSONObject(i).optString("file"))
      }
    } catch (e: Exception) {
      // best effort: opening the episode retries each picture
    }
  }

  /** Drop the pictures of days older than `cutoff` (`yyyy-MM-dd`); they are fetched again when opened. */
  fun trim(store: Store, cutoff: String) {
    File(store.episodesDir, "photos").listFiles()?.forEach { d ->
      if (DATE.matches(d.name) && d.name < cutoff) d.deleteRecursively()
    }
  }
}
