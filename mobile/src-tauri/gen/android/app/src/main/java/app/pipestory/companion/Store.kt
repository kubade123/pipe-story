package app.pipestory.companion

import android.content.Context
import android.content.SharedPreferences
import android.os.Build
import org.json.JSONObject
import java.io.File
import java.security.SecureRandom

/**
 * Everything the companion keeps, in its private app storage only:
 * pairing (PC address, certificate pin, device token), settings, the offline
 * queue (files under queue/), voice notes (notes/) and the episode cache (episodes/).
 */
class Store(context: Context) {
  private val app = context.applicationContext
  val prefs: SharedPreferences = app.getSharedPreferences("pipestory", Context.MODE_PRIVATE)
  val queueDir = File(app.filesDir, "queue").apply { mkdirs() }
  val notesDir = File(app.filesDir, "notes").apply { mkdirs() }
  val episodesDir = File(app.filesDir, "episodes").apply { mkdirs() }
  /** Notes the PC refused (400/413) or whose audio is gone: listed on the Note screen to retry or delete. */
  val failedDir = File(app.filesDir, "failed").apply { mkdirs() }
  /** 0.13 Stats pages and icons from the PC (StatsSync). */
  val statsDir = File(app.filesDir, "stats").apply { mkdirs() }
  /** 0.24 the last to-do list from the PC (Todos). */
  val todosDir = File(app.filesDir, "todos").apply { mkdirs() }
  /** The relay's own state (Relay.kt: what was read from Drive); the key itself is in prefs, Keystore-wrapped. */
  val relayDir = File(app.filesDir, "relay").apply { mkdirs() }

  /** `android-` + 16 hex, made once; never IMEI, phone number or accounts. */
  val deviceId: String
    get() {
      prefs.getString("device_id", null)?.let { return it }
      val b = ByteArray(8).also { SecureRandom().nextBytes(it) }
      val id = "android-" + b.joinToString("") { "%02x".format(it) }
      prefs.edit().putString("device_id", id).apply()
      return id
    }

  var deviceName: String
    get() = prefs.getString("device_name", null) ?: (Build.MODEL ?: "Android phone")
    set(v) = prefs.edit().putString("device_name", v.take(60)).apply()

  val paired: Boolean get() = token != null && host != null
  val host: String? get() = prefs.getString("host", null)

  /** The PC's addresses from the pairing code, the one that worked last first. */
  val hosts: List<String>
    get() = (listOfNotNull(host) + (prefs.getString("hosts", null)?.split(',') ?: emptyList())).filter { it.isNotBlank() }.distinct()

  fun setHosts(working: String, all: List<String>) {
    prefs.edit().putString("host", working).putString("hosts", all.joinToString(",")).apply()
  }
  val port: Int get() = prefs.getInt("port", 0)
  val pin: String? get() = prefs.getString("pin", null)
  /** The device token, encrypted with a key in the Android Keystore (TokenBox); an older plain one is moved over. */
  val token: String? get() = TokenBox.read(prefs)
  val pcName: String? get() = prefs.getString("pc_name", null)

  fun savePairing(host: String, port: Int, pin: String, token: String, pcName: String, pcId: String) {
    // another PC: the old one's relay key and Google sign-in must not carry this phone's data to its Drive
    if (Relay.otherPc(prefs.getString("pc_id", null), prefs.getString("relay.pc_id", null), pcId)) Relay.forget(this)
    prefs.edit()
      .putString("host", host).putInt("port", port).putString("pin", pin.uppercase())
      .putString("pc_name", pcName).putString("pc_id", pcId)
      .putLong("paired_ms", System.currentTimeMillis())
      // start reading phone usage from the moment of pairing
      .putLong("usage_read_ms", prefs.getLong("usage_read_ms", System.currentTimeMillis()))
      .remove("last_error")
      // another PC (or this one again): ask it which app icons it has before sending any
      .remove("icons_sent").remove("icons_checked").remove("icons_listed")
      // 0.16: what the PC says about pause is asked again
      .remove("pc_pause").remove("pc_pause_ok").remove("pause_seen_ms")
      // another PC has none of the sleep and steps yet
      .remove("health_sent").remove("pc_health").apply()
    TokenBox.write(prefs, token)
  }

  fun forgetPairing() {
    prefs.edit().remove("host").remove("hosts").remove("port").remove("pin").remove("token").remove(TokenBox.KEY).remove("pc_name").remove("pc_id")
      .remove("last_error").apply()
    TokenBox.forget()
    Relay.forget(this) // the relay key came through this pairing
    StatsSync.clear(this) // another PC would have other numbers
  }

  /**
   * 0.16: the phone's pause, until when (0 = recording, PauseRules.FOREVER = until resumed).
   * Before 0.16 it was a switch (`paused`): on = until resumed.
   */
  var pauseUntilMs: Long
    get() = if (prefs.contains("pause_until_ms")) prefs.getLong("pause_until_ms", 0L)
      else if (prefs.getBoolean("paused", false)) PauseRules.FOREVER else 0L
    set(v) = prefs.edit().putLong("pause_until_ms", v).remove("paused").apply()

  val paused: Boolean get() = PauseRules.paused(pauseUntilMs, System.currentTimeMillis())

  /** The phone's paused windows (usage and songs inside them are never sent). */
  var pauseWindows: List<PauseWindow>
    get() = PauseRules.fromJson(prefs.getString("pause_windows", null))
    set(v) = prefs.edit().putString("pause_windows", PauseRules.toJson(v)).apply()

  /** Pause the phone from `from` until `until` (FOREVER = until resumed). */
  fun pausePhone(from: Long, until: Long) = synchronized(Store::class.java) {
    val now = System.currentTimeMillis()
    pauseWindows = PauseRules.pause(pauseWindows, from, until, now)
    pauseUntilMs = until
  }

  fun resumePhone() = synchronized(Store::class.java) {
    val now = System.currentTimeMillis()
    pauseWindows = PauseRules.resume(pauseWindows, now)
    pauseUntilMs = 0L
  }

  /** The PC's phone-side `updated_ms` last applied here. */
  var pauseSeenMs: Long
    get() = prefs.getLong("pause_seen_ms", 0L)
    set(v) = prefs.edit().putLong("pause_seen_ms", v).apply()

  /** The PC's own pause as it last said (`{paused, forever, until_ms}`), null = not known. */
  var pcPause: JSONObject?
    get() = prefs.getString("pc_pause", null)?.let { runCatching { JSONObject(it) }.getOrNull() }
    set(v) = prefs.edit().apply { if (v == null) remove("pc_pause") else putString("pc_pause", v.toString()) }.apply()

  /** false = the PC is older than 0.16 (no /v1/pause); null = not asked yet. */
  var pcPauseSupported: Boolean?
    get() = if (prefs.contains("pc_pause_ok")) prefs.getBoolean("pc_pause_ok", false) else null
    set(v) = prefs.edit().apply { if (v == null) remove("pc_pause_ok") else putBoolean("pc_pause_ok", v) }.apply()

  /** 0.17 daily reminder: "Your story for today is ready" (on by default, 21:00). */
  var nudge: Boolean
    get() = prefs.getBoolean("nudge", true)
    set(v) = prefs.edit().putBoolean("nudge", v).apply()

  var nudgeTime: String
    get() = prefs.getString("nudge_time", null) ?: "21:00"
    set(v) = prefs.edit().putString("nudge_time", v).apply()

  /** a toast and a tap of vibration when a note is saved or uploaded (on by default). */
  var feedback: Boolean
    get() = prefs.getBoolean("feedback", true)
    set(v) = prefs.edit().putBoolean("feedback", v).apply()

  /** PipeStory in Android's Share menu (on by default; the component is switched in CompanionPlugin). */
  var shareTarget: Boolean
    get() = prefs.getBoolean("share_target", true)
    set(v) = prefs.edit().putBoolean("share_target", v).apply()

  /** 0.15 music: share what plays (off by default; needs notification access). */
  var music: Boolean
    get() = prefs.getBoolean("music", false)
    set(v) = prefs.edit().putBoolean("music", v).apply()

  /** The PC's answer about phone music: true, false (off on the PC), null (not asked yet / older PC). */
  var pcMusic: Boolean?
    get() = if (prefs.contains("pc_music")) prefs.getBoolean("pc_music", false) else null
    set(v) = prefs.edit().apply { if (v == null) remove("pc_music") else putBoolean("pc_music", v) }.apply()

  /** Sleep and steps from Health Connect (off by default). */
  var health: Boolean
    get() = prefs.getBoolean("health", false)
    set(v) = prefs.edit().putBoolean("health", v).apply()

  /** The PC's answer about them: true, false (off on the PC), null (not asked yet / older PC). */
  var pcHealth: Boolean?
    get() = if (prefs.contains("pc_health")) prefs.getBoolean("pc_health", false) else null
    set(v) = prefs.edit().apply { if (v == null) remove("pc_health") else putBoolean("pc_health", v) }.apply()

  /** id -> value of what was queued, so only new and changed records go again (HealthRules). */
  var healthSent: Map<String, String>
    get() = runCatching {
      val o = JSONObject(prefs.getString("health_sent", null) ?: "{}")
      o.keys().asSequence().associateWith { o.getString(it) }
    }.getOrDefault(emptyMap())
    set(v) = prefs.edit().putString("health_sent", JSONObject(v).toString()).apply()

  var usageReadMs: Long
    get() = prefs.getLong("usage_read_ms", System.currentTimeMillis())
    set(v) = prefs.edit().putLong("usage_read_ms", v).apply()

  var lastSyncMs: Long
    get() = prefs.getLong("last_sync_ms", 0)
    set(v) = prefs.edit().putLong("last_sync_ms", v).apply()

  var lastError: String?
    get() = prefs.getString("last_error", null)
    set(v) = prefs.edit().putString("last_error", v).apply()

  /** U6: the PC's day start ("HH:MM", from /v1/status); the phone's default note day follows it. */
  var dayStart: String
    get() = prefs.getString("day_start", null) ?: "04:00"
    set(v) = prefs.edit().putString("day_start", v.take(5)).apply()

  var newestEpisode: String?
    get() = prefs.getString("newest_episode", null)
    set(v) = prefs.edit().putString("newest_episode", v).apply()

  // ------------------------------------------------------- app icons --

  /** Packages seen in usage whose icon the PC should have (AppIcons). */
  var iconPackages: Set<String>
    get() = prefs.getStringSet("icon_packages", null)?.toSet() ?: emptySet()
    set(v) = prefs.edit().putStringSet("icon_packages", v.sorted().takeLast(500).toSet()).apply()

  /** package -> SHA-256 of the icon the PC has. */
  var iconsSent: JSONObject
    get() = try { JSONObject(prefs.getString("icons_sent", null) ?: "{}") } catch (e: Exception) { JSONObject() }
    set(v) = prefs.edit().putString("icons_sent", v.toString()).apply()

  /** package -> when its icon was last rendered and compared. */
  var iconsChecked: JSONObject
    get() = try { JSONObject(prefs.getString("icons_checked", null) ?: "{}") } catch (e: Exception) { JSONObject() }
    set(v) = prefs.edit().putString("icons_checked", v.toString()).apply()

  var iconsListed: Boolean
    get() = prefs.getBoolean("icons_listed", false)
    set(v) = prefs.edit().putBoolean("icons_listed", v).apply()

  // ------------------------------------------------------------ queue --

  fun enqueue(kind: String, id: String, body: JSONObject) {
    val f = File(queueDir, "$kind-$id.json")
    val tmp = File(queueDir, "$kind-$id.json.tmp")
    try {
      tmp.writeText(body.toString())
    } catch (e: java.io.IOException) {
      tmp.delete()
      throw StorageFullException()
    }
    if (!tmp.renameTo(f)) { tmp.delete(); throw StorageFullException() }
    // the waiting-events counter moves with the queue (state() never re-reads the files)
    val n = EVENT_KEYS[kind]?.let { body.optJSONArray(it)?.length() } ?: return
    synchronized(Store::class.java) {
      if (prefs.contains("qn_$kind")) prefs.edit().putInt("qn_$kind", prefs.getInt("qn_$kind", 0) + n).apply()
    }
  }

  /** Events waiting in the `kind` queue (usage: events, media: tracks): a counter, read in no time. */
  fun queuedEvents(kind: String): Int =
    if (prefs.contains("qn_$kind")) prefs.getInt("qn_$kind", 0) else recount(kind)

  /** Count the files again (after a sync or a pause change took some away); the counter then starts over from it. */
  fun recount(kind: String): Int = synchronized(Store::class.java) {
    val key = EVENT_KEYS[kind] ?: return 0
    val n = queued(kind).sumOf { f -> runCatching { JSONObject(f.readText()).getJSONArray(key).length() }.getOrDefault(0) }
    prefs.edit().putInt("qn_$kind", n).apply()
    n
  }

  fun queued(kind: String): List<File> =
    (queueDir.listFiles { f -> f.name.startsWith("$kind-") && f.name.endsWith(".json") } ?: emptyArray())
      .sortedBy { it.name }

  fun queuedCount(kind: String): Int = queued(kind).size

  companion object {
    private val EVENT_KEYS = mapOf("usage" to "events", "media" to "tracks")
  }
}

/** Write a file in one piece (a second writer or a reader never sees half of it). */
fun writeAtomic(f: File, bytes: ByteArray) {
  val tmp = File(f.parentFile, f.name + ".${System.nanoTime()}.tmp")
  tmp.writeBytes(bytes)
  if (!tmp.renameTo(f)) { tmp.delete(); f.writeBytes(bytes) }
}

fun writeAtomic(f: File, text: String): Unit = writeAtomic(f, text.toByteArray(Charsets.UTF_8))
