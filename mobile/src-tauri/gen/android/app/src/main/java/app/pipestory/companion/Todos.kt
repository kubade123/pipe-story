package app.pipestory.companion

import org.json.JSONArray
import org.json.JSONObject
import java.io.File

/**
 * 0.24 to-dos from notes on the phone. The PC owns the list (`GET /v1/todos`); the phone keeps the last
 * copy in `todos.json` so the screen works offline, and a tick is queued (`queue/todo-<id>.json`, one
 * per to-do: a newer tick replaces an older one) and sent on the next sync (`POST /v1/todos`).
 * The merge rule is the PC's too: the latest `updated_ms` wins, so a change made on the PC after the
 * tick stays. A PC before 0.24 answers 404: the stored list and the queued ticks are kept.
 */
object Todos {
  private val ID = Regex("^td-m?[0-9a-f]{1,28}$")

  fun validId(id: String) = ID.matches(id)

  private fun cache(store: Store) = File(store.todosDir, "todos.json")

  /** The stored list with the ticks still waiting for the PC applied; `pending` = how many wait. */
  fun read(store: Store): JSONObject {
    val stored = runCatching { JSONObject(cache(store).readText()) }.getOrNull()
    val list = stored?.optJSONArray("todos") ?: JSONArray()
    val pending = pendingEvents(store)
    return JSONObject().put("todos", merge(list, pending)).put("pending", pending.size)
      .put("synced_ms", stored?.optLong("synced_ms", 0L) ?: 0L)
  }

  /** Tick (or un-tick) on the phone: shown at once, queued for the PC. */
  fun tick(store: Store, id: String, done: Boolean, nowMs: Long = System.currentTimeMillis()): JSONObject {
    require(validId(id)) { "bad to-do" }
    store.enqueue("todo", id, JSONObject().put("id", id).put("status", if (done) "done" else "open").put("updated_ms", nowMs))
    return read(store)
  }

  private fun pendingEvents(store: Store): List<JSONObject> =
    store.queued("todo").mapNotNull { f -> runCatching { JSONObject(f.readText()) }.getOrNull() }

  /** Server list + queued ticks: an event applies only when it is newer than the item (the PC wins ties and later edits). */
  fun merge(server: JSONArray, events: List<JSONObject>): JSONArray {
    val byId = events.associateBy { it.optString("id") }
    val out = JSONArray()
    for (i in 0 until server.length()) {
      val t = JSONObject(server.getJSONObject(i).toString())
      val ev = byId[t.optString("id")]
      if (ev != null && ev.optLong("updated_ms", 0L) > t.optLong("updated_ms", 0L)) {
        val done = ev.optString("status") == "done"
        t.put("done_by", if (done) (if (t.optJSONObject("suggested") != null) "suggested" else "you") else JSONObject.NULL)
        t.put("status", ev.optString("status")).put("updated_ms", ev.optLong("updated_ms")).put("suggested", JSONObject.NULL)
      }
      out.put(t)
    }
    return out
  }

  /**
   * Part of a sync: send the queued ticks (or just ask), keep the answer. A tick for a to-do the PC no
   * longer has is harmless (the PC ignores it). 404 = a PC before 0.24: nothing changes.
   */
  fun sync(store: Store, client: PinnedClient) {
    val files = store.queued("todo")
    val changes = JSONArray()
    files.forEach { f -> runCatching { changes.put(JSONObject(f.readText())) } }
    val answer = try {
      if (changes.length() > 0) client.call("POST", "/v1/todos", store.token, JSONObject().put("changes", changes))
      else client.call("GET", "/v1/todos", store.token)
    } catch (e: SyncException) {
      if (e.code == 404) return
      if (e.code == 400) { files.forEach { it.delete() }; return } // the PC refused them: never retried forever
      throw e
    }
    val list = answer.optJSONArray("todos") ?: return
    files.forEach { it.delete() }
    File(store.todosDir, "todos.json").writeText(JSONObject().put("todos", list).put("synced_ms", System.currentTimeMillis()).toString())
  }
}
