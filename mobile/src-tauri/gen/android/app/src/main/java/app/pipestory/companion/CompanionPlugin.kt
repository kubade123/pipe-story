package app.pipestory.companion

import android.Manifest
import android.app.Activity
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.provider.Settings
import androidx.activity.result.ActivityResult
import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.PermissionController
import app.tauri.PermissionState
import app.tauri.annotation.ActivityCallback
import app.tauri.annotation.Command
import app.tauri.annotation.Permission
import app.tauri.annotation.PermissionCallback
import app.tauri.annotation.TauriPlugin
import app.tauri.plugin.Invoke
import app.tauri.plugin.JSObject
import app.tauri.plugin.Plugin
import com.google.zxing.integration.android.IntentIntegrator
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.util.concurrent.Executors

/**
 * The Android side of PipeStory's phone companion (docs/ANDROID_COMPANION.md).
 * Rust forwards allowlisted calls here (`phone` command in src/lib.rs). Work that
 * touches the network or disk runs on one background thread; nothing blocks the UI.
 */
@TauriPlugin(
  permissions = [
    Permission(strings = [Manifest.permission.RECORD_AUDIO], alias = "microphone"),
    Permission(strings = ["android.permission.POST_NOTIFICATIONS"], alias = "notifications"),
    // Android 17+: talking to a PC on the home network needs the local network permission
    Permission(strings = ["android.permission.ACCESS_LOCAL_NETWORK"], alias = "localNetwork"),
    // Health Connect on Android 14+ (read only; older Android asks through Health Connect's own screen)
    Permission(strings = ["android.permission.health.READ_SLEEP", "android.permission.health.READ_STEPS", "android.permission.health.READ_HEALTH_DATA_IN_BACKGROUND"], alias = "health"),
  ]
)
class CompanionPlugin(private val activity: Activity) : Plugin(activity) {
  private val store = Store(activity)
  private val bg = Executors.newSingleThreadExecutor()
  // Recording and saving notes use only the phone's own storage. They get their own thread so
  // they never wait behind a sync that is still trying to reach a PC that is switched off.
  private val local = Executors.newSingleThreadExecutor()
  // Screens read what is stored on the phone on this pool; only sync and refresh use the network thread (bg).
  private val ui = Executors.newFixedThreadPool(2)

  /** The PC if the last sync or probe found it answering, else null at once: a screen never waits to find out. */
  private fun uiClient(): PinnedClient? =
    if (!store.paired) null else PcState.peek(store)?.let { PinnedClient(it, store.port, store.pin!!) }

  init {
    Sync.storeContext = activity.applicationContext
    if (store.paired) Sync.schedule(activity)
    // RELAY.md §9: a sync on app open (any network) when the relay is set up; LAN-only phones as before
    if (store.paired && Relay.usable(store)) try { Sync.kick(activity) } catch (e: Exception) { }
    // 0.9 updates: the daily check (WorkManager), unless turned off in Settings
    if (Updater.auto(store)) Updater.schedule(activity) else Updater.unschedule(activity)
    Nudge.schedule(activity)
    // B6: a recording the system killed (rec-*.m4a) is queued if it can be played, else cleaned up
    local.execute { try { Recording.recover(activity, store) } catch (e: Exception) { } }
    // a recording still running (the screen was recreated): keep the screen on again
    if (Recording.recording) keepScreenOn(true)
    // the network changed (Wi-Fi back, another network): forget "PC is down" and look again in the background
    try {
      val cm = activity.getSystemService(android.content.Context.CONNECTIVITY_SERVICE) as android.net.ConnectivityManager
      cm.registerDefaultNetworkCallback(object : android.net.ConnectivityManager.NetworkCallback() {
        override fun onAvailable(network: android.net.Network) {
          PcState.reset()
          if (store.paired) bg.execute { Sync.pauseNow(activity, force = true) }
        }
      })
    } catch (e: Exception) { }
  }

  private fun work(invoke: Invoke, ex: java.util.concurrent.Executor = bg, f: () -> JSONObject) {
    ex.execute {
      try {
        invoke.resolve(JSObject(f().toString()))
      } catch (e: SyncException) {
        if (e.code == 0) PcState.markDown() // it went away since the last probe: stop trying for a while
        invoke.reject(e.message)
      } catch (e: UpdateException) {
        invoke.reject(e.message)
      } catch (e: IllegalArgumentException) {
        invoke.reject(e.message)
      } catch (e: StorageFullException) {
        invoke.reject(I18n.msg("storage_full"))
      } catch (e: java.io.IOException) {
        // a full disk shows up as ENOSPC; anything else keeps its own text
        if (e.message?.contains("ENOSPC") == true || e.message?.contains("No space", ignoreCase = true) == true) invoke.reject(I18n.msg("storage_full"))
        else invoke.reject("${e.javaClass.simpleName}: ${e.message}")
      } catch (e: Exception) {
        invoke.reject("${e.javaClass.simpleName}: ${e.message}")
      }
    }
  }

  private fun state(): JSONObject {
    val notif = if (Build.VERSION.SDK_INT >= 33) getPermissionState("notifications") == PermissionState.GRANTED else true
    return JSONObject()
      .put("paired", store.paired)
      .put("pc_name", store.pcName ?: JSONObject.NULL)
      .put("pc_address", if (store.paired) "${store.host}:${store.port}" else JSONObject.NULL)
      .put("pin", store.pin ?: JSONObject.NULL)
      .put("device_id", store.deviceId)
      .put("device_name", store.deviceName)
      .put("paused", store.paused)
      // 0.16 pause for PC + phone
      .put("pause_until_ms", store.pauseUntilMs.takeIf { store.paused && it != PauseRules.FOREVER } ?: JSONObject.NULL)
      .put("pc_pause", store.pcPause ?: JSONObject.NULL)
      .put("pc_pause_supported", store.pcPauseSupported ?: JSONObject.NULL)
      .put("usage_access", UsageReader.hasAccess(activity))
      .put("notifications", notif)
      .put("microphone", getPermissionState("microphone")?.toString() ?: "prompt")
      .put("queued_usage", store.queuedEvents("usage"))
      .put("queued_notes", store.queuedCount("note"))
      .put("failed_notes", (store.failedDir.listFiles { f -> f.name.endsWith(".json") } ?: emptyArray()).size)
      // 0.15 music
      .put("nudge", store.nudge)
      .put("nudge_time", store.nudgeTime)
      .put("music", store.music)
      .put("music_access", MediaListener.hasAccess(activity))
      .put("pc_music", store.pcMusic ?: JSONObject.NULL)
      .put("queued_songs", store.queuedEvents("media"))
      .apply {
        val status = HealthReader.status(activity)
        val granted = if (store.health && status == "available") HealthReader.granted(activity) else emptySet()
        put("health_status", status)
        put("health", store.health)
        put("health_access", HealthReader.SLEEP in granted || HealthReader.STEPS in granted)
        put("health_background", HealthReader.BACKGROUND in granted)
        put("pc_health", store.pcHealth ?: JSONObject.NULL)
      }
      .put("last_sync_utc", if (store.lastSyncMs > 0) Sync.isoUtc(store.lastSyncMs) else JSONObject.NULL)
      .put("last_error", store.lastError ?: JSONObject.NULL)
      // the encrypted Google Drive relay (RELAY.md): route, sign-in, what waits
      .put("relay", Relay.state(store))
      .put("recording", Recording.recording)
      .put("day_start", store.dayStart)
      // quick ways in
      .put("feedback", store.feedback)
      .put("share_target", store.shareTarget)
      .put("debug", BuildConfig.DEBUG)
      .put("version", BuildConfig.VERSION_NAME)
  }

  @Command
  fun state(invoke: Invoke) = work(invoke, local) { state() }

  private fun needsLocalNetwork(): Boolean =
    Build.VERSION.SDK_INT >= 37 && getPermissionState("localNetwork") != PermissionState.GRANTED

  /** `{code, device_name?}`: pair with the PC in the code (pins its certificate). */
  @Command
  fun pair(invoke: Invoke) {
    if (needsLocalNetwork()) requestPermissionForAlias("localNetwork", invoke, "localNetworkAnswered") else doPair(invoke)
  }

  @PermissionCallback
  fun localNetworkAnswered(invoke: Invoke) {
    if (needsLocalNetwork()) invoke.reject(I18n.msg("local_network"))
    else doPair(invoke)
  }

  private fun doPair(invoke: Invoke) = work(invoke) {
    val args = invoke.getArgs()
    val code = PairingCode.parse(args.optString("code", ""))
    args.optString("device_name", "").takeIf { it.isNotBlank() }?.let { store.deviceName = it }
    val host = Reach.pick(code.hosts, code.port)
    val client = PinnedClient(host, code.port, code.pin)
    val body = JSONObject().put("secret", code.secret).put("device_id", store.deviceId)
      .put("device_name", store.deviceName).put("app_version", BuildConfig.VERSION_NAME)
    val r = client.call("POST", "/v1/pair", null, body)
    store.savePairing(host, code.port, code.pin, r.getString("token"), r.optString("pc_name", code.pcName), r.optString("pc_id", code.pcId))
    store.setHosts(host, code.hosts)
    Sync.schedule(activity)
    state()
  }

  /** Camera opens only here, to read the pairing QR code. -> `{code}` */
  @Command
  fun scan(invoke: Invoke) {
    activity.runOnUiThread {
      val intent = IntentIntegrator(activity)
        .setDesiredBarcodeFormats(IntentIntegrator.QR_CODE)
        .setPrompt(I18n.text(store, "scan_prompt", "Point at the QR code in PipeStory on your PC (Settings → Phone companion)"))
        .setBeepEnabled(false)
        .setOrientationLocked(false)
        .createScanIntent()
      startActivityForResult(invoke, intent, "scanned")
    }
  }

  @ActivityCallback
  fun scanned(invoke: Invoke, result: ActivityResult) {
    val text = IntentIntegrator.parseActivityResult(result.resultCode, result.data)?.contents
    if (text.isNullOrBlank()) invoke.reject(I18n.msg("scan_cancelled")) else invoke.resolve(JSObject().put("code", text))
  }

  @Command
  fun unpair(invoke: Invoke) = work(invoke) {
    val (h, p, pin, tok) = listOf(store.host, store.port.toString(), store.pin, store.token)
    if (h != null && pin != null && tok != null) {
      runCatching { PinnedClient(h, p!!.toInt(), pin).call("POST", "/v1/unpair", tok, JSONObject(), timeoutMs = 4000) }
    }
    store.forgetPairing()
    Sync.unschedule(activity)
    state()
  }

  // ----------------------------------------------------------------- relay --
  // RELAY.md §8: the phone signs into the PC's Google account itself, for drive.appdata only.

  /** Connect Google Drive: Google's consent screen the first time, then nothing. -> state */
  @Command
  fun relayConnect(invoke: Invoke) = bg.execute {
    try {
      require(Relay.configured(store)) { I18n.msg("relay_not_set") }
      val r = GoogleAuth.authorize(activity, Relay.account(store))
      if (r.hasResolution() && r.pendingIntent != null) {
        activity.runOnUiThread {
          startActivityForResult(invoke, android.content.Intent(activity, ConsentActivity::class.java).putExtra(ConsentActivity.EXTRA, r.pendingIntent), "relayConsented")
        }
      } else {
        Relay.setSignedIn(store, !r.accessToken.isNullOrEmpty())
        Sync.schedule(activity) // 15 minutes on any network from now on
        Sync.kick(activity)
        invoke.resolve(JSObject(state().toString()))
      }
    } catch (e: RelayException) {
      invoke.reject(e.plain)
    } catch (e: Exception) {
      invoke.reject(e.message)
    }
  }

  @ActivityCallback
  fun relayConsented(invoke: Invoke, result: ActivityResult) = work(invoke) {
    if (result.resultCode != Activity.RESULT_OK) throw IllegalArgumentException(I18n.msg("relay_cancelled"))
    // the screen said yes: the token now comes without one
    val ok = try { GoogleAuth.token(activity, Relay.account(store)); true } catch (e: RelayException) {
      if (e.kind != RelayException.Kind.SIGN_IN) throw IllegalArgumentException(e.plain)
      false
    }
    Relay.setSignedIn(store, ok)
    Sync.schedule(activity)
    if (ok) Sync.kick(activity)
    state()
  }

  /** Stop using the relay on this phone (the PC's relay and the Drive content stay). */
  @Command
  fun relayDisconnect(invoke: Invoke) = work(invoke) {
    Relay.setSignedIn(store, false)
    Sync.schedule(activity) // back to the home-Wi-Fi schedule
    state()
  }

  @Command
  fun syncNow(invoke: Invoke) = work(invoke) { JSONObject().put("result", Sync.run(activity, force = true)).put("state", state()) }

  /** `{refresh?}` -> `{episodes: [...], error?}` from the PC, else the cache. */
  @Command
  fun episodes(invoke: Invoke) = work(invoke, if (invoke.getArgs().optBoolean("refresh", false)) bg else ui) {
    val out = JSONObject()
    if (invoke.getArgs().optBoolean("refresh", false) && store.paired) {
      Sync.run(activity, force = true).optString("error", "").takeIf { it.isNotEmpty() }?.let { out.put("error", it) }
    }
    val f = File(store.episodesDir, "index.json")
    out.put("episodes", if (f.exists()) JSONObject(f.readText()).optJSONArray("episodes") ?: JSONArray() else JSONArray())
  }

  @Command
  fun episode(invoke: Invoke) = work(invoke, ui) {
    val date = invoke.getArgs().optString("date", "")  // an episode id: the day, or the day and -pN (0.17)
    require(Regex("^\\d{4}-\\d{2}-\\d{2}(-p[2-9])?$").matches(date)) { "bad date" }
    val f = File(store.episodesDir, "$date.json")
    if (!f.exists() && store.paired) {
      f.writeText((uiClient() ?: throw IllegalArgumentException(I18n.msg("episode_missing"))).call("GET", "/v1/episodes/$date", store.token).toString())
    }
    require(f.exists()) { I18n.msg("episode_missing") }
    JSONObject(f.readText())
  }

  /** 0.16.1: `{date}` -> `{max, photos}` the owner's own pictures of that day. */
  @Command
  fun photos(invoke: Invoke) = work(invoke, ui) {
    val date = invoke.getArgs().optString("date", "")
    Photos.list(store, uiClient(), date)
  }

  /**
   * 0.16.1: `{date, kind: shot|mine, file, thumb?, inline?}` -> `{path}` the picture as a file on the phone
   * (the app turns it into a file URL; fetched from the PC once). `thumb`: the small copy, for lists and
   * the reader. `inline`: `{src}` a data URL instead (the fallback when the file URL does not load).
   */
  @Command
  fun photo(invoke: Invoke) = work(invoke, ui) {
    val a = invoke.getArgs()
    val client = uiClient()
    val date = a.optString("date", "")
    val kind = a.optString("kind", "")
    val file = a.optString("file", "")
    val thumb = a.optBoolean("thumb", false)
    if (a.optBoolean("inline", false)) JSONObject().put("src", Photos.read(store, client, date, kind, file, thumb))
    else JSONObject().put("path", Photos.file(store, client, date, kind, file, thumb).absolutePath)
  }

  /** 0.21.1: `{date}` -> `{date, notes}` the day's notes (scrubbed text, read-only). */
  @Command
  fun notes(invoke: Invoke) = work(invoke, ui) {
    val date = invoke.getArgs().optString("date", "")
    Notes.list(store, uiClient(), date)
  }

  /** 0.21.1: `{date, stem}` -> `{note_id, words, language}` the timed words of a voice note. */
  @Command
  fun noteWords(invoke: Invoke) = work(invoke, ui) {
    val a = invoke.getArgs()
    val client = uiClient()
    Notes.words(store, client, a.optString("date", ""), a.optString("stem", ""))
  }

  /** 0.21.1: `{date, file, inline?}` -> `{mime, path}` a voice note's audio as a file (`inline`: `{mime, data}` base64). */
  @Command
  fun noteAudio(invoke: Invoke) = work(invoke, ui) {
    val a = invoke.getArgs()
    val client = uiClient()
    Notes.audio(store, client, a.optString("date", ""), a.optString("file", ""), a.optBoolean("inline", false))
  }

  /** 0.24 to-dos: the stored list with waiting ticks applied (`refresh` asks the PC first); `{todos, pending, synced_ms}`. */
  @Command
  fun todos(invoke: Invoke) = work(invoke, if (invoke.getArgs().optBoolean("refresh", false)) bg else ui) {
    var err: String? = null
    if (invoke.getArgs().optBoolean("refresh", false) && store.paired) {
      Sync.run(activity, force = true).optString("error", "").takeIf { it.isNotEmpty() }?.let { err = it }
    }
    Todos.read(store).also { r -> err?.let { r.put("error", it) } }
  }

  /** 0.24 `{id, done}`: tick on the phone at once; the PC hears it on the next sync. */
  @Command
  fun todoTick(invoke: Invoke) = work(invoke, local) {
    val a = invoke.getArgs()
    Todos.tick(store, a.optString("id", ""), a.optBoolean("done", true))
  }

  /** F2/I1 `{date}`: this episode day's bet and rating as the phone has them (works offline). */
  @Command
  fun feedback(invoke: Invoke) = work(invoke, ui) { Bets.read(store, invoke.getArgs().optString("date", "")) }

  /** F2 `{date, side}` (agree / disagree / none): shown at once, the PC hears it on the next sync. */
  @Command
  fun betSide(invoke: Invoke) = work(invoke, local) {
    val a = invoke.getArgs()
    Bets.tapSide(store, a.optString("date", ""), a.optString("side", ""))
  }

  /** I1 `{date, rating, reasons}` (yes / so / no / none): shown at once, the PC hears it on the next sync. */
  @Command
  fun rateEpisode(invoke: Invoke) = work(invoke, local) {
    val a = invoke.getArgs()
    val r = a.optJSONArray("reasons")
    Bets.tapRating(store, a.optString("date", ""), a.optString("rating", ""), (0 until (r?.length() ?: 0)).map { r!!.optString(it) })
  }

  /** M7: `{date, modes: {data, portfolio, learner, balance}}` built on the PC (read-only here). */
  @Command
  fun modes(invoke: Invoke) = work(invoke, ui) {
    val date = invoke.getArgs().optString("date", "")
    require(Regex("^\\d{4}-\\d{2}-\\d{2}$").matches(date)) { "bad date" }
    val f = File(store.episodesDir, "$date.modes.json")
    // a sync keeps the cache fresh; only a day never fetched asks the PC now
    if (!f.exists()) uiClient()?.let { Sync.refreshModes(store, it, date) }
    if (f.exists()) JSONObject(f.readText()) else JSONObject().put("date", date).put("modes", JSONObject())
  }

  /**
   * 0.13 Stats: `{refresh?}` -> `{index, synced_ms, error?}`: the PC's list of pages from the cache
   * (null = none yet / an older PC), after asking the PC when `refresh` is set and it can be reached.
   */
  @Command
  fun statsIndex(invoke: Invoke) = work(invoke, if (invoke.getArgs().optBoolean("refresh", false)) bg else ui) {
    val out = JSONObject()
    if (invoke.getArgs().optBoolean("refresh", false) && store.paired) {
      try {
        StatsSync.refresh(store, PinnedClient(PcState.pick(store, force = true), store.port, store.pin!!))
      } catch (e: SyncException) {
        out.put("error", e.message)
      }
    }
    val idx = StatsSync.readIndex(store)
    out.put("index", idx ?: JSONObject.NULL).put("synced_ms", idx?.optLong("synced_ms", 0L) ?: 0L)
  }

  /** `{key}` (`day.2026-11-29`) -> that page, from the cache. */
  @Command
  fun statsPage(invoke: Invoke) = work(invoke, ui) { StatsSync.page(store, invoke.getArgs().optString("key", "")) }

  /** `{apps, names, sites}` -> `{apps, names, sites}` of data: URIs (cache first, then the PC). */
  @Command
  fun statsIcons(invoke: Invoke) = work(invoke, ui) {
    val a = invoke.getArgs()
    StatsSync.icons(store, JSONObject().put("apps", a.optJSONArray("apps") ?: JSONArray()).put("names", a.optJSONArray("names") ?: JSONArray()).put("sites", a.optJSONArray("sites") ?: JSONArray()), client = uiClient())
  }

  /** Usage Access is a special permission: the system settings page, not a dialog. */
  @Command
  fun openUsageAccess(invoke: Invoke) {
    activity.runOnUiThread {
      val i = Intent(Settings.ACTION_USAGE_ACCESS_SETTINGS)
      if (Build.VERSION.SDK_INT >= 29) i.data = Uri.parse("package:${activity.packageName}")
      try {
        activity.startActivity(i)
      } catch (e: Exception) {
        activity.startActivity(Intent(Settings.ACTION_USAGE_ACCESS_SETTINGS))
      }
      invoke.resolve(JSObject().put("opened", true))
    }
  }

  /** Before 0.16: the phone's own switch (on = until resumed). */
  @Command
  fun setPaused(invoke: Invoke) = work(invoke) {
    Sync.setPause(store, "phone", invoke.getArgs().optBoolean("paused", false), null)
    MediaListener.refresh() // a song playing right now ends at the pause
    state()
  }

  /** 0.16: `{scope: both|pc|phone, pause, minutes?}` (no minutes = until resumed). The PC hears it right away if it can be reached. */
  @Command
  fun setPause(invoke: Invoke) = work(invoke) {
    val a = invoke.getArgs()
    val scope = a.optString("scope", "both").ifBlank { "both" }
    val minutes = if (a.has("minutes") && !a.isNull("minutes")) a.optInt("minutes") else null
    Sync.setPause(store, scope, a.optBoolean("pause", true), minutes)
    MediaListener.refresh()
    if (store.paired) {
      // the PC is not on this network: the pause goes out through the relay soon
      if (Sync.pauseNow(activity).has("error") && Relay.usable(store)) Sync.kick(activity)
    }
    state()
  }

  /** 0.16: on app open, what the PC says about pause (fast; the full sync stays in the background). */
  @Command
  fun pauseRefresh(invoke: Invoke) = work(invoke) {
    PcState.reset() // app opened or came back: ask again now, whatever the backoff said
    if (store.paired) Sync.pauseNow(activity, force = true)
    MediaListener.refresh()
    state()
  }

  /** 0.15 music: `{on}`. Off drops songs not sent yet; on asks Android to start the listener. */
  @Command
  fun setMusic(invoke: Invoke) = work(invoke) {
    val on = invoke.getArgs().optBoolean("on", false)
    store.music = on
    if (on) MediaListener.rebind(activity) else {
      MediaListener.refresh()
      store.queued("media").forEach { it.delete() }
    }
    state()
  }

  /** Sleep and steps: `{on}`. On asks for the read permissions; off drops what was not sent. */
  @Command
  fun setHealth(invoke: Invoke) {
    val on = invoke.getArgs().optBoolean("on", false) && HealthReader.status(activity) == "available"
    store.health = on
    if (on) return askHealth(invoke)
    work(invoke) {
      store.queued("health").forEach { it.delete() }
      store.healthSent = emptyMap()
      state()
    }
  }

  @Command
  fun askHealth(invoke: Invoke) {
    if (Build.VERSION.SDK_INT >= 34) return requestPermissionForAlias("health", invoke, "healthAnswered")
    activity.runOnUiThread {
      try {
        val intent = PermissionController.createRequestPermissionResultContract()
          .createIntent(activity, setOf(HealthReader.SLEEP, HealthReader.STEPS, HealthReader.BACKGROUND))
        startActivityForResult(invoke, intent, "healthResult")
      } catch (e: Exception) {
        work(invoke, local) { state() }
      }
    }
  }

  // whatever was answered, the state says what is granted now
  @PermissionCallback
  fun healthAnswered(invoke: Invoke) = work(invoke, local) { state() }

  @ActivityCallback
  fun healthResult(invoke: Invoke, result: ActivityResult) = work(invoke, local) { state() }

  /** Health Connect's own settings, for when Android no longer shows the question. */
  @Command
  fun openHealthSettings(invoke: Invoke) {
    activity.runOnUiThread {
      try {
        activity.startActivity(Intent(HealthConnectClient.ACTION_HEALTH_CONNECT_SETTINGS))
      } catch (e: Exception) {
        activity.startActivity(Intent(Settings.ACTION_SETTINGS))
      }
      invoke.resolve(JSObject().put("opened", true))
    }
  }

  /** 0.17 `{on, time}`: the daily reminder. */
  @Command
  fun setNudge(invoke: Invoke) = work(invoke) {
    val a = invoke.getArgs()
    store.nudge = a.optBoolean("on", true)
    val t = a.optString("time", "")
    if (Nudge.parse(t) != null) store.nudgeTime = t.trim().padStart(5, '0')
    Nudge.schedule(activity)
    state()
  }

  /** 0.17 true once after a tap on the daily notification: the UI then opens today's episode. */
  @Command
  fun takeOpen(invoke: Invoke) = work(invoke) {
    val open = Nudge.openRequested
    Nudge.openRequested = false
    JSONObject().put("open", open)
  }

  /** Notification access is a special permission: the system settings page, PipeStory's entry if possible. */
  @Command
  fun openNotificationAccess(invoke: Invoke) {
    activity.runOnUiThread {
      val me = android.content.ComponentName(activity, MediaListener::class.java)
      val detail = if (Build.VERSION.SDK_INT >= 30)
        Intent(Settings.ACTION_NOTIFICATION_LISTENER_DETAIL_SETTINGS).putExtra(Settings.EXTRA_NOTIFICATION_LISTENER_COMPONENT_NAME, me.flattenToString())
      else null
      try {
        activity.startActivity(detail ?: Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS))
      } catch (e: Exception) {
        activity.startActivity(Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS))
      }
      invoke.resolve(JSObject().put("opened", true))
    }
  }

  @Command
  fun setDeviceName(invoke: Invoke) = work(invoke) {
    invoke.getArgs().optString("name", "").trim().takeIf { it.isNotEmpty() }?.let { store.deviceName = it }
    state()
  }

  // ------------------------------------------------------------- recording --

  /** `{story_date}`: starts recording (asks for the microphone first). */
  @Command
  fun recordStart(invoke: Invoke) {
    if (getPermissionState("microphone") != PermissionState.GRANTED) {
      requestPermissionForAlias("microphone", invoke, "micAnswered")
      return
    }
    startRecording(invoke)
  }

  @PermissionCallback
  fun micAnswered(invoke: Invoke) {
    if (getPermissionState("microphone") == PermissionState.GRANTED) startRecording(invoke)
    else invoke.reject(I18n.msg("no_mic"))
  }

  private fun startRecording(invoke: Invoke) = work(invoke, local) {
    val day = invoke.getArgs().optString("story_date", "")
    if (!Recording.recording) Recording.start(activity, store, day.takeIf { Days.valid(it) } ?: Days.storyDay(System.currentTimeMillis(), store.dayStart))
    keepScreenOn(true)
    recStatus()
  }

  /** While a note is recorded the screen stays on (the recording itself also survives the screen going off). */
  private fun keepScreenOn(on: Boolean) {
    activity.runOnUiThread {
      val f = android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON
      if (on) activity.window?.addFlags(f) else activity.window?.clearFlags(f)
    }
  }

  /** `{recording, elapsed_ms, max_ms, saved}`: the real recording time; `saved` = a note the notification or the limit saved (once). */
  private fun recStatus(): JSONObject {
    val saved = Recording.saved
    Recording.saved = null
    if (!Recording.recording) keepScreenOn(false)
    return JSONObject().put("recording", Recording.recording).put("elapsed_ms", Recording.elapsedMs)
      .put("max_ms", NoteRecorder.MAX_SEC * 1000L).put("day", Recording.day ?: JSONObject.NULL).put("saved", saved ?: JSONObject.NULL)
  }

  @Command
  fun recordStatus(invoke: Invoke) = work(invoke, local) { recStatus() }

  /** `{story_date}`: stops and saves at once into the offline queue (nothing waits for the PC). */
  @Command
  fun recordStop(invoke: Invoke) = work(invoke, local) {
    val day = invoke.getArgs().optString("story_date", "")
    require(Days.valid(day)) { I18n.msg("pick_day") }
    keepScreenOn(false)
    // already saved by the notification's Stop or the 10-minute limit: that note is the answer
    val r = Recording.finish(activity, day) ?: Recording.saved?.also { Recording.saved = null } ?: throw IllegalArgumentException(I18n.msg("nothing_recorded"))
    if (store.paired && Relay.usable(store)) Sync.kick(activity) // RELAY.md §9: after a note, any network
    JSONObject().put("seconds", r.optInt("seconds")).put("note_id", r.optString("note_id")).put("state", state())
  }

  /** `{note_id?}`: drop the recording in progress, or a saved note that has not reached the PC yet. */
  @Command
  fun recordCancel(invoke: Invoke) = work(invoke, local) {
    val id = invoke.getArgs().optString("note_id", "")
    if (id.isEmpty()) { Recording.cancel(activity); keepScreenOn(false) }
    else Sync.dropQueuedNote(store, id)
    JSONObject().put("recording", Recording.recording).put("state", state())
  }

  /** `{note_id}`: a note the PC refused goes back into the queue, then a sync. */
  @Command
  fun retryNote(invoke: Invoke) = work(invoke, local) {
    NoteQueue.retry(store.failedDir, store.queueDir, invoke.getArgs().optString("note_id", ""))
    if (store.paired) bg.execute { Sync.run(activity, force = true) }
    JSONObject().put("state", state())
  }

  /** B9: after "Don't allow" Android asks no more: the app's own settings page (Permissions). */
  @Command
  fun openAppSettings(invoke: Invoke) {
    activity.runOnUiThread {
      try {
        activity.startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:${activity.packageName}")))
      } catch (e: Exception) {
        activity.startActivity(Intent(Settings.ACTION_SETTINGS))
      }
      invoke.resolve(JSObject().put("opened", true))
    }
  }

  /** The notes saved on the phone and not yet confirmed by the PC. */
  @Command
  fun pendingNotes(invoke: Invoke) = work(invoke, local) { JSONObject().put("notes", Sync.pendingNotes(store)) }

  /** `{story_date, text}`: a text note, queued, then synced. */
  @Command
  fun saveNote(invoke: Invoke) = work(invoke, local) {
    val a = invoke.getArgs()
    val day = a.optString("story_date", "")
    require(Days.valid(day)) { I18n.msg("pick_day") }
    val t = a.optString("text", "").trim()
    require(t.isNotEmpty()) { I18n.msg("empty_note") }
    val id = Sync.queueNote(store, "text", day, t.take(5000), null, null)
    Feedback.saved(store)
    if (store.paired) bg.execute { Sync.run(activity) }
    JSONObject().put("note_id", id).put("state", state())
  }

  // ------------------------------------------------- quick ways in --

  /**
   * Once after the widget or the Share menu opened the app: `{note: record|text|null, share: {id, kind,
   * text?, preview?}|null}`. The share stays until it is saved or dropped (a second look returns it again).
   */
  @Command
  fun takeLaunch(invoke: Invoke) = work(invoke, local) {
    // a tap on the recording notification opens the Note screen ("open"; nothing starts or stops)
    val note = NoteWidget.requested ?: (if (Recording.openRequested) "open" else null)
    NoteWidget.requested = null
    Recording.openRequested = false
    JSONObject().put("note", note ?: JSONObject.NULL).put("share", Share.peek() ?: JSONObject.NULL)
  }

  /** `{id, story_date, caption}`: the owner confirmed the sheet: queue the shared picture or text, then sync. */
  @Command
  fun shareSave(invoke: Invoke) = work(invoke, local) {
    val a = invoke.getArgs()
    val day = a.optString("story_date", "")
    require(Days.valid(day)) { I18n.msg("pick_day") }
    val id = Share.save(store, a.optString("id", ""), day, a.optString("caption", ""))
    Feedback.saved(store)
    if (store.paired) bg.execute { Sync.run(activity) }
    JSONObject().put("note_id", id).put("state", state())
  }

  /** The owner closed the sheet: nothing shared stays on the phone. */
  @Command
  fun shareDiscard(invoke: Invoke) = work(invoke, local) {
    Share.drop(store)
    JSONObject().put("ok", true)
  }

  /** `{on}`: PipeStory in Android's Share menu (the component is switched on or off; the app keeps running). */
  @Command
  fun setShareTarget(invoke: Invoke) = work(invoke) {
    val on = invoke.getArgs().optBoolean("on", true)
    store.shareTarget = on
    activity.packageManager.setComponentEnabledSetting(
      android.content.ComponentName(activity.packageName, "app.pipestory.companion.ShareAlias"),
      if (on) android.content.pm.PackageManager.COMPONENT_ENABLED_STATE_ENABLED else android.content.pm.PackageManager.COMPONENT_ENABLED_STATE_DISABLED,
      android.content.pm.PackageManager.DONT_KILL_APP,
    )
    state()
  }

  /** `{on}`: the toast and the vibration when a note is saved or uploaded. */
  @Command
  fun setFeedback(invoke: Invoke) = work(invoke) {
    store.feedback = invoke.getArgs().optBoolean("on", true)
    state()
  }

  /** `{text}`: a short message from a screen (pull to refresh with the PC off). */
  @Command
  fun toast(invoke: Invoke) = work(invoke, local) {
    Feedback.toast(invoke.getArgs().optString("text", "").take(120))
    JSONObject().put("ok", true)
  }

  @Command
  fun requestNotifications(invoke: Invoke) {
    if (Build.VERSION.SDK_INT < 33 || getPermissionState("notifications") == PermissionState.GRANTED) {
      invoke.resolve(JSObject().put("notifications", true))
      return
    }
    requestPermissionForAlias("notifications", invoke, "notificationsAnswered")
  }

  @PermissionCallback
  fun notificationsAnswered(invoke: Invoke) {
    invoke.resolve(JSObject().put("notifications", getPermissionState("notifications") == PermissionState.GRANTED))
  }

  /** `{strings: {notify_title, channel, scan_prompt}}`: Android's own text in the UI's language. */
  @Command
  fun setStrings(invoke: Invoke) = work(invoke) {
    val s = invoke.getArgs().optJSONObject("strings") ?: JSONObject()
    val e = store.prefs.edit()
    for (k in listOf("notify_title", "channel", "scan_prompt", "lang", "update_title", "update_body", "update_channel", "nudge_title", "nudge_channel", "tile_on", "tile_paused", "widget_record", "widget_write", "fb_saved", "fb_queued", "fb_uploaded", "rec_channel", "rec_title", "rec_text", "rec_stop", "ready_title")) s.optString(k, "").takeIf { it.isNotBlank() }?.let { e.putString("i18n.$k", it.take(200)) }
    e.apply()
    NoteWidget.refresh(activity)
    JSONObject().put("ok", true)
  }

  // --------------------------------------------------------------- updates --
  // Updater.kt: the GitHub release feed, SHA-256 + signer checks, PackageInstaller.

  @Command
  fun updateState(invoke: Invoke) = work(invoke) { Updater.state(activity, store) }

  /** `{manual}`: Check now (also with automatic checks off); else only when due (app open). */
  @Command
  fun updateCheck(invoke: Invoke) = work(invoke) {
    if (invoke.getArgs().optBoolean("manual", true)) Updater.check(activity, true)
    else Updater.checkIfDue(activity).also { Updater.notifyIfNew(activity) }
  }

  @Command
  fun updateSet(invoke: Invoke) = work(invoke) {
    val a = invoke.getArgs()
    val e = store.prefs.edit()
    if (a.has("auto")) {
      val on = a.optBoolean("auto", true)
      e.putBoolean("upd.auto", on)
      if (on) Updater.schedule(activity) else Updater.unschedule(activity)
    }
    a.optString("channel", "").takeIf { it in Updater.CHANNELS }?.let {
      if (it != Updater.channel(store)) e.remove("upd.available").remove("upd.last_check_ms")
      e.putString("upd.channel", it)
    }
    e.commit()
    Updater.state(activity, store)
  }

  /** Download + verify in the background (the UI polls updateState), then install. */
  @Command
  fun updateDownload(invoke: Invoke) = work(invoke) {
    if (Updater.stage == "downloading" || Updater.stage == "verifying") throw UpdateException("busy")
    Updater.stage = "downloading"
    Thread {
      Updater.download(activity)
      if (Updater.stage == "verified") runCatching { Updater.install(activity) }.onFailure { Updater.stage = "error"; Updater.error = it.message }
    }.start()
    Updater.state(activity, store)
  }

  /** After "Install unknown apps" was allowed: hand the verified APK to Android. */
  @Command
  fun updateInstall(invoke: Invoke) = work(invoke) {
    Updater.install(activity)
    Updater.state(activity, store)
  }

  @Command
  fun updateOpenUnknownSources(invoke: Invoke) {
    activity.runOnUiThread {
      try { Updater.openUnknownSources(activity) } catch (e: Exception) { activity.startActivity(Intent(Settings.ACTION_SETTINGS)) }
      invoke.resolve(JSObject().put("opened", true))
    }
  }

  @Command
  fun updateLater(invoke: Invoke) = work(invoke) {
    val code = invoke.getArgs().optLong("version_code", -1)
    store.prefs.edit().putLong("upd.later_code", code).putLong("upd.later_until", System.currentTimeMillis() + 24 * 3_600_000L).apply()
    Updater.state(activity, store)
  }

  /** Test hook only: a local update feed (CI emulator test). */
  @Command
  fun updateSetFeed(invoke: Invoke) = work(invoke) {
    require(TestHooks.enabled) { "Only in test builds." }
    val url = invoke.getArgs().optString("url", "")
    store.prefs.edit().apply { if (url.isBlank()) remove("upd.feed_override") else putString("upd.feed_override", url) }.commit()
    Updater.stage = "idle"; Updater.error = null
    Updater.state(activity, store)
  }

  /** Test hook only (TestHooks): queue a note body as is (CI: one the PC refuses, to see "could not send"). */
  @Command
  fun testQueueNote(invoke: Invoke) = work(invoke, local) {
    require(TestHooks.enabled) { "Only in test builds." }
    val n = invoke.getArgs().optJSONObject("note") ?: JSONObject()
    store.enqueue("note", "${System.currentTimeMillis()}-${n.optString("note_id", "x")}", n)
    JSONObject().put("state", state())
  }

  /** Test hook only (TestHooks): queue a simulated phone day (CI emulator test). */
  @Command
  fun simulateDay(invoke: Invoke) = work(invoke) {
    require(TestHooks.enabled) { "Only in test builds." }
    val a = invoke.getArgs()
    JSONObject().put("queued", Sync.simulateDay(store, a.getString("date"), a.optInt("offset_min", 0)))
  }
}
