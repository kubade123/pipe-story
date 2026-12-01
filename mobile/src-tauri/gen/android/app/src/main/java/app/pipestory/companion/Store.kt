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
  val token: String? get() = prefs.getString("token", null)
  val pcName: String? get() = prefs.getString("pc_name", null)

  fun savePairing(host: String, port: Int, pin: String, token: String, pcName: String, pcId: String) {
    prefs.edit()
      .putString("host", host).putInt("port", port).putString("pin", pin.uppercase())
      .putString("token", token).putString("pc_name", pcName).putString("pc_id", pcId)
      .putLong("paired_ms", System.currentTimeMillis())
      // start reading phone usage from the moment of pairing
      .putLong("usage_read_ms", prefs.getLong("usage_read_ms", System.currentTimeMillis()))
      .remove("last_error")
      // another PC (or this one again): ask it which app icons it has before sending any
      .remove("icons_sent").remove("icons_checked").remove("icons_listed").apply()
  }

  fun forgetPairing() {
    prefs.edit().remove("host").remove("hosts").remove("port").remove("pin").remove("token").remove("pc_name").remove("pc_id")
      .remove("last_error").apply()
  }

  var paused: Boolean
    get() = prefs.getBoolean("paused", false)
    set(v) = prefs.edit().putBoolean("paused", v).apply()

  /** 0.15 music: share what plays (off by default; needs notification access). */
  var music: Boolean
    get() = prefs.getBoolean("music", false)
    set(v) = prefs.edit().putBoolean("music", v).apply()

  /** The PC's answer about phone music: true, false (off on the PC), null (not asked yet / older PC). */
  var pcMusic: Boolean?
    get() = if (prefs.contains("pc_music")) prefs.getBoolean("pc_music", false) else null
    set(v) = prefs.edit().apply { if (v == null) remove("pc_music") else putBoolean("pc_music", v) }.apply()

  var usageReadMs: Long
    get() = prefs.getLong("usage_read_ms", System.currentTimeMillis())
    set(v) = prefs.edit().putLong("usage_read_ms", v).apply()

  var lastSyncMs: Long
    get() = prefs.getLong("last_sync_ms", 0)
    set(v) = prefs.edit().putLong("last_sync_ms", v).apply()

  var lastError: String?
    get() = prefs.getString("last_error", null)
    set(v) = prefs.edit().putString("last_error", v).apply()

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
    tmp.writeText(body.toString())
    tmp.renameTo(f)
  }

  fun queued(kind: String): List<File> =
    (queueDir.listFiles { f -> f.name.startsWith("$kind-") && f.name.endsWith(".json") } ?: emptyArray())
      .sortedBy { it.name }

  fun queuedCount(kind: String): Int = queued(kind).size
}
