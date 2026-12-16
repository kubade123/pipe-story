package app.pipestory.companion

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import androidx.work.Constraints
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.Worker
import androidx.work.WorkerParameters
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.TimeZone
import java.util.UUID
import java.util.concurrent.TimeUnit

/** One sync: read new phone usage into the queue, upload the queue, refresh episodes. */
object Sync {
  private val lock = Any()
  private const val MAX_BATCH = 2000
  private const val KEEP_FRESH = 3 // newest episodes refetched every sync (a voice may have changed)

  fun isoUtc(ms: Long): String =
    SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss'Z'", Locale.US).apply { timeZone = TimeZone.getTimeZone("UTC") }.format(Date(ms))

  /** Read usage since the last read into the offline queue (nothing is sent here). */
  fun collect(context: Context, store: Store): Int {
    val now = System.currentTimeMillis()
    if (store.paused) {
      store.usageReadMs = now // the paused time is skipped, never read later
      return 0
    }
    if (!UsageReader.hasAccess(context)) return 0
    val (read, next) = UsageReader.read(context, store.usageReadMs, now)
    // 0.16: time inside a pause (also one that ran out since the last read) is cut out
    val wins = store.pauseWindows
    val sessions = read.flatMap { s -> PauseRules.clip(s.start, s.end, wins).map { (a, b) -> s.copy(start = a, end = b) } }
      .filter { it.end - it.start >= 5_000L }
    sessions.chunked(MAX_BATCH).forEach { enqueueSessions(store, it) }
    AppIcons.remember(store, sessions.map { it.pkg }.toSet())
    store.usageReadMs = next
    return sessions.size
  }

  /** Sleep and steps of the last 3 days that are new or changed, into the offline queue. */
  fun collectHealth(context: Context, store: Store): Int {
    if (!store.health || store.paused || HealthReader.status(context) != "available") return 0
    val now = System.currentTimeMillis()
    // Android refuses a background read without its permission: the next open app reads instead
    val read = HealthReader.read(context, HealthRules.windowStart(now), now)
    val (send, sent) = HealthRules.changed(HealthRules.outsidePause(read, store.pauseWindows), store.deviceId, store.healthSent)
    val (sleep, steps) = send.partition { it.type == "sleep" }
    fun json(i: HealthItem) = JSONObject().put("id", i.id(store.deviceId)).put("start_ms", i.start).put("end_ms", i.end)
      .apply { i.count?.let { put("count", it) } }
    val batches = maxOf((sleep.size + 199) / 200, (steps.size + 1999) / 2000)
    for (b in 0 until batches) {
      val batch = UUID.randomUUID().toString()
      store.enqueue("health", "${System.currentTimeMillis()}-$batch", JSONObject().put("batch_id", batch)
        .put("sleep", JSONArray(sleep.drop(b * 200).take(200).map(::json)))
        .put("steps", JSONArray(steps.drop(b * 2000).take(2000).map(::json))))
    }
    store.healthSent = sent
    return send.size
  }

  /**
   * Queued sleep and steps (`health-*.json`). A PC with them off says `health: false`: they are
   * dropped. An older PC answers 404: they stay queued (up to 14 days) until it is updated.
   */
  private fun sendHealth(store: Store, client: PinnedClient): Int {
    var sent = 0
    for (f in store.queued("health")) {
      if (!store.health || HealthRules.expired(f.name, System.currentTimeMillis())) { f.delete(); continue }
      val r = try {
        client.call("POST", "/v1/health", store.token, JSONObject(f.readText()))
      } catch (e: SyncException) {
        if (e.code == 404) return sent
        if (e.code == 400) { f.delete(); continue }
        throw e
      }
      if (!r.optBoolean("health", true)) {
        store.pcHealth = false
        store.healthSent = emptyMap() // turned on later, the last 3 days go again
        store.queued("health").forEach { it.delete() }
        return sent
      }
      store.pcHealth = true
      sent += r.optInt("accepted", 0)
      f.delete()
    }
    return sent
  }

  fun enqueueSessions(store: Store, sessions: List<Session>) {
    if (sessions.isEmpty()) return
    val batch = UUID.randomUUID().toString()
    val events = JSONArray()
    sessions.forEach {
      events.put(JSONObject().put("id", it.id(store.deviceId)).put("package", it.pkg).put("label", it.label ?: JSONObject.NULL)
        .put("start_ms", it.start).put("end_ms", it.end))
    }
    store.enqueue("usage", "${System.currentTimeMillis()}-$batch", JSONObject().put("batch_id", batch).put("events", events))
  }

  /**
   * `force`: the owner asked (Sync, pull to refresh): probe now even if the PC was found down a moment ago.
   * The lock covers the sync itself only. The photos and audio kept for offline come after it (a
   * background pass, [Prefetch]), so Refresh, Pause and Sync never wait behind a first sync's downloads.
   * `inlinePrefetch`: WorkManager's own thread does that pass itself (the process may end after it).
   */
  fun run(context: Context, force: Boolean = false, inlinePrefetch: Boolean = false): JSONObject {
    val jobs = mutableListOf<PrefetchJob>()
    val out = runLocked(context, force, jobs)
    if (jobs.isNotEmpty()) { if (inlinePrefetch) Prefetch.run(context, jobs) else Prefetch.start(context, jobs) }
    return out
  }

  private fun runLocked(context: Context, force: Boolean, jobs: MutableList<PrefetchJob>): JSONObject = synchronized(lock) {
    val store = Store(context)
    val out = JSONObject()
    if (!store.paired) return out.put("error", I18n.msg("not_paired"))
    // phone usage goes into the queue even when the PC cannot be reached
    try { out.put("read_sessions", collect(context, store)) } catch (e: Exception) { }
    try { collectHealth(context, store) } catch (e: Exception) { }
    val client: PinnedClient
    try {
      // the address that answers (the PC may have moved between its adapters' addresses)
      val host = PcState.pick(store, force)
      if (host != store.host) store.setHosts(host, store.hosts)
      client = PinnedClient(host, store.port, store.pin!!)
    } catch (e: SyncException) {
      // RELAY.md: the PC is not on this network; the encrypted relay in the owner's Google Drive instead
      if (Relay.usable(store)) {
        dropPaused(store)
        Relay.cycle(context, store, out)
        store.recount("usage"); store.recount("media")
        return out
      }
      store.lastError = e.message
      return out.put("error", e.message).put("unreachable", true)
    }
    try {
      // 0.16 pause first: what the PC changed applies before anything is sent
      pauseSync(store, client)
      dropPaused(store)
      var sent = 0
      for (f in store.queued("usage")) {
        val r = client.call("POST", "/v1/usage", store.token, JSONObject(f.readText()))
        sent += r.optInt("accepted", 0)
        f.delete()
      }
      val songs = sendMedia(store, client)
      // never fails the sync
      try { out.put("sent_health", sendHealth(store, client)) } catch (e: SyncException) { if (e.code == 401) throw e }
      // a note the PC refuses (400/413) or whose audio is gone moves to failed/ and never blocks the rest
      val notes = NoteQueue.send(store.queued("note"), store.failedDir) { n ->
        client.call("POST", "/v1/notes", store.token, n, timeoutMs = 60000)
      }.sent
      // U6: the PC's day start ("04:00" unless changed there), for the phone's default note day
      try { client.call("GET", "/v1/status", store.token).optString("day_start", "").takeIf { it.isNotEmpty() }?.let { store.dayStart = it } } catch (e: SyncException) { if (e.code == 401) throw e }
      if (notes > 0) Feedback.uploaded(store, notes)
      // 0.10: app icons for the PC's lists; an icon that fails never fails the sync
      val icons = try { AppIcons.sync(context, store, client) } catch (e: SyncException) {
        if (e.code == 401) throw e
        0
      } catch (e: Exception) { 0 }
      // 0.24 to-dos: queued ticks go out, the PC's list comes back; never fails the sync (an older PC has none)
      try { Todos.sync(store, client) } catch (e: SyncException) { if (e.code == 401) throw e } catch (e: Exception) { }
      // F2/I1 bet sides and ratings: queued taps go out, the PC's answer comes back; never fails the sync
      try { Bets.sync(store, client) } catch (e: SyncException) { if (e.code == 401) throw e } catch (e: Exception) { }
      // the relay key (RELAY.md §2.2): only ever over this paired connection; never fails the sync
      val relayWas = Relay.usable(store)
      try { Relay.refreshFromPc(store, client) } catch (e: SyncException) { if (e.code == 401) throw e } catch (e: Exception) { }
      if (Relay.usable(store) != relayWas) storeContext?.let { schedule(it) }
      Relay.route(store, "lan")
      val fresh = refreshEpisodes(store, client, jobs)
      // 0.13 Stats pages of the PC; never fails the sync (an older PC has none)
      try { StatsSync.refresh(store, client) } catch (e: SyncException) { if (e.code == 401) throw e } catch (e: Exception) { }
      PcState.markUp(client.host)
      store.lastSyncMs = System.currentTimeMillis()
      store.lastError = null
      out.put("sent_sessions", sent).put("sent_notes", notes).put("sent_icons", icons).put("sent_songs", songs).put("episodes", fresh)
    } catch (e: SyncException) {
      if (e.code == 0) PcState.markDown() // a failed connection; -1 = PcState already knew
      if (e.code == 401) {
        store.forgetPairing()
        store.lastError = I18n.msg("unpaired_on_pc")
      } else store.lastError = e.message
      out.put("error", store.lastError)
    } catch (e: Exception) {
      store.lastError = I18n.msg("sync_failed", "error" to e.message)
      out.put("error", store.lastError)
    }
    store.recount("usage"); store.recount("media") // the files this sync sent are gone: the counters start over from what is left
    out
  }

  // ------------------------------------------------------------------ pause --

  /**
   * 0.16: pause or resume from the phone. `scope` both / pc / phone. The phone's side
   * applies here at once; the PC hears it on the next sync (queued, so it also works
   * while the PC is off).
   */
  fun setPause(store: Store, scope: String, pause: Boolean, minutes: Int?): Long {
    val now = System.currentTimeMillis()
    val until = PauseRules.untilFor(minutes, now)
    val body = PauseRules.command(scope, pause, until, now)
    if (scope != "pc") {
      if (pause) store.pausePhone(now, until) else store.resumePhone()
    }
    if (store.paired) store.enqueue("pause", "$now-${UUID.randomUUID()}", body)
    return until
  }

  /**
   * Send queued pause changes, then read the PC's pause (`GET /v1/pause`). A PC before
   * 0.16 answers 404: the changes are dropped (the phone's own side already applied) and
   * nothing else changes.
   */
  fun pauseSync(store: Store, client: PinnedClient) {
    try {
      for (f in store.queued("pause")) {
        val r = try {
          client.call("POST", "/v1/pause", store.token, JSONObject(f.readText()))
        } catch (e: SyncException) {
          if (e.code == 400) { f.delete(); continue } else throw e
        }
        f.delete()
        adopt(store, r)
      }
      adopt(store, client.call("GET", "/v1/pause", store.token))
      store.pcPauseSupported = true
    } catch (e: SyncException) {
      if (e.code != 404) throw e
      store.pcPauseSupported = false
      store.pcPause = null
      store.queued("pause").forEach { it.delete() }
    }
  }

  /** The PC's pause answer (LAN `GET /v1/pause`, or the relay's published `pause`). */
  fun adopt(store: Store, r: JSONObject) {
    store.pcPause = r.optJSONObject("pc")
    val phone = r.optJSONObject("phone") ?: return
    when (val a = PauseRules.adopt(phone, store.pauseSeenMs, System.currentTimeMillis())) {
      is PauseRules.Adopt.Pause -> { store.pausePhone(a.from, a.until); MediaListener.refresh() }
      PauseRules.Adopt.Resume -> store.resumePhone()
      PauseRules.Adopt.Keep -> {}
    }
    store.pauseSeenMs = maxOf(store.pauseSeenMs, phone.optLong("updated_ms", 0L))
  }

  /** App open / a pause change: only the pause, quickly (no usage, notes or episodes). */
  fun pauseNow(context: Context, force: Boolean = false): JSONObject = synchronized(lock) {
    val store = Store(context)
    val out = JSONObject()
    if (!store.paired) return out
    try {
      val client = PinnedClient(PcState.pick(store, force), store.port, store.pin!!)
      pauseSync(store, client)
      dropPaused(store)
      store.recount("usage"); store.recount("media")
    } catch (e: SyncException) {
      if (e.code == 0) PcState.markDown() // a failed connection; -1 = PcState already knew
      if (e.code == 401) { store.forgetPairing(); store.lastError = I18n.msg("unpaired_on_pc") }
      out.put("error", e.message)
    } catch (e: Exception) {
      out.put("error", e.message)
    }
    out
  }

  /** Queued usage and songs from inside a pause the phone learned of later are dropped. */
  fun dropPaused(store: Store) {
    val wins = store.pauseWindows
    if (wins.isEmpty()) return
    for (f in store.queued("health")) {
      val body = runCatching { JSONObject(f.readText()) }.getOrNull() ?: continue
      var cut = false
      for (key in listOf("sleep", "steps")) {
        val items = body.optJSONArray(key) ?: continue
        val keep = JSONArray()
        for (i in 0 until items.length()) {
          val o = items.getJSONObject(i)
          if (!PauseRules.overlaps(o.optLong("start_ms"), o.optLong("end_ms"), wins)) keep.put(o)
        }
        if (keep.length() != items.length()) { body.put(key, keep); cut = true }
      }
      if (cut) f.writeText(body.toString())
    }
    for ((kind, key) in listOf("usage" to "events", "media" to "tracks")) {
      for (f in store.queued(kind)) {
        val body = runCatching { JSONObject(f.readText()) }.getOrNull() ?: continue
        val items = body.optJSONArray(key) ?: continue
        val keep = JSONArray()
        for (i in 0 until items.length()) {
          val o = items.getJSONObject(i)
          val (s, e) = o.optLong("start_ms") to o.optLong("end_ms")
          if (kind == "media") { if (!PauseRules.overlaps(s, e, wins)) keep.put(o); continue }
          PauseRules.clip(s, e, wins).filter { it.second - it.first >= 5_000L }.forEach { (a, b) ->
            keep.put(JSONObject(o.toString()).put("start_ms", a).put("end_ms", b).put("id", if (a == s) o.optString("id") else "${o.optString("id")}-$a".take(64)))
          }
        }
        if (keep.length() != items.length() || (0 until keep.length()).any { keep.getJSONObject(it).optLong("start_ms") != items.getJSONObject(it).optLong("start_ms") }) {
          if (keep.length() == 0) f.delete() else f.writeText(body.put(key, keep).toString())
        }
      }
    }
  }

  /**
   * 0.15 music: the queued songs (`media-*.json`). A PC from before 0.15 answers 404 and
   * a PC with "Music on your phone" off says `music: false`: then the songs are dropped
   * (the PC would not use them) and everything else syncs as before.
   */
  private fun sendMedia(store: Store, client: PinnedClient): Int {
    var sent = 0
    val files = store.queued("media")
    if (!store.music) {
      files.forEach { it.delete() } // turned off: nothing collected earlier leaves the phone
      return 0
    }
    for (f in files) {
      val (code, body) = try {
        200 to client.call("POST", "/v1/media", store.token, JSONObject(f.readText()))
      } catch (e: SyncException) {
        if (e.code == 404 || e.code == 401) e.code to null else throw e
      }
      when (MediaSync.outcome(code, body?.let { if (it.has("music")) it.optBoolean("music") else null })) {
        MediaOutcome.SENT -> { sent += body?.optInt("accepted", 0) ?: 0; store.pcMusic = true; f.delete() }
        MediaOutcome.PC_OFF -> { store.pcMusic = false; store.queued("media").forEach { it.delete() }; return sent }
        MediaOutcome.OLD_PC -> { store.pcMusic = null; store.queued("media").forEach { it.delete() }; return sent }
        MediaOutcome.RETRY -> throw SyncException(I18n.msg("pc_answered", "code" to code), code)
      }
    }
    return sent
  }

  private fun refreshEpisodes(store: Store, client: PinnedClient, jobs: MutableList<PrefetchJob>): Int {
    val list = client.call("GET", "/v1/episodes", store.token).optJSONArray("episodes") ?: JSONArray()
    var n = 0
    val cutoff = Offline.cutoff(System.currentTimeMillis())
    val names = linkedSetOf<String>()
    for (i in 0 until list.length()) {
      val entry = list.getJSONObject(i)
      val date = entry.optString("story_date")
      // 0.17: a day can have several episodes; `id` is the day, plus `-pN` for the later ones (an older PC sends none)
      val id = entry.optString("id", date).ifEmpty { date }
      if (!Regex("^\\d{4}-\\d{2}-\\d{2}$").matches(date) || !Regex("^\\d{4}-\\d{2}-\\d{2}(-p[2-9])?$").matches(id)) continue
      val f = File(store.episodesDir, "$id.json")
      val m = File(store.episodesDir, "$date.modes.json")
      val fresh = i < KEEP_FRESH
      if (!(f.exists() && m.exists()) || fresh) {
        f.writeText(client.call("GET", "/v1/episodes/$id", store.token).toString())
        refreshModes(store, client, date)
        n++
      }
      // 0.21.2 offline: the last 60 days keep their photos, notes and voice-note audio on the phone
      if (date >= cutoff) {
        val ep = runCatching { JSONObject(f.readText()) }.getOrNull() ?: continue
        jobs.add(PrefetchJob(id, date, fresh)) // pictures and audio: after the lock (Prefetch)
        StatsSync.photoNames(ep, names)
      }
    }
    // the list last: a sync that stops half way leaves the stored list (and its episodes) as they were
    File(store.episodesDir, "index.json").writeText(JSONObject().put("episodes", list).toString())
    StatsSync.warmIcons(store, client, emptySet(), names, emptySet())
    Offline.trim(store)
    val newest = if (list.length() > 0) list.getJSONObject(0) else null
    if (newest != null && store.newestEpisode != null && newestId(newest) != store.newestEpisode) notifyEpisode(store, newest)
    store.newestEpisode = newest?.let { newestId(it) }
    return n
  }

  private fun newestId(e: JSONObject): String = e.optString("id", e.optString("story_date")).ifEmpty { e.optString("story_date") }

  /** M7: the mode pages the PC built for a day (an older PC without them: kept as none). */
  fun refreshModes(store: Store, client: PinnedClient, date: String) {
    try {
      File(store.episodesDir, "$date.modes.json").writeText(client.call("GET", "/v1/episodes/$date/modes", store.token).toString())
    } catch (e: Exception) {
      // the PC's app is older than M7, or the page is not there: the phone shows the story only
    }
  }

  /** "Episode N is ready", only if the user allowed notifications. */
  private fun notifyEpisode(store: Store, ep: JSONObject) {
    val ctx = storeContext ?: return
    if (Build.VERSION.SDK_INT >= 33 && ContextCompat.checkSelfPermission(ctx, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) return
    val nm = ctx.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
    if (Build.VERSION.SDK_INT >= 26) nm.createNotificationChannel(NotificationChannel("episodes", I18n.text(store, "channel", "New episodes"), NotificationManager.IMPORTANCE_DEFAULT))
    val open = PendingIntent.getActivity(ctx, 0, Intent(ctx, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
    val n = NotificationCompat.Builder(ctx, "episodes")
      .setSmallIcon(android.R.drawable.ic_menu_agenda)
      .setContentTitle(I18n.text(store, "notify_title", "Episode {n} is ready", "n" to ep.optInt("episode_no")))
      .setContentText(ep.optString("title"))
      .setContentIntent(open).setAutoCancel(true).build()
    nm.notify(1, n)
  }

  /**
   * Relay `ready` marker: "Episode 15 Des udah jadi: <title>" (the UI's language), once per episode. The
   * LAN path's own notice ([notifyEpisode]) then stays quiet for the same episode.
   */
  fun notifyReady(ctx: Context, store: Store, ready: JSONObject) {
    val id = ready.optString("episode_id", ready.optString("date"))
    if (id.isEmpty() || id == store.newestEpisode) return
    store.newestEpisode = id
    if (Build.VERSION.SDK_INT >= 33 && ContextCompat.checkSelfPermission(ctx, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) return
    val nm = ctx.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
    if (Build.VERSION.SDK_INT >= 26) nm.createNotificationChannel(NotificationChannel("episodes", I18n.text(store, "channel", "New episodes"), NotificationManager.IMPORTANCE_DEFAULT))
    val open = PendingIntent.getActivity(ctx, 0, Intent(ctx, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
    val title = ready.optString("title").take(120)
    val n = NotificationCompat.Builder(ctx, "episodes")
      .setSmallIcon(android.R.drawable.ic_menu_agenda)
      .setContentTitle(I18n.text(store, "ready_title", "Episode {day} is ready: {title}", "day" to dayLabel(store, ready.optString("date")), "title" to title))
      .setStyle(NotificationCompat.BigTextStyle().bigText(title))
      .setContentIntent(open).setAutoCancel(true).build()
    nm.notify(1, n)
  }

  /** "15 Des" / "15 Dec" in the UI's language (the date as is if it is not one). */
  fun dayLabel(store: Store, date: String): String = try {
    val lang = store.prefs.getString("i18n.lang", null) ?: "en"
    val d = SimpleDateFormat("yyyy-MM-dd", Locale.US).parse(date)!!
    SimpleDateFormat("d MMM", Locale(lang)).format(d)
  } catch (e: Exception) { date }

  @Volatile var storeContext: Context? = null

  /**
   * LAN only: every 30 minutes on Wi-Fi with the battery not low (as before). With the relay set up:
   * every 15 minutes on any network (still battery not low), since the relay works away from home.
   */
  fun schedule(context: Context) {
    // only once Google is connected on this phone: otherwise the relay cannot run, and a 15-minute
    // job on any network would only find the PC away again and again
    val relay = Relay.usable(Store(context))
    val c = Constraints.Builder().setRequiredNetworkType(if (relay) NetworkType.CONNECTED else NetworkType.UNMETERED).setRequiresBatteryNotLow(true).build()
    val req = PeriodicWorkRequestBuilder<SyncWorker>(if (relay) 15L else 30L, TimeUnit.MINUTES).setConstraints(c).build()
    WorkManager.getInstance(context).enqueueUniquePeriodicWork("pipestory-sync", ExistingPeriodicWorkPolicy.UPDATE, req)
    scheduleUsage(context)
  }

  /** One sync soon, whenever there is a network (app open, a note just saved, a pause): WorkManager, never a wakelock. */
  fun kick(context: Context) {
    val c = Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()
    val req = androidx.work.OneTimeWorkRequestBuilder<SyncWorker>().setConstraints(c).build()
    WorkManager.getInstance(context).enqueueUniqueWork("pipestory-sync-once", androidx.work.ExistingWorkPolicy.KEEP, req)
  }

  fun unschedule(context: Context) {
    WorkManager.getInstance(context).cancelUniqueWork("pipestory-sync")
    WorkManager.getInstance(context).cancelUniqueWork("pipestory-sync-once")
    WorkManager.getInstance(context).cancelUniqueWork("pipestory-usage")
  }

  /**
   * B10: reading phone usage is local, so it runs in its own job with no network or battery
   * condition: days away from Wi-Fi never lose usage (UsageReader reads at most 7 days back).
   */
  fun scheduleUsage(context: Context) {
    val req = PeriodicWorkRequestBuilder<UsageWorker>(6, TimeUnit.HOURS).build()
    WorkManager.getInstance(context).enqueueUniquePeriodicWork("pipestory-usage", ExistingPeriodicWorkPolicy.KEEP, req)
  }

  /** Usage into the queue only (no network), under the sync lock. */
  fun collectOnly(context: Context): Int = synchronized(lock) {
    val store = Store(context)
    if (store.paired) try { collectHealth(context, store) } catch (e: Exception) { }
    if (!store.paired) 0 else collect(context, store)
  }

  // ------------------------------------------------------------------ notes --

  /**
   * Saves a note in the offline queue. The audio is renamed into notes/<id>.m4a first; if
   * that or the queue file fails (storage full), the audio goes back to its old name (the
   * start-up recovery queues it later) and nothing half-saved stays behind.
   */
  fun queueNote(store: Store, kind: String, storyDate: String, text: String?, audio: File?, seconds: Int?, recordedMs: Long = System.currentTimeMillis()): String {
    val id = UUID.randomUUID().toString()
    val n = JSONObject().put("note_id", id).put("kind", kind).put("story_date", storyDate)
      .put("recorded_utc", isoUtc(recordedMs)) // docs/NOTES_FORMAT.md v1
    text?.let { n.put("text", it) }
    var keep: File? = null
    if (audio != null) {
      val k = File(store.notesDir, "$id.m4a")
      if (!audio.renameTo(k)) throw StorageFullException()
      keep = k
      n.put("audio_path", k.absolutePath).put("audio_mime", "audio/mp4").put("duration_sec", seconds ?: 0)
    }
    try {
      store.enqueue("note", "${System.currentTimeMillis()}-$id", n)
    } catch (e: java.io.IOException) {
      if (keep != null && audio != null && !keep.renameTo(audio)) keep.delete()
      throw if (e is StorageFullException) e else StorageFullException()
    }
    return id
  }

  /** a shared picture (already scaled and stripped of metadata by [Share]): queued like a note. */
  fun queuePhoto(store: Store, storyDate: String, image: File, caption: String): String {
    val id = UUID.randomUUID().toString()
    val keep = File(store.notesDir, "$id.jpg")
    require(image.renameTo(keep)) { I18n.msg("share_gone") }
    val n = JSONObject().put("note_id", id).put("kind", "photo").put("story_date", storyDate)
      .put("recorded_utc", isoUtc(System.currentTimeMillis()))
      .put("image_path", keep.absolutePath).put("image_mime", "image/jpeg").put("caption", caption)
    store.enqueue("note", "${System.currentTimeMillis()}-$id", n)
    return id
  }

  /** Notes waiting for the PC, oldest first, then the ones the PC refused (`failed`). */
  fun pendingNotes(store: Store): JSONArray {
    val out = JSONArray()
    val failed = (store.failedDir.listFiles { f -> f.name.endsWith(".json") } ?: emptyArray()).sortedBy { it.name }
    for (f in store.queued("note") + failed) {
      val n = runCatching { JSONObject(f.readText()) }.getOrNull() ?: continue
      out.put(JSONObject().put("note_id", n.optString("note_id")).put("kind", n.optString("kind"))
        .put("story_date", n.optString("story_date")).put("recorded_utc", n.optString("recorded_utc"))
        .put("duration_sec", n.optInt("duration_sec", 0)).put("text", n.optString("text", n.optString("caption", "")).take(200))
        .put("failed", n.has("fail_code")).put("fail_reason", n.optString("fail_reason", "")))
    }
    return out
  }

  /** Discard a note the owner just made (or one the PC refused), if the PC does not have it yet. */
  fun dropQueuedNote(store: Store, id: String) {
    for (f in store.queued("note") + (store.failedDir.listFiles { x -> x.name.endsWith(".json") } ?: emptyArray())) {
      val n = runCatching { JSONObject(f.readText()) }.getOrNull() ?: continue
      if (n.optString("note_id") != id) continue
      n.optString("audio_path", "").takeIf { it.isNotEmpty() }?.let { File(it).delete() }
      n.optString("image_path", "").takeIf { it.isNotEmpty() }?.let { File(it).delete() }
      f.delete()
    }
  }

  // -------------------------------------------------------------- self-test --

  /**
   * Debug builds only (CI): the phone part of the `phone-evening-scroll` scenario for
   * one local day, queued like real usage. `offsetMin` is the PC's UTC offset.
   */
  fun simulateDay(store: Store, date: String, offsetMin: Int): Int {
    val fmt = SimpleDateFormat("yyyy-MM-dd HH:mm", Locale.US).apply { timeZone = TimeZone.getTimeZone("UTC") }
    fun at(hm: String, nextDay: Boolean = false): Long =
      fmt.parse("$date $hm")!!.time + (if (nextDay) 86_400_000L else 0L) - offsetMin * 60_000L
    val ig = "com.instagram.android" to "Instagram"
    val yt = "com.google.android.youtube" to "YouTube"
    val tt = "com.zhiliaoapp.musically" to "TikTok"
    val wa = "com.whatsapp" to "WhatsApp"
    val plan = listOf(
      Triple(wa, "07:35", 4), Triple(ig, "07:40", 6), Triple(ig, "12:35", 14), Triple(wa, "12:50", 5),
      Triple(yt, "20:05", 25), Triple(ig, "20:31", 18), Triple(tt, "20:50", 30), Triple(ig, "21:21", 12),
      Triple(yt, "21:34", 35), Triple(tt, "22:10", 20), Triple(wa, "22:31", 4), Triple(ig, "22:36", 15),
      Triple(tt, "22:52", 40), Triple(yt, "23:33", 25), Triple(ig, "23:59", 20),
    )
    val sessions = plan.map { (app, hm, min) ->
      val s = at(hm)
      Session(app.first, app.second, s, s + min * 60_000L)
    }
    enqueueSessions(store, sessions)
    AppIcons.remember(store, sessions.map { it.pkg }.toSet())
    return sessions.size
  }
}

class UsageWorker(context: Context, params: WorkerParameters) : Worker(context, params) {
  override fun doWork(): Result {
    try { Sync.collectOnly(applicationContext) } catch (e: Exception) { }
    return Result.success()
  }
}

class SyncWorker(context: Context, params: WorkerParameters) : Worker(context, params) {
  override fun doWork(): Result {
    Sync.storeContext = applicationContext
    val r = Sync.run(applicationContext, force = true, inlinePrefetch = true)
    // a relay error waits for the next period (sign-in, a full Drive: retrying sooner changes nothing)
    // the PC simply not on this network is no reason to retry sooner either: the next period comes
    val retry = r.has("error") && r.optString("route") != "relay" && !r.optBoolean("unreachable") && Store(applicationContext).paired
    return if (retry) Result.retry() else Result.success()
  }
}

/** One episode whose pictures and notes are kept on the phone for offline (see [Prefetch]). */
class PrefetchJob(val id: String, val date: String, val refresh: Boolean)

/**
 * The offline copies of the last 60 days (small pictures, notes, voice-note audio), fetched in the
 * background after a sync and never under the sync lock, a few files at a time with a short rest
 * between batches. A first sync after pairing used to hold the lock for all of it. Best effort: what
 * is missing is fetched when opened, and the next sync carries on (stored files are skipped).
 */
object Prefetch {
  private const val BATCH = 4          // files, then a rest
  private const val REST_MS = 150L
  private val running = java.util.concurrent.atomic.AtomicBoolean(false)
  @Volatile private var waiting: List<PrefetchJob> = emptyList()

  /** On its own thread: returns at once. A pass already running takes the newer list when it is done. */
  fun start(context: Context, jobs: List<PrefetchJob>) {
    waiting = jobs
    if (!running.compareAndSet(false, true)) return
    Thread({
      try {
        while (true) {
          val next = waiting
          waiting = emptyList()
          if (next.isEmpty()) break
          pass(context, next)
        }
      } finally {
        running.set(false)
      }
    }, "pipestory-prefetch").apply { isDaemon = true; priority = Thread.MIN_PRIORITY }.start()
  }

  /** On the calling thread (WorkManager). Skipped when a background pass is already doing it. */
  fun run(context: Context, jobs: List<PrefetchJob>) {
    if (!running.compareAndSet(false, true)) { waiting = jobs; return }
    try { pass(context, jobs) } finally { running.set(false) }
  }

  private fun pass(context: Context, jobs: List<PrefetchJob>) {
    val store = Store(context)
    if (!store.paired) return
    val client = try { PinnedClient(store.host!!, store.port, store.pin!!) } catch (e: Exception) { return }
    var fetched = 0
    val after: () -> Unit = {
      if (++fetched % BATCH == 0) try { Thread.sleep(REST_MS) } catch (e: InterruptedException) { }
    }
    try {
      for (j in jobs) {
        if (!store.paired) return // unpaired meanwhile
        val ep = runCatching { JSONObject(File(store.episodesDir, "${j.id}.json").readText()) }.getOrNull() ?: continue
        Photos.prefetch(store, client, j.date, ep, refresh = j.refresh, after = after)
        Notes.prefetch(store, client, j.date, refresh = j.refresh, after = after)
      }
    } catch (e: SyncException) {
      // the PC went away: the next sync carries on
    } catch (e: Exception) {
      // best effort
    }
  }
}
