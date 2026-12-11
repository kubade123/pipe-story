package app.pipestory.companion

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.media.MediaMetadataRetriever
import android.os.Build
import android.os.IBinder
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import org.json.JSONObject
import java.io.File
import java.util.concurrent.Executors

/**
 * The voice note being recorded, for the whole app: the Note screen, the tab bar's
 * "recording" pill, the notification's Stop button and the 10-minute limit all use this
 * one recording. Leaving the Note screen never stops or discards it.
 */
object Recording {
  private val work = Executors.newSingleThreadExecutor()
  @Volatile private var recorder: NoteRecorder? = null
  /** The day picked on the Note screen when recording started (used when it stops by itself). */
  @Volatile var day: String? = null
  /** A note that was saved without the Note screen (Stop in the notification, the limit), until the UI reads it. */
  @Volatile var saved: JSONObject? = null
  /** The notification was tapped: the UI opens the Note screen. */
  @Volatile var openRequested = false

  private fun rec(ctx: Context): NoteRecorder =
    recorder ?: synchronized(this) { recorder ?: NoteRecorder(NoteRecorder.android(ctx.applicationContext)).also { recorder = it } }

  val recording: Boolean get() = recorder?.recording == true
  val elapsedMs: Long get() = recorder?.elapsedMs ?: 0L

  /** Starts the microphone and the foreground service (with its notification). */
  fun start(ctx: Context, store: Store, storyDay: String) {
    val app = ctx.applicationContext
    // 10 minutes at 32 kbps is about 2.4 MB; less than 10 MB free is "storage full"
    if (store.notesDir.usableSpace in 0 until MIN_FREE_BYTES) throw StorageFullException()
    saved = null
    day = storyDay
    rec(app).start(store.notesDir) { work.execute { finish(app, null) } }
    RecordService.start(app)
  }

  /**
   * Stops and queues the note (`storyDay` from the screen, else the day picked at the start).
   * -> `{note_id, seconds}` or null when nothing was recorded.
   */
  fun finish(ctx: Context, storyDay: String?): JSONObject? {
    val app = ctx.applicationContext
    val store = Store(app)
    val out = synchronized(this) {
      val r = rec(app).stop()
      RecordService.stop(app)
      r ?: return null
      val (f, s) = r
      val d = storyDay?.takeIf { Days.valid(it) } ?: day?.takeIf { Days.valid(it) } ?: Days.storyDay(System.currentTimeMillis(), store.dayStart)
      val id = Sync.queueNote(store, "voice", d, null, f, s)
      JSONObject().put("note_id", id).put("seconds", s).put("story_date", d)
    }
    if (storyDay == null) saved = out // the screen did not ask: it shows the result when it looks next
    Feedback.saved(store)
    if (store.paired) Thread { Sync.run(app) }.start()
    return out
  }

  fun cancel(ctx: Context) {
    rec(ctx).cancel()
    RecordService.stop(ctx.applicationContext)
  }

  /**
   * App start: a `rec-*.m4a` left by a recording the system killed. A file Android can
   * read (it has a duration) is queued as a voice note; one it cannot read (no index:
   * the recorder died before finishing it) is deleted after an hour.
   */
  fun recover(ctx: Context, store: Store) {
    if (recording) return
    val now = System.currentTimeMillis()
    for (f in store.notesDir.listFiles { x -> x.name.startsWith("rec-") && x.name.endsWith(".m4a") } ?: emptyArray()) {
      val ms = durationMs(f)
      when (val r = Recovery.decide(f.name, f.length(), ms, f.lastModified(), now)) {
        is Recovery.Action.Queue -> runCatching {
          Sync.queueNote(store, "voice", Days.storyDay(r.startedMs, store.dayStart), null, f, r.seconds, recordedMs = r.startedMs)
        }
        Recovery.Action.Delete -> f.delete()
        Recovery.Action.Keep -> {}
      }
    }
  }

  private fun durationMs(f: File): Long? = try {
    val m = MediaMetadataRetriever()
    try {
      m.setDataSource(f.absolutePath)
      m.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION)?.toLongOrNull()
    } finally {
      m.release()
    }
  } catch (e: Exception) {
    null
  }

  private const val MIN_FREE_BYTES = 10L * 1024 * 1024
}

/** What to do with a `rec-<ms>.m4a` found at start-up (pure, unit-tested). */
object Recovery {
  sealed class Action {
    data class Queue(val startedMs: Long, val seconds: Int) : Action()
    object Delete : Action()
    object Keep : Action()
  }

  private const val HOUR = 3_600_000L

  fun decide(name: String, size: Long, durationMs: Long?, modifiedMs: Long, now: Long): Action {
    val started = Regex("^rec-(\\d+)\\.m4a$").find(name)?.groupValues?.get(1)?.toLongOrNull() ?: modifiedMs
    if (size > 0 && durationMs != null && durationMs >= 500) {
      return Action.Queue(started, (durationMs / 1000).toInt().coerceIn(1, NoteRecorder.MAX_SEC))
    }
    return if (now - maxOf(started, modifiedMs) > HOUR) Action.Delete else Action.Keep
  }
}

/** Phone storage is (nearly) full: the screen says so in plain words. */
class StorageFullException : java.io.IOException("storage full")

/**
 * A microphone foreground service (Android 14+ rules): while a note is recorded the app
 * keeps the microphone with the screen off and in the background. Its ongoing
 * notification shows the recording time and a Stop button; a tap opens the Note screen.
 */
class RecordService : Service() {
  override fun onBind(intent: Intent?): IBinder? = null

  override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
    if (intent?.action == ACTION_STOP) {
      Thread { Recording.finish(applicationContext, null) }.start()
      return START_NOT_STICKY
    }
    try {
      val n = notification()
      if (Build.VERSION.SDK_INT >= 30) startForeground(ID, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE)
      else startForeground(ID, n)
    } catch (e: Exception) {
      // not allowed now (rare): the recording still runs while the app is open
      stopSelf()
      return START_NOT_STICKY
    }
    if (!Recording.recording) stopSelf()
    return START_NOT_STICKY
  }

  private fun notification(): android.app.Notification {
    val store = Store(this)
    val nm = getSystemService(NOTIFICATION_SERVICE) as NotificationManager
    if (Build.VERSION.SDK_INT >= 26) {
      nm.createNotificationChannel(NotificationChannel(CHANNEL, I18n.text(store, "rec_channel", "Recording a note"), NotificationManager.IMPORTANCE_LOW))
    }
    val open = PendingIntent.getActivity(this, 5,
      Intent(this, MainActivity::class.java).putExtra(EXTRA_OPEN, true).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
      PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
    val stop = PendingIntent.getService(this, 6, Intent(this, RecordService::class.java).setAction(ACTION_STOP),
      PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
    return NotificationCompat.Builder(this, CHANNEL)
      .setSmallIcon(android.R.drawable.ic_btn_speak_now)
      .setContentTitle(I18n.text(store, "rec_title", "Recording a note"))
      .setContentText(I18n.text(store, "rec_text", "Tap to open. Stop saves it on your phone."))
      // the time on the notification counts from the real start
      .setWhen(System.currentTimeMillis() - Recording.elapsedMs)
      .setShowWhen(true)
      .setUsesChronometer(true)
      .setOngoing(true)
      .setOnlyAlertOnce(true)
      .setCategory(NotificationCompat.CATEGORY_SERVICE)
      .setForegroundServiceBehavior(NotificationCompat.FOREGROUND_SERVICE_IMMEDIATE)
      .setContentIntent(open)
      .addAction(android.R.drawable.ic_media_pause, I18n.text(store, "rec_stop", "Stop"), stop)
      .build()
  }

  companion object {
    const val CHANNEL = "recording"
    const val ID = 7
    const val ACTION_STOP = "app.pipestory.companion.STOP_RECORDING"
    const val EXTRA_OPEN = "pipestory.open_recording"

    fun start(ctx: Context) {
      try {
        ContextCompat.startForegroundService(ctx, Intent(ctx, RecordService::class.java))
      } catch (e: Exception) {
        // the app is in the background (not allowed to start one): the recording runs without it
      }
    }

    fun stop(ctx: Context) {
      ctx.stopService(Intent(ctx, RecordService::class.java))
    }
  }
}
