package app.pipestory.companion

import org.json.JSONArray
import org.json.JSONObject
import java.io.File

/**
 * 0.13 Stats on the phone: the PC writes the answers of its Stats page for the recent days,
 * weeks and months (`pipestory stats export`) and serves them over the paired connection
 * (`GET /v1/stats`, `GET /v1/stats/<period>.<from>`). The phone keeps them in `stats/` and
 * shows the last ones it got ("as of ..." when the PC cannot be reached). Icons come the same
 * way (`POST /v1/icons/find`) and are kept in `stats/icons.json`.
 *
 *     stats/index.json            the PC's index plus `synced_ms`
 *     stats/<period>.<from>.json  one page
 */
object StatsSync {
  private val KEY = Regex("^(day|week|month)\\.\\d{4}-\\d{2}-\\d{2}$")
  private const val ICON_RETRY_MS = 24L * 3600 * 1000
  private val KINDS = listOf("apps", "names", "sites")

  fun validKey(k: String) = KEY.matches(k)

  /** Page keys (`day.2026-11-29`) of an index: `pages: {period: {from: hash}}` -> key to hash. */
  fun pages(index: JSONObject?): Map<String, String> {
    val out = linkedMapOf<String, String>()
    val p = index?.optJSONObject("pages") ?: return out
    for (kind in listOf("day", "week", "month")) {
      val m = p.optJSONObject(kind) ?: continue
      m.keys().forEach { from -> out["$kind.$from"] = m.optString(from) }
    }
    return out
  }

  /** What to fetch (new or changed on the PC, or missing here) and what to drop (no longer on the PC). */
  data class Plan(val fetch: List<String>, val drop: List<String>)

  fun plan(local: JSONObject?, remote: JSONObject, have: (String) -> Boolean): Plan {
    val old = pages(local)
    val now = pages(remote)
    val fetch = now.filter { (k, h) -> validKey(k) && (old[k] != h || !have(k)) }.keys.toList()
    return Plan(fetch, old.keys.filter { it !in now })
  }

  fun readIndex(store: Store): JSONObject? {
    val f = File(store.statsDir, "index.json")
    return if (f.exists()) runCatching { JSONObject(f.readText()) }.getOrNull() else null
  }

  /**
   * Fetch what changed. A PC older than desktop 0.17 answers 404: nothing is kept and the phone
   * shows no Stats. Returns the number of pages fetched.
   */
  fun refresh(store: Store, client: PinnedClient): Int {
    val local = readIndex(store)
    // the first time the PC may need a moment to compute the pages
    val remote = try {
      client.call("GET", "/v1/stats", store.token, timeoutMs = if (local == null) 60_000 else 15_000)
    } catch (e: SyncException) {
      if (e.code == 404) return 0
      throw e
    }
    val plan = plan(local, remote) { File(store.statsDir, "$it.json").exists() }
    for (k in plan.fetch) {
      File(store.statsDir, "$k.json").writeText(client.call("GET", "/v1/stats/$k", store.token, timeoutMs = 30_000).toString())
    }
    val apps = linkedSetOf<String>()
    val sites = linkedSetOf<String>()
    // icons: the pages just fetched, or every stored page the first time (an update from before 0.21.2)
    val scan = if (iconFile(store).exists()) plan.fetch else pages(remote).keys.filter { validKey(it) }
    for (k in scan) collectIconNames(runCatching { JSONObject(File(store.statsDir, "$k.json").readText()) }.getOrNull(), apps, sites)
    plan.drop.filter { validKey(it) }.forEach { File(store.statsDir, "$it.json").delete() }
    File(store.statsDir, "index.json").writeText(JSONObject(remote.toString()).put("synced_ms", System.currentTimeMillis()).toString())
    warmIcons(store, client, apps, emptySet(), sites)
    return plan.fetch.size
  }

  /** The apps (`keys`) and sites (`domain`) a Stats page lists: their icons are kept for offline. */
  fun collectIconNames(node: Any?, apps: MutableSet<String>, sites: MutableSet<String>) {
    when (node) {
      is JSONObject -> {
        node.optJSONArray("keys")?.let { a -> for (i in 0 until a.length()) a.optString(i).takeIf { it.isNotEmpty() && it.length <= 200 }?.let { apps.add(it) } }
        node.optString("domain", "").takeIf { it.isNotEmpty() && it.length <= 200 }?.let { sites.add(it) }
        node.keys().forEach { collectIconNames(node.opt(it), apps, sites) }
      }
      is JSONArray -> for (i in 0 until node.length()) collectIconNames(node.opt(i), apps, sites)
    }
  }

  /** The names an episode's photos show (`app`), for the same purpose. */
  fun photoNames(episode: JSONObject, names: MutableSet<String>) {
    val ph = episode.optJSONArray("photos") ?: return
    for (i in 0 until ph.length()) ph.optJSONObject(i)?.optString("app", "")?.takeIf { it.isNotEmpty() && it.length <= 200 }?.let { names.add(it) }
  }

  /** Ask the PC for the icons not stored yet (30 at a time); the answers are kept in `icons.json`. Best effort. */
  fun warmIcons(store: Store, client: PinnedClient?, apps: Set<String>, names: Set<String>, sites: Set<String>) {
    if (apps.isEmpty() && names.isEmpty() && sites.isEmpty()) return
    try {
      val chunk = 30
      val a = apps.toList().chunked(chunk); val n = names.toList().chunked(chunk); val s = sites.toList().chunked(chunk)
      for (i in 0 until maxOf(a.size, n.size, s.size)) {
        icons(store, JSONObject().put("apps", JSONArray(a.getOrElse(i) { emptyList() })).put("names", JSONArray(n.getOrElse(i) { emptyList() })).put("sites", JSONArray(s.getOrElse(i) { emptyList() })), client = client)
      }
    } catch (e: Exception) {
      // icons are never needed to sync: the tiles stay
    }
  }

  fun page(store: Store, key: String): JSONObject {
    require(validKey(key)) { "bad page" }
    val f = File(store.statsDir, "$key.json")
    require(f.exists()) { I18n.msg("stats_missing") }
    return JSONObject(f.readText())
  }

  // ------------------------------------------------------------------ icons --

  private fun iconFile(store: Store) = File(store.statsDir, "icons.json")

  private fun readIcons(store: Store): JSONObject =
    iconFile(store).takeIf { it.exists() }?.let { runCatching { JSONObject(it.readText()) }.getOrNull() } ?: JSONObject()

  /**
   * `{apps, names, sites}` -> the data: URIs known for them. What is not known (or was not
   * found a day ago) is asked from the PC once; a PC that cannot be reached leaves the tiles.
   */
  fun icons(store: Store, ask: JSONObject, now: Long = System.currentTimeMillis(), client: PinnedClient? = null): JSONObject {
    val cache = readIcons(store)
    val out = JSONObject()
    val todo = JSONObject()
    for (kind in KINDS) {
      val k = cache.optJSONObject(kind) ?: JSONObject().also { cache.put(kind, it) }
      val want = ask.optJSONArray(kind) ?: JSONArray()
      val found = JSONObject()
      val miss = JSONArray()
      for (i in 0 until want.length()) {
        val name = want.optString(i)
        if (name.isEmpty()) continue
        val e = k.optJSONObject(name)
        val uri = e?.optString("uri", "") ?: ""
        if (uri.startsWith("data:image/")) found.put(name, uri)
        else if (e == null || now - e.optLong("at", 0) > ICON_RETRY_MS) miss.put(name)
      }
      out.put(kind, found)
      todo.put(kind, miss)
    }
    val asked = KINDS.sumOf { todo.getJSONArray(it).length() }
    if (asked > 0 && client != null) {
      try {
        val r = client.call("POST", "/v1/icons/find", store.token, todo, timeoutMs = 30_000)
        for (kind in KINDS) {
          val k = cache.getJSONObject(kind)
          val got = r.optJSONObject(kind) ?: JSONObject()
          val miss = todo.getJSONArray(kind)
          for (i in 0 until miss.length()) {
            val name = miss.getString(i)
            val uri = got.optString(name, "")
            k.put(name, JSONObject().put("uri", if (uri.startsWith("data:image/")) uri else "").put("at", now))
            if (uri.startsWith("data:image/")) out.getJSONObject(kind).put(name, uri)
          }
        }
        iconFile(store).writeText(cache.toString())
      } catch (e: Exception) {
        // the PC is not reachable or older than 0.17: the tiles stay, ask again next time
      }
    }
    return out
  }

  fun clear(store: Store) {
    store.statsDir.listFiles()?.forEach { it.delete() }
  }
}
