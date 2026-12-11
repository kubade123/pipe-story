package app.pipestory.companion

import org.json.JSONArray
import org.json.JSONObject
import java.io.File

/**
 * Bet sides and story ratings on the phone (F2/I1). The PC owns the data (`GET /v1/feedback`: per episode day
 * "Prediksi kemarin" and whether the prediction can be bet on, the score, the sides and ratings); the phone
 * keeps the last answer in `feedback.json` so the episode works offline. A tap is queued
 * (`queue/fb-<kind>-<date>.json`: one per kind and day, a newer tap replaces an older one, so a retry or a
 * second tap never doubles) and sent on the next sync (`POST /v1/feedback`). The PC keeps whichever
 * change is latest, so something changed there afterwards stays. A PC without it answers 404: the cache and
 * the queued taps are kept.
 */
object Bets {
  private val DATE = Regex("^\\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\\d|3[01])$")
  private val SIDES = setOf("agree", "disagree", "none")
  private val RATINGS = setOf("yes", "so", "no", "none")
  private val REASONS = listOf("too_long", "wrong_fact", "not_funny", "too_shallow", "other")

  fun validDate(d: String) = DATE.matches(d)

  private fun cache(store: Store) = File(store.todosDir, "feedback.json")

  private fun pendingEvents(store: Store): List<JSONObject> =
    store.queued("fb").mapNotNull { f -> runCatching { JSONObject(f.readText()) }.getOrNull() }

  /** One episode day as the screen shows it: the saved answer with the taps still waiting for the PC applied. */
  fun read(store: Store, date: String): JSONObject {
    require(validDate(date)) { "bad date" }
    val stored = runCatching { JSONObject(cache(store).readText()) }.getOrNull() ?: JSONObject()
    return view(stored, pendingEvents(store), date)
  }

  fun view(stored: JSONObject, events: List<JSONObject>, date: String): JSONObject {
    val day = stored.optJSONObject("days")?.optJSONObject(date)
    var side: Any? = stored.optJSONObject("sides")?.optString(date, "")?.takeIf { it.isNotEmpty() } ?: JSONObject.NULL
    var rating: Any? = stored.optJSONObject("ratings")?.optJSONObject(date)?.let {
      JSONObject().put("rating", it.optString("rating")).put("reasons", it.optJSONArray("reasons") ?: JSONArray())
    } ?: JSONObject.NULL
    // an unsent tap is the newest thing there is (the PC sorts it out when it hears it)
    for (ev in events.sortedBy { it.optLong("updated_ms", 0L) }) {
      if (ev.optString("date") != date) continue
      when (ev.optString("kind")) {
        "side" -> side = ev.optString("side").takeIf { it == "agree" || it == "disagree" } ?: JSONObject.NULL
        "rating" -> rating = ev.optString("rating").takeIf { it == "yes" || it == "so" || it == "no" }
          ?.let { JSONObject().put("rating", it).put("reasons", ev.optJSONArray("reasons") ?: JSONArray()) } ?: JSONObject.NULL
      }
    }
    return JSONObject()
      .put("yesterday", day?.optJSONObject("yesterday") ?: JSONObject.NULL)
      .put("checkable", day?.optBoolean("checkable", false) ?: false)
      .put("side", side).put("rating", rating)
      .put("score", stored.optJSONObject("score") ?: JSONObject.NULL)
      .put("pending", events.count { it.optString("date") == date })
  }

  /** Take (or take back: "none") a side on the prediction of an episode day: shown at once, queued for the PC. */
  fun tapSide(store: Store, date: String, side: String, nowMs: Long = System.currentTimeMillis()): JSONObject {
    require(validDate(date) && side in SIDES) { "bad side" }
    store.enqueue("fb", "side-$date", JSONObject().put("kind", "side").put("date", date).put("side", side).put("updated_ms", nowMs))
    return read(store, date)
  }

  /** Rate an episode day (yes / so / no, or "none" to take it back) with optional reasons. */
  fun tapRating(store: Store, date: String, rating: String, reasons: List<String>, nowMs: Long = System.currentTimeMillis()): JSONObject {
    require(validDate(date) && rating in RATINGS) { "bad rating" }
    val why = if (rating == "so" || rating == "no") REASONS.filter { it in reasons } else emptyList()
    store.enqueue(
      "fb", "rating-$date",
      JSONObject().put("kind", "rating").put("date", date).put("rating", rating).put("reasons", JSONArray(why)).put("updated_ms", nowMs),
    )
    return read(store, date)
  }

  /** Part of a sync: send the queued taps (or just ask), keep the answer. 404 = a PC without it: nothing changes. */
  fun sync(store: Store, client: PinnedClient) {
    val files = store.queued("fb")
    val changes = JSONArray()
    files.forEach { f -> runCatching { changes.put(JSONObject(f.readText())) } }
    val answer = try {
      if (changes.length() > 0) client.call("POST", "/v1/feedback", store.token, JSONObject().put("changes", changes))
      else client.call("GET", "/v1/feedback", store.token)
    } catch (e: SyncException) {
      if (e.code == 404) return
      if (e.code == 400) { files.forEach { it.delete() }; return } // the PC refused them: never retried forever
      throw e
    }
    if (answer.optJSONObject("days") == null) return
    files.forEach { it.delete() }
    cache(store).writeText(answer.put("synced_ms", System.currentTimeMillis()).toString())
  }
}
