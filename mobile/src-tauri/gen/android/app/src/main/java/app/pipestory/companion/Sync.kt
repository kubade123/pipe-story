package app.pipestory.companion

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.util.Base64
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
    val (sessions, next) = UsageReader.read(context, store.usageReadMs, now)
    sessions.chunked(MAX_BATCH).forEach { enqueueSessions(store, it) }
    AppIcons.remember(store, sessions.map { it.pkg }.toSet())
    store.usageReadMs = next
    return sessions.size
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

  fun run(context: Context): JSONObject = synchronized(lock) {
    val store = Store(context)
    val out = JSONObject()
    if (!store.paired) return out.put("error", I18n.msg("not_paired"))
    // phone usage goes into the queue even when the PC cannot be reached
    try { out.put("read_sessions", collect(context, store)) } catch (e: Exception) { }
    val client: PinnedClient
    try {
      // the address that answers (the PC may have moved between its adapters' addresses)
      val host = Reach.pick(store.hosts, store.port)
      if (host != store.host) store.setHosts(host, store.hosts)
      client = PinnedClient(host, store.port, store.pin!!)
    } catch (e: SyncException) {
      store.lastError = e.message
      return out.put("error", e.message)
    }
    try {
      var sent = 0
      for (f in store.queued("usage")) {
        val r = client.call("POST", "/v1/usage", store.token, JSONObject(f.readText()))
        sent += r.optInt("accepted", 0)
        f.delete()
      }
      val songs = sendMedia(store, client)
      var notes = 0
      for (f in store.queued("note")) {
        val n = JSONObject(f.readText())
        val audio = n.optString("audio_path", "").takeIf { it.isNotEmpty() }?.let { File(it) }
        if (audio != null && audio.exists()) n.put("audio_b64", Base64.encodeToString(audio.readBytes(), Base64.NO_WRAP))
        n.remove("audio_path")
        client.call("POST", "/v1/notes", store.token, n, timeoutMs = 60000)
        f.delete()
        audio?.delete()
        notes++
      }
      // 0.10: app icons for the PC's lists; an icon that fails never fails the sync
      val icons = try { AppIcons.sync(context, store, client) } catch (e: SyncException) {
        if (e.code == 401) throw e
        0
      } catch (e: Exception) { 0 }
      val fresh = refreshEpisodes(store, client)
      store.lastSyncMs = System.currentTimeMillis()
      store.lastError = null
      out.put("sent_sessions", sent).put("sent_notes", notes).put("sent_icons", icons).put("sent_songs", songs).put("episodes", fresh)
    } catch (e: SyncException) {
      if (e.code == 401) {
        store.forgetPairing()
        store.lastError = I18n.msg("unpaired_on_pc")
      } else store.lastError = e.message
      out.put("error", store.lastError)
    } catch (e: Exception) {
      store.lastError = I18n.msg("sync_failed", "error" to e.message)
      out.put("error", store.lastError)
    }
    out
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

  private fun refreshEpisodes(store: Store, client: PinnedClient): Int {
    val list = client.call("GET", "/v1/episodes", store.token).optJSONArray("episodes") ?: JSONArray()
    File(store.episodesDir, "index.json").writeText(JSONObject().put("episodes", list).toString())
    var n = 0
    for (i in 0 until list.length()) {
      val date = list.getJSONObject(i).optString("story_date")
      if (!Regex("^\\d{4}-\\d{2}-\\d{2}$").matches(date)) continue
      val f = File(store.episodesDir, "$date.json")
      val m = File(store.episodesDir, "$date.modes.json")
      if (f.exists() && m.exists() && i >= KEEP_FRESH) continue
      f.writeText(client.call("GET", "/v1/episodes/$date", store.token).toString())
      refreshModes(store, client, date)
      n++
    }
    val newest = if (list.length() > 0) list.getJSONObject(0) else null
    if (newest != null && store.newestEpisode != null && newest.optString("story_date") != store.newestEpisode) notifyEpisode(store, newest)
    store.newestEpisode = newest?.optString("story_date")
    return n
  }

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

  @Volatile var storeContext: Context? = null

  fun schedule(context: Context) {
    val c = Constraints.Builder().setRequiredNetworkType(NetworkType.UNMETERED).setRequiresBatteryNotLow(true).build()
    val req = PeriodicWorkRequestBuilder<SyncWorker>(30, TimeUnit.MINUTES).setConstraints(c).build()
    WorkManager.getInstance(context).enqueueUniquePeriodicWork("pipestory-sync", ExistingPeriodicWorkPolicy.KEEP, req)
  }

  fun unschedule(context: Context) {
    WorkManager.getInstance(context).cancelUniqueWork("pipestory-sync")
  }

  // ------------------------------------------------------------------ notes --

  fun queueNote(store: Store, kind: String, storyDate: String, text: String?, audio: File?, seconds: Int?): String {
    val id = UUID.randomUUID().toString()
    val n = JSONObject().put("note_id", id).put("kind", kind).put("story_date", storyDate)
      .put("recorded_utc", isoUtc(System.currentTimeMillis())) // docs/NOTES_FORMAT.md v1
    text?.let { n.put("text", it) }
    if (audio != null) {
      val keep = File(store.notesDir, "$id.m4a")
      audio.renameTo(keep)
      n.put("audio_path", keep.absolutePath).put("audio_mime", "audio/mp4").put("duration_sec", seconds ?: 0)
    }
    store.enqueue("note", "${System.currentTimeMillis()}-$id", n)
    return id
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

class SyncWorker(context: Context, params: WorkerParameters) : Worker(context, params) {
  override fun doWork(): Result {
    Sync.storeContext = applicationContext
    val r = Sync.run(applicationContext)
    return if (r.has("error") && Store(applicationContext).paired) Result.retry() else Result.success()
  }
}
