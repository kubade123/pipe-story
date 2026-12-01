package app.pipestory.companion

import android.content.ComponentName
import android.content.Context
import android.media.MediaMetadata
import android.media.session.MediaController
import android.media.session.MediaSessionManager
import android.media.session.PlaybackState
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import java.util.UUID

/**
 * 0.15 music (off by default): Android lets an app see the media sessions (what is
 * playing in Spotify, YouTube Music, YouTube...) only through a notification listener
 * the user allows. PipeStory uses it for that alone: notifications are never read,
 * kept or sent (`onNotificationPosted` does nothing). Event-driven: the session list
 * and each session's metadata/playback callbacks feed `MediaTracker`; closed plays go
 * to the offline queue (`media-*.json`) and leave with the next sync.
 */
class MediaListener : NotificationListenerService() {
  private val handler = Handler(Looper.getMainLooper())
  private val tracker = MediaTracker()
  private val watched = HashMap<String, Pair<MediaController, MediaController.Callback>>()
  private var msm: MediaSessionManager? = null
  private val onSessions = MediaSessionManager.OnActiveSessionsChangedListener { list -> watch(list ?: emptyList()) }

  override fun onListenerConnected() {
    super.onListenerConnected()
    val store = Store(this)
    if (!store.music) {
      // Music off: stay idle (and let Android unbind us) until it is turned on again
      if (Build.VERSION.SDK_INT >= 24) requestUnbind()
      return
    }
    val m = getSystemService(Context.MEDIA_SESSION_SERVICE) as MediaSessionManager
    msm = m
    val me = ComponentName(this, MediaListener::class.java)
    try {
      m.addOnActiveSessionsChangedListener(onSessions, me, handler)
      watch(m.getActiveSessions(me))
    } catch (e: SecurityException) {
      // access was taken back in the meantime
    }
    running = this
  }

  override fun onListenerDisconnected() {
    stop()
    super.onListenerDisconnected()
  }

  override fun onDestroy() {
    stop()
    super.onDestroy()
  }

  override fun onNotificationPosted(sbn: StatusBarNotification?) {
    // never read: only the media sessions matter
  }

  private fun stop() {
    if (running === this) running = null
    try { msm?.removeOnActiveSessionsChangedListener(onSessions) } catch (e: Exception) { }
    msm = null
    watched.values.forEach { (c, cb) -> c.unregisterCallback(cb) }
    watched.clear()
    save(tracker.finish(System.currentTimeMillis()))
  }

  private fun watch(list: List<MediaController>) {
    val keep = HashSet<String>()
    for (c in list) {
      if (c.packageName == packageName) continue
      val key = "${c.packageName}#${c.sessionToken.hashCode()}"
      keep.add(key)
      if (key in watched) continue
      val cb = object : MediaController.Callback() {
        override fun onMetadataChanged(metadata: MediaMetadata?) = snapshot()
        override fun onPlaybackStateChanged(state: PlaybackState?) = snapshot()
        override fun onSessionDestroyed() = snapshot()
      }
      c.registerCallback(cb, handler)
      watched[key] = c to cb
    }
    for (k in watched.keys.toList()) if (k !in keep) watched.remove(k)?.let { (c, cb) -> c.unregisterCallback(cb) }
    snapshot()
  }

  /** Read every watched session once and let the tracker close what ended. */
  fun snapshot() {
    val store = Store(this)
    val sessions = watched.values.map { (c, _) ->
      val md = c.metadata
      fun s(k: String) = md?.getString(k)?.trim() ?: ""
      NowPlaying(
        c.packageName,
        s(MediaMetadata.METADATA_KEY_TITLE).ifBlank { s(MediaMetadata.METADATA_KEY_DISPLAY_TITLE) },
        s(MediaMetadata.METADATA_KEY_ARTIST).ifBlank { s(MediaMetadata.METADATA_KEY_ALBUM_ARTIST) },
        s(MediaMetadata.METADATA_KEY_ALBUM),
        c.playbackState?.state == PlaybackState.STATE_PLAYING,
      )
    }
    save(tracker.observe(System.currentTimeMillis(), sessions, store.music && !store.paused))
  }

  private fun save(plays: List<Play>) {
    if (plays.isEmpty()) return
    val store = Store(this)
    val body = MediaTracker.batch(store.deviceId, UUID.randomUUID().toString(), plays) { UsageReader.label(this, it) }
    if (body.getJSONArray("tracks").length() > 0) store.enqueue("media", "${System.currentTimeMillis()}-${body.getString("batch_id")}", body)
  }

  companion object {
    @Volatile var running: MediaListener? = null

    /** Notification access granted to PipeStory (the system setting). */
    fun hasAccess(context: Context): Boolean {
      val flat = Settings.Secure.getString(context.contentResolver, "enabled_notification_listeners") ?: return false
      val me = ComponentName(context, MediaListener::class.java)
      return flat.split(':').mapNotNull { ComponentName.unflattenFromString(it) }.any { it == me }
    }

    /** Music turned on, or access just granted: ask Android to bind the listener again. */
    fun rebind(context: Context) {
      if (Build.VERSION.SDK_INT >= 24) {
        try { NotificationListenerService.requestRebind(ComponentName(context, MediaListener::class.java)) } catch (e: Exception) { }
      }
    }

    /** Pause or Music off while something plays: close it now. */
    fun refresh() {
      running?.let { l -> l.handler.post { l.snapshot() } }
    }
  }
}
