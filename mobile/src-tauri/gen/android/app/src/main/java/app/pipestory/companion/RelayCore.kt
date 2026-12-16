package app.pipestory.companion

import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.util.Base64

/**
 * Hybrid logical clock stamps for edit events (docs/RELAY.md §5):
 * `<wall ms, 15 digits>-<counter, 4 hex>-<device id>`, so plain string order is time order.
 */
object Hlc {
  fun format(wall: Long, counter: Int, device: String): String = "%015d-%04x-%s".format(wall, counter, device)

  /** The next stamp after `last` (null = none yet) for an edit made at `wallMs`. */
  fun next(last: String?, wallMs: Long, device: String): String {
    val parts = last?.split('-', limit = 3)
    val lw = parts?.getOrNull(0)?.toLongOrNull() ?: -1L
    val lc = parts?.getOrNull(1)?.toIntOrNull(16) ?: 0
    return if (wallMs > lw) format(wallMs, 0, device) else format(lw, lc + 1, device)
  }
}

/** What the phone keeps for the relay cycle; [RelaySync] backs it with [Store], tests with a temp folder. */
interface RelayHome {
  val deviceId: String
  val queueDir: File
  val failedDir: File
  val episodesDir: File
  val statsDir: File
  val todosDir: File
  /** "Music on your phone": queued songs go out only when on (as on LAN). */
  val music: Boolean
  /** Health Connect (sleep and steps): queued only while on; dropped when off or too old (as on LAN). */
  val health: Boolean get() = false
  fun loadState(): JSONObject
  fun saveState(s: JSONObject)
  /** The PC's pause answer (`GET /v1/pause`), applied as a LAN sync would. */
  fun adoptPause(answer: JSONObject)
  /** A newer episode was published (`ready`): the local notification. */
  fun episodeReady(ready: JSONObject)
}

/** One cycle's result for the Sync screen and the worker. */
data class RelayResult(val blobsSent: Int, val callsSent: Int, val editsSent: Int, val fetched: Int, val bad: Int, val published: Boolean,
                       val sessionsSent: Int = 0, val notesSent: Int = 0)

/**
 * The phone's side of the relay (docs/RELAY.md §4-§6), plain JVM code:
 *  1. the offline queue goes out as encrypted outbox blobs: the same calls the phone POSTs over LAN
 *     (same bodies, same batch/event/note ids, so a blob sent twice changes nothing) and the edits
 *     (to-do ticks, bet sides, ratings, pause) as §5 events;
 *  2. the PC's manifest is read when it changed, and only the entries whose sha256 changed are
 *     fetched and written where a LAN sync writes them, so every screen works unchanged;
 *  3. the small `ready` marker: a newer episode posts the local notification.
 */
class RelayCycle(private val backend: RelayBackend, private val key: RelayKey, private val home: RelayHome) {
  companion object {
    /** One blob stays well under 16 MiB (RELAY.md §4); a note alone can be 12 MB (NoteQueue.MAX_BODY). */
    const val BLOB_LIMIT = 14L * 1024 * 1024
    const val STATE_VERSION = 1
    private val EDIT_KINDS = listOf("pause", "todo", "fb")
    private val DATE = Regex("^\\d{4}-\\d{2}-\\d{2}$")
    private val EP_ID = Regex("^\\d{4}-\\d{2}-\\d{2}(-p[2-9])?$")
    private val STATS = Regex("^(day|week|month)\\.\\d{4}-\\d{2}-\\d{2}$")
    private val FILE = Regex("^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
    /** Apply order: the pieces first, the lists that point at them last (like a LAN sync). */
    private val ORDER = listOf("episode/", "modes/", "notes/", "photos/", "thumb/", "stats/", "stats", "todos", "feedback", "pause", "episodes")

    fun rank(label: String): Int = ORDER.indexOfFirst { if (it.endsWith("/")) label.startsWith(it) else label == it }.let { if (it < 0) ORDER.size else it }

    /** Labels to fetch (new or sha changed) and labels gone from the manifest. */
    fun diff(have: JSONObject, entries: JSONObject): Pair<List<String>, List<String>> {
      val fetch = entries.keys().asSequence().filter { it != "manifest" && it != "ready" }
        .filter { l -> entries.optJSONObject(l)?.optString("sha256", "")?.let { it.isNotEmpty() && it != have.optString(l, "") } == true }
        .sortedWith(compareBy({ rank(it) }, { it })).toList()
      val gone = have.keys().asSequence().filter { !entries.has(it) }.toList()
      return fetch to gone
    }

    /** A queued edit (`queue/<kind>-*.json`) as a §5 event without its stamp; null = malformed (dropped alone). */
    fun edit(kind: String, body: JSONObject): Pair<JSONObject, Long>? {
      val ev = JSONObject()
      val wall: Long
      when (kind) {
        "todo" -> {
          val id = body.optString("id"); val st = body.optString("status")
          if (!Todos.validId(id) || st !in setOf("open", "done")) return null
          ev.put("op", "todo.status").put("target", id).put("value", st); wall = body.optLong("updated_ms", 0L)
        }
        "fb" -> {
          val date = body.optString("date")
          if (!DATE.matches(date)) return null
          when (body.optString("kind")) {
            "side" -> {
              val side = body.optString("side")
              if (side !in setOf("agree", "disagree", "none")) return null
              ev.put("op", "bet.side").put("target", date).put("value", side)
            }
            "rating" -> {
              val r = body.optString("rating")
              if (r !in setOf("yes", "so", "no", "none")) return null
              ev.put("op", "rating.set").put("target", date).put("value", JSONObject().put("rating", r).put("reasons", body.optJSONArray("reasons") ?: JSONArray()))
            }
            else -> return null
          }
          wall = body.optLong("updated_ms", 0L)
        }
        "pause" -> {
          val scope = body.optString("scope"); val action = body.optString("action")
          if (scope !in setOf("phone", "pc", "both") || action !in setOf("pause", "resume")) return null
          val until: Any = if (body.isNull("until_ms") || !body.has("until_ms")) JSONObject.NULL else body.optLong("until_ms")
          ev.put("op", "pause.set").put("target", scope).put("value", JSONObject().put("action", action).put("until_ms", until))
          wall = body.optLong("at_ms", 0L)
        }
        else -> return null
      }
      return ev to wall
    }
  }

  private class Item(val files: List<File>, val call: JSONObject?, val edit: JSONObject?, val size: Long, val kind: String, val body: JSONObject) {
    /** An edit file is replaced by a newer tap on the same thing: only the version that was read is deleted. */
    val read: String? = if (edit != null) files.first().let { "${it.lastModified()}-${it.length()}" } else null
  }

  fun run(now: Long = System.currentTimeMillis()): RelayResult {
    val state = home.loadState().let { if (it.optInt("v") == STATE_VERSION) it else JSONObject().put("v", STATE_VERSION) }
    // an episode published before the relay was set up on this phone is no news
    if (!state.has("ready_at")) state.put("ready_at", now)
    val listed = backend.list().associateBy { it.path }
    // the PC's key first: a blob sealed with a key the PC no longer has would be dropped there as
    // "bad" and never retried, so nothing leaves the queue until the manifest proves the key
    val manifest = verifyKey(state, listed)
    val sent = if (manifest.first) sendOutbox(state, now) else IntArray(5)
    home.saveState(state)
    val (fetched, bad, published) = pull(state, listed, manifest.second)
    readReady(state, listed)
    home.saveState(state)
    return RelayResult(sent[0], sent[1], sent[2], fetched, bad, published, sent[3], sent[4])
  }

  // ------------------------------------------------------------------ outbox --

  private fun items(state: JSONObject, now: Long): List<Item> {
    val out = mutableListOf<Item>()
    fun queued(kind: String) = (home.queueDir.listFiles { f -> f.name.startsWith("$kind-") && f.name.endsWith(".json") } ?: emptyArray()).sortedBy { it.name }
    // edits: oldest first, so their stamps keep the order they were made in
    val edits = EDIT_KINDS.flatMap { k -> queued(k).map { k to it } }.mapNotNull { (k, f) ->
      val body = runCatching { JSONObject(f.readText()) }.getOrNull()
      val e = body?.let { edit(k, it) }
      if (e == null) { f.delete(); null } else Triple(k, f, e to body)
    }.sortedBy { it.third.first.second }
    var last = state.optString("hlc", "").ifEmpty { null }
    for ((k, f, pair) in edits) {
      val (ev, wall) = pair.first
      last = Hlc.next(last, wall, home.deviceId)
      ev.put("device", home.deviceId).put("hlc", last)
      out.add(Item(listOf(f), null, ev, ev.toString().length.toLong(), k, pair.second))
    }
    if (last != null) state.put("hlc", last)
    for (f in queued("usage")) {
      val body = readOrDrop(f) ?: continue
      out.add(Item(listOf(f), JSONObject().put("path", "/v1/usage").put("body", body), null, f.length(), "usage", body))
    }
    if (home.music) {
      for (f in queued("media")) {
        val body = readOrDrop(f) ?: continue
        out.add(Item(listOf(f), JSONObject().put("path", "/v1/media").put("body", body), null, f.length(), "media", body))
      }
    } else queued("media").forEach { it.delete() } // turned off: nothing collected earlier leaves the phone (as on LAN)
    for (f in queued("health")) {
      if (!home.health || HealthRules.expired(f.name, now)) { f.delete(); continue }
      val body = readOrDrop(f) ?: continue
      out.add(Item(listOf(f), JSONObject().put("path", "/v1/health").put("body", body), null, f.length(), "health", body))
    }
    for (f in queued("note")) {
      val p = NoteQueue.prepare(f, home.failedDir) ?: continue
      out.add(Item(listOf(f) + p.second, JSONObject().put("path", "/v1/notes").put("body", p.first), null, p.first.toString().length.toLong(), "note", p.first))
    }
    return out
  }

  private fun readOrDrop(f: File): JSONObject? =
    runCatching { JSONObject(f.readText()) }.getOrNull().also { if (it == null) f.delete() }

  /** Pack the queue into blobs, upload each, and only then drop what it carried. */
  /** [blobs, calls, edits, usage sessions, notes] */
  private fun sendOutbox(state: JSONObject, now: Long): IntArray {
    val all = items(state, now)
    if (all.isEmpty()) return IntArray(5)
    val groups = mutableListOf<MutableList<Item>>()
    var size = 0L
    for (it in all) {
      if (groups.isEmpty() || (size + it.size > BLOB_LIMIT && groups.last().isNotEmpty())) { groups.add(mutableListOf()); size = 0L }
      groups.last().add(it); size += it.size
    }
    val folder = key.deviceFolder(home.deviceId)
    var blobs = 0; var calls = 0; var edits = 0; var sessions = 0; var notes = 0
    for (g in groups) {
      val doc = JSONObject().put("v", 1).put("device_id", home.deviceId).put("created_ms", now)
        .put("calls", JSONArray(g.mapNotNull { it.call })).put("edits", JSONArray(g.mapNotNull { it.edit }))
      val path = "outbox/$folder/${RelayKey.rand32()}"
      backend.create(path, key.seal(path, doc.toString().toByteArray(Charsets.UTF_8)))
      blobs++
      // sent: the edits show on the phone at once (the PC's next publish confirms them)
      applyLocalEdits(g.filter { it.edit != null })
      for (it in g) {
        if (it.read == null) it.files.forEach { f -> f.delete() }
        else it.files.first().let { f -> if ("${f.lastModified()}-${f.length()}" == it.read) f.delete() }
        if (it.call != null) calls++ else edits++
        if (it.kind == "usage") sessions += it.body.optJSONArray("events")?.length() ?: 0
        if (it.kind == "note") notes++
      }
    }
    return intArrayOf(blobs, calls, edits, sessions, notes)
  }

  /** The stored to-do list and feedback answer take the edits that just went out (else the screen would flip back). */
  private fun applyLocalEdits(items: List<Item>) {
    val todos = items.filter { it.kind == "todo" }.map { it.body }
    if (todos.isNotEmpty()) {
      val f = File(home.todosDir, "todos.json")
      runCatching { JSONObject(f.readText()) }.getOrNull()?.let { s ->
        writeAtomic(f, s.put("todos", Todos.merge(s.optJSONArray("todos") ?: JSONArray(), todos)).toString())
      }
    }
    // only the newest answer per kind and day (a superseded one never lands over a newer one)
    val fb = items.filter { it.kind == "fb" }.map { it.body }
      .groupBy { it.optString("kind") + "|" + it.optString("date") }.values.map { g -> g.maxByOrNull { it.optLong("updated_ms") }!! }
    if (fb.isNotEmpty()) {
      val f = File(home.todosDir, "feedback.json")
      val s = runCatching { JSONObject(f.readText()) }.getOrNull() ?: return
      val sides = s.optJSONObject("sides") ?: JSONObject().also { s.put("sides", it) }
      val ratings = s.optJSONObject("ratings") ?: JSONObject().also { s.put("ratings", it) }
      for (e in fb) {
        val d = e.optString("date")
        when (e.optString("kind")) {
          "side" -> if (e.optString("side") == "none") sides.remove(d) else sides.put(d, e.optString("side"))
          "rating" -> if (e.optString("rating") == "none") ratings.remove(d)
            else ratings.put(d, JSONObject().put("rating", e.optString("rating")).put("reasons", e.optJSONArray("reasons") ?: JSONArray()))
        }
      }
      writeAtomic(f, s.toString())
    }
  }

  // --------------------------------------------------------------- published --

  private fun openJson(path: String): JSONObject? {
    val bytes = backend.get(path) ?: return null
    return JSONObject(String(key.open(path, bytes), Charsets.UTF_8))
  }

  /** Read the manifest when it changed and fetch what changed in it. (fetched, bad, published-at-all) */
  /**
   * (the PC uses this phone's key, the manifest if it has to be read now). No manifest yet: nothing is
   * sent (the PC has not run). Another key, or a manifest that does not open: [RelayException.Kind.KEY_CHANGED],
   * before anything is sent, so the queue waits for the next LAN sync to bring the new key.
   */
  private fun verifyKey(state: JSONObject, listed: Map<String, RelayEntry>): Pair<Boolean, JSONObject?> {
    val mPath = key.published("manifest")
    val m = listed[mPath] ?: return false to null
    val verified = m.version == state.optString("key_ok_version") && state.optString("key_ok_id") == key.keyIdHex
    if (verified && m.version == state.optString("manifest_version")) return true to null
    val manifest = try { openJson(mPath) ?: return false to null } catch (e: RelayBadBlob) {
      throw RelayException(RelayException.Kind.KEY_CHANGED, "manifest: ${e.message}")
    }
    if (manifest.optString("key_id") != key.keyIdHex) throw RelayException(RelayException.Kind.KEY_CHANGED)
    state.put("key_ok_version", m.version).put("key_ok_id", key.keyIdHex)
    return true to manifest
  }

  private fun pull(state: JSONObject, listed: Map<String, RelayEntry>, read: JSONObject?): Triple<Int, Int, Boolean> {
    val m = listed[key.published("manifest")] ?: return Triple(0, 0, false) // the PC has not published yet
    if (m.version == state.optString("manifest_version")) return Triple(0, 0, true)
    val manifest = read ?: return Triple(0, 0, true)
    val entries = manifest.optJSONObject("entries") ?: JSONObject()
    val have = state.optJSONObject("shas") ?: JSONObject().also { state.put("shas", it) }
    val (fetch, gone) = diff(have, entries)
    var fetched = 0; var bad = 0; var failed = false
    for (label in fetch) {
      // the list last, and only when every episode it names is here (else it would list a missing one)
      if (label == "episodes" && failed) continue
      val e = entries.getJSONObject(label)
      val path = e.optString("name").let { if (it.startsWith("published/")) it else "published/$it" }
      try {
        val doc = openJson(path) ?: continue // gone meanwhile: a newer manifest is on its way
        apply(label, doc)
        have.put(label, e.optString("sha256"))
        fetched++
      } catch (x: RelayBadBlob) {
        bad++; have.put(label, e.optString("sha256")) // remembered: never retried, never partly used
      } catch (x: RelayException) {
        throw x
      } catch (x: java.io.IOException) {
        throw x
      } catch (x: Exception) {
        failed = true // one malformed entry does not stop the rest; it is tried again next time
      }
    }
    gone.forEach { have.remove(it) } // the stored copies stay (old episodes keep working offline)
    if (!failed) state.put("manifest_version", m.version)
    state.put("pc_name", manifest.optString("pc_name", state.optString("pc_name")))
    state.put("bad", state.optInt("bad", 0) + bad)
    return Triple(fetched, bad, true)
  }

  /** Write one published entry where a LAN sync writes the same answer. */
  fun apply(label: String, doc: JSONObject) {
    val parts = label.split('/')
    fun need(ok: Boolean) = require(ok) { "bad label" }
    when (parts[0]) {
      "episodes" -> { need(parts.size == 1 && doc.has("episodes")); writeAtomic(File(home.episodesDir, "index.json"), JSONObject().put("episodes", doc.getJSONArray("episodes")).toString()) }
      "episode" -> { need(parts.size == 2 && EP_ID.matches(parts[1])); writeAtomic(File(home.episodesDir, "${parts[1]}.json"), doc.toString()) }
      "modes" -> { need(parts.size == 2 && DATE.matches(parts[1])); writeAtomic(File(home.episodesDir, "${parts[1]}.modes.json"), doc.toString()) }
      "notes" -> { need(parts.size == 2 && DATE.matches(parts[1])); writeAtomic(File(dir("notes", parts[1]), "notes.json"), doc.toString()) }
      "photos" -> { need(parts.size == 2 && DATE.matches(parts[1])); writeAtomic(File(dir("photos", parts[1]), "mine.json"), doc.toString()) }
      "thumb" -> {
        // thumb/<date>/<kind>/<file> (RELAY.md §6), the LAN call's {data: base64}
        need(parts.size == 4 && DATE.matches(parts[1]) && parts[2] in setOf("shot", "mine") && FILE.matches(parts[3]))
        val bytes = Base64.getMimeDecoder().decode(doc.optString("data"))
        need(bytes.isNotEmpty())
        writeAtomic(File(dir("photos", parts[1]), "thumb-${parts[3]}.jpg"), bytes)
      }
      "stats" -> if (parts.size == 1) {
        val f = File(home.statsDir, "index.json")
        val old = runCatching { JSONObject(f.readText()) }.getOrNull()
        val (_, drop) = StatsPlan.plan(old, doc)
        drop.filter { STATS.matches(it) }.forEach { File(home.statsDir, "$it.json").delete() }
        writeAtomic(f, JSONObject(doc.toString()).put("synced_ms", System.currentTimeMillis()).toString())
      } else {
        need(parts.size == 2 && STATS.matches(parts[1])); writeAtomic(File(home.statsDir, "${parts[1]}.json"), doc.toString())
      }
      "todos" -> { need(doc.has("todos")); writeAtomic(File(home.todosDir, "todos.json"), JSONObject().put("todos", doc.getJSONArray("todos")).put("synced_ms", System.currentTimeMillis()).toString()) }
      "feedback" -> { need(doc.has("days")); writeAtomic(File(home.todosDir, "feedback.json"), JSONObject(doc.toString()).put("synced_ms", System.currentTimeMillis()).toString()) }
      "pause" -> home.adoptPause(doc)
      else -> {} // a label from a newer PC: ignored
    }
  }

  private fun dir(kind: String, date: String) = File(home.episodesDir, "$kind/$date").apply { mkdirs() }

  /** The small `ready` marker: read only when its Drive version changed; a newer episode notifies once. */
  private fun readReady(state: JSONObject, listed: Map<String, RelayEntry>) {
    val path = key.published("ready")
    val r = listed[path] ?: return
    if (r.version == state.optString("ready_version")) return
    val doc = try { openJson(path) } catch (e: RelayBadBlob) { null }
    state.put("ready_version", r.version)
    doc ?: return
    val at = doc.optLong("at_ms", 0L)
    val seen = state.optLong("ready_at", 0L)
    state.put("ready_at", maxOf(at, seen))
    if (at > seen) home.episodeReady(doc)
  }
}

/** StatsSync's page plan without the network part (shared by LAN and relay). */
object StatsPlan {
  fun pages(index: JSONObject?): Map<String, String> {
    val out = linkedMapOf<String, String>()
    val p = index?.optJSONObject("pages") ?: return out
    for (kind in listOf("day", "week", "month")) {
      val m = p.optJSONObject(kind) ?: continue
      m.keys().forEach { from -> out["$kind.$from"] = m.optString(from) }
    }
    return out
  }

  /** (changed keys, dropped keys) */
  fun plan(local: JSONObject?, remote: JSONObject): Pair<List<String>, List<String>> {
    val old = pages(local); val now = pages(remote)
    return now.filter { (k, h) -> old[k] != h }.keys.toList() to old.keys.filter { it !in now }
  }
}
