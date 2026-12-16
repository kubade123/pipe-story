package app.pipestory.companion

import android.content.Context
import org.json.JSONObject
import java.io.File
import java.util.Base64

/**
 * The phone's relay settings and its cycle (docs/RELAY.md, the phone part). The key comes from the PC over
 * the paired LAN connection (`GET /v1/relay`, §2.2) and is kept wrapped by a key in the Android Keystore
 * (never in plain prefs, never in logs; the app's data is excluded from Android backups). The phone signs
 * into the same Google account itself (§8). A sync tries the PC on the LAN first and uses the relay only
 * when the PC does not answer ([Sync.run]).
 */
object Relay {
  private const val ALIAS = "pipestory-relay"
  @Volatile private var cachedKey: Pair<String, RelayKey>? = null

  /** The PC has the relay on, with Google Drive, and gave this phone the key. */
  fun configured(store: Store): Boolean =
    store.prefs.getBoolean("relay.enabled", false) && store.prefs.getString("relay.backend", null) == "gdrive" && key(store) != null

  /** ... and the owner signed in on the phone: a sync may use it. */
  fun usable(store: Store): Boolean = configured(store) && store.prefs.getBoolean("relay.signed_in", false)

  fun key(store: Store): RelayKey? {
    val enc = store.prefs.getString("relay.key_enc", null) ?: return null
    cachedKey?.let { if (it.first == enc) return it.second }
    return try {
      RelayKey(Base64.getDecoder().decode(TokenBox.decrypt(enc, ALIAS))).also { cachedKey = enc to it }
    } catch (e: Exception) {
      null // the Keystore key is gone (a restore onto another phone): the next LAN sync hands the key over again
    }
  }

  /**
   * Part of a LAN sync: ask the PC for the relay key. A PC without the relay answers 404 (nothing changes);
   * `enabled: false` forgets the key here. Never fails the sync.
   */
  fun refreshFromPc(store: Store, client: PinnedClient) {
    val r = try { client.call("GET", "/v1/relay", store.token) } catch (e: SyncException) {
      if (e.code == 401) throw e
      // a PC without the relay (older, or another one): nothing of a relay from before stays
      if (e.code == 404) forget(store)
      return
    }
    val e = store.prefs.edit()
    val enabled = r.optBoolean("enabled", false)
    val keyB64 = r.optString("key_b64", "")
    if (!enabled || keyB64.isEmpty()) {
      e.putBoolean("relay.enabled", false).remove("relay.key_enc").remove("relay.key_id").apply()
      cachedKey = null
      return
    }
    val key = RelayKey(Base64.getDecoder().decode(keyB64))
    if (key.keyIdHex != store.prefs.getString("relay.key_id", null) || key(store) == null) {
      e.putString("relay.key_enc", TokenBox.encrypt(keyB64, ALIAS)).putString("relay.key_id", key.keyIdHex)
      stateFile(store).delete() // a new key: what the phone read with the old one is read again
    }
    e.putBoolean("relay.enabled", true).putString("relay.pc_id", r.optString("pc_id", "").ifEmpty { null })
      .putString("relay.backend", r.optString("backend", "").ifEmpty { null })
      .putString("relay.account", r.optString("account_email", "").ifEmpty { null })
      .apply()
  }

  /** Pairing with `newPc`: is the relay that is kept (paired with `pairedPc`, relay of `relayPc`) another PC's? */
  fun otherPc(pairedPc: String?, relayPc: String?, newPc: String): Boolean =
    (pairedPc != null && pairedPc != newPc) || (relayPc != null && relayPc != newPc)

  fun forget(store: Store) {
    store.prefs.edit().apply { store.prefs.all.keys.filter { it.startsWith("relay.") }.forEach { remove(it) } }.apply()
    stateFile(store).delete()
    cachedKey = null
  }

  /** Signed in (or not) after Google's screen; the account it used. */
  fun setSignedIn(store: Store, on: Boolean) {
    store.prefs.edit().putBoolean("relay.signed_in", on).remove("relay.error").apply()
  }

  fun account(store: Store): String? = store.prefs.getString("relay.account", null)

  private fun stateFile(store: Store) = File(store.relayDir, "state.json")

  /** One relay cycle (the caller holds the sync lock). Plain errors go to the Sync screen. */
  fun cycle(context: Context, store: Store, out: JSONObject): JSONObject {
    val key = key(store) ?: return out.put("error", I18n.msg("relay_key_changed"))
    try {
      val drive = DriveBackend(GoogleAuth.tokens(context, account(store)))
      val r = RelayCycle(drive, key, Home(context, store)).run()
      store.prefs.edit().putString("relay.route", "relay").putLong("relay.last_ms", System.currentTimeMillis())
        .putBoolean("relay.published", r.published).putInt("relay.bad", r.bad).remove("relay.error").apply()
      store.lastSyncMs = System.currentTimeMillis()
      store.lastError = null
      return out.put("route", "relay").put("sent_sessions", r.sessionsSent).put("sent_notes", r.notesSent).put("relay_blobs", r.blobsSent)
        .put("relay_edits", r.editsSent).put("episodes", r.fetched)
    } catch (e: RelayException) {
      // only when Google needs the owner's yes again; a refused token is renewed on its own
      if (e.consent) {
        store.prefs.edit().putBoolean("relay.signed_in", false).apply()
        Sync.schedule(context) // back to the home-Wi-Fi schedule until connected again
      }
      return fail(store, out, e.plain)
    } catch (e: RelayBadBlob) {
      return fail(store, out, I18n.msg("relay_key_changed"))
    } catch (e: Exception) {
      return fail(store, out, I18n.msg("relay_failed", "error" to "${e.javaClass.simpleName}: ${e.message}".take(120)))
    }
  }

  private fun fail(store: Store, out: JSONObject, msg: String): JSONObject {
    store.prefs.edit().putString("relay.error", msg).putString("relay.route", "relay").apply()
    store.lastError = msg
    return out.put("route", "relay").put("error", msg)
  }

  /** What the Sync screen shows about the relay. */
  fun state(store: Store): JSONObject {
    val p = store.prefs
    val edits = store.queuedCount("todo") + store.queuedCount("fb") + store.queuedCount("pause")
    return JSONObject()
      .put("enabled", p.getBoolean("relay.enabled", false))
      .put("backend", p.getString("relay.backend", null) ?: JSONObject.NULL)
      .put("has_key", key(store) != null)
      .put("account", account(store) ?: JSONObject.NULL)
      .put("signed_in", p.getBoolean("relay.signed_in", false))
      .put("route", p.getString("relay.route", null) ?: JSONObject.NULL)
      .put("last_utc", p.getLong("relay.last_ms", 0L).takeIf { it > 0 }?.let { Sync.isoUtc(it) } ?: JSONObject.NULL)
      .put("error", p.getString("relay.error", null) ?: JSONObject.NULL)
      .put("published", p.getBoolean("relay.published", true))
      .put("bad", p.getInt("relay.bad", 0))
      .put("queued_edits", edits)
  }

  fun route(store: Store, r: String) = store.prefs.edit().putString("relay.route", r).apply()

  /** [RelayHome] on the phone's own storage (the same folders a LAN sync fills). */
  private class Home(private val context: Context, private val store: Store) : RelayHome {
    override val deviceId get() = store.deviceId
    override val queueDir get() = store.queueDir
    override val failedDir get() = store.failedDir
    override val episodesDir get() = store.episodesDir
    override val statsDir get() = store.statsDir
    override val todosDir get() = store.todosDir
    override val music get() = store.music
    override val health get() = store.health
    override fun loadState(): JSONObject = runCatching { JSONObject(stateFile(store).readText()) }.getOrNull() ?: JSONObject()
    override fun saveState(s: JSONObject) = writeAtomic(stateFile(store), s.toString())
    override fun adoptPause(answer: JSONObject) = Sync.adopt(store, answer)
    override fun episodeReady(ready: JSONObject) = Sync.notifyReady(context, store, ready)
  }
}
