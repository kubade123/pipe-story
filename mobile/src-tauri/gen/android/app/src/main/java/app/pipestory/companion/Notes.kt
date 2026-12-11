package app.pipestory.companion

import android.util.Base64
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

/**
 * 0.21.1 a day's notes on the phone (read-only). The PC serves the list with the scrubbed
 * text (`/v1/episodes/<date>/notes`), each voice note's timed words (`/note/<stem>/words`)
 * and its audio (`/note/<stem>/audio`); the phone keeps what it fetched under
 * `episodes/notes/<date>/` so it still reads offline.
 */
object Notes {
  private val DATE = Regex("^\\d{4}-\\d{2}-\\d{2}$")
  private val STEM = Regex("^note-\\d{8}T\\d{6}Z-[0-9a-f]{8,32}$")
  private val AUDIO = Regex("^(note-\\d{8}T\\d{6}Z-[0-9a-f]{8,32})\\.(webm|ogg|opus|m4a|wav)$")

  private fun dir(store: Store, date: String) = File(store.episodesDir, "notes/$date").apply { mkdirs() }

  private fun empty(date: String) = JSONObject().put("date", date).put("notes", JSONArray())

  /**
   * `{date}` -> `{date, notes: [...]}`: the stored list first (the screens never wait for the PC);
   * only with `refresh` (a sync) or when nothing is stored yet is the PC asked. A PC that cannot be
   * reached keeps what is stored.
   */
  fun list(store: Store, client: PinnedClient?, date: String, refresh: Boolean = false): JSONObject {
    require(DATE.matches(date)) { "bad date" }
    val f = File(dir(store, date), "notes.json")
    if (client != null && (refresh || !f.exists())) {
      try {
        writeAtomic(f, client.call("GET", "/v1/episodes/$date/notes", store.token).toString())
      } catch (e: Exception) {
        // a PC before 0.21.1 (404) or out of reach: the cached list, else none
        if (!f.exists()) return empty(date)
      }
    }
    return if (f.exists()) JSONObject(f.readText()) else empty(date)
  }

  /** `{date, stem}` -> `{note_id, words: [{w, start, end}], language}` (cached after the first fetch). */
  fun words(store: Store, client: PinnedClient?, date: String, stem: String): JSONObject {
    require(DATE.matches(date) && STEM.matches(stem)) { "bad note" }
    val f = File(dir(store, date), "$stem.words.json")
    if (!f.exists()) {
      requireNotNull(client) { I18n.msg("episode_missing") }
      writeAtomic(f, client.call("GET", "/v1/episodes/$date/note/$stem/words", store.token, timeoutMs = 30000).toString())
    }
    return JSONObject(f.readText())
  }

  /**
   * `{date, file}` -> `{mime, path}` a voice note's audio as a file on the phone (fetched once, then
   * kept; the app plays it through a file URL). `inline`: `{mime, data}` base64 instead, the fallback.
   */
  fun audio(store: Store, client: PinnedClient?, date: String, file: String, inline: Boolean = false): JSONObject {
    require(DATE.matches(date)) { "bad date" }
    val m = AUDIO.matchEntire(file) ?: throw IllegalArgumentException("bad note")
    val mime = when (m.groupValues[2]) {
      "webm" -> "audio/webm"
      "ogg", "opus" -> "audio/ogg"
      "m4a" -> "audio/mp4"
      else -> "audio/wav"
    }
    val f = File(dir(store, date), file)
    if (!f.exists()) {
      requireNotNull(client) { I18n.msg("episode_missing") }
      val a = client.call("GET", "/v1/episodes/$date/note/${m.groupValues[1]}/audio", store.token, timeoutMs = 60000)
      val bytes = Base64.decode(a.optString("data"), Base64.DEFAULT)
      require(bytes.isNotEmpty()) { "empty audio" }
      writeAtomic(f, bytes)
    }
    return if (inline) JSONObject().put("mime", mime).put("data", Base64.encodeToString(f.readBytes(), Base64.NO_WRAP))
    else JSONObject().put("mime", mime).put("path", f.absolutePath)
  }

  /** After a sync: the day's notes, and each voice note's words and audio, kept on the phone. Best effort per note. */
  fun prefetch(store: Store, client: PinnedClient, date: String, refresh: Boolean, after: () -> Unit = {}) {
    val notes = try { list(store, client, date, refresh).optJSONArray("notes") } catch (e: Exception) { null } ?: return
    for (i in 0 until notes.length()) {
      val n = notes.optJSONObject(i) ?: continue
      try {
        val stem = n.optString("stem")
        if (n.optBoolean("timed") && STEM.matches(stem) && !File(dir(store, date), "$stem.words.json").exists()) { words(store, client, date, stem); after() }
        val audio = n.optString("audio")
        if (audio.isNotEmpty() && !File(dir(store, date), audio).exists()) { audio(store, client, date, audio); after() }
      } catch (e: Exception) {
        if (e is SyncException && e.code <= 0) return // the PC went away: do not wait on every note
        // the app fetches it when the note is opened
      }
    }
  }

  /** Drop the audio of days older than `cutoff` (`yyyy-MM-dd`); the text and words are small and stay. */
  fun trimAudio(store: Store, cutoff: String) {
    File(store.episodesDir, "notes").listFiles()?.forEach { d ->
      if (DATE.matches(d.name) && d.name < cutoff) d.listFiles()?.filter { AUDIO.matches(it.name) }?.forEach { it.delete() }
    }
  }
}
