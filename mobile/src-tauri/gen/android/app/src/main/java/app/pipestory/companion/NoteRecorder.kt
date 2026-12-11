package app.pipestory.companion

import android.content.Context
import android.media.MediaRecorder
import android.os.Build
import android.os.SystemClock
import java.io.File

/** The microphone side of a recording (MediaRecorder on the phone, a fake in the unit tests). */
interface Mic {
  /** Finalizes the file. May throw (MediaRecorder does when it already stopped itself). */
  fun stop()
  fun release()
}

/**
 * Voice notes: AAC in an .m4a file, mono 32 kbps, at most 10 minutes. The microphone
 * is open only between start() and stop()/cancel(). The recording itself runs in
 * [RecordService] (a microphone foreground service), so it keeps real audio with the
 * screen off and the app in the background.
 *
 * `open(file, onLimit)` starts the microphone; `onLimit` is called once when the
 * recorder stopped by itself (the 10-minute limit or an error): the owner of this
 * recorder then finishes and queues the note ([Recording]).
 */
class NoteRecorder(
  private val open: (File, () -> Unit) -> Mic,
  private val clock: () -> Long = { SystemClock.elapsedRealtime() },
) {
  private var mic: Mic? = null
  private var file: File? = null
  private var startedMs = 0L

  val recording: Boolean @Synchronized get() = mic != null

  /** Real time since start (the timer on the screen and in the notification), 0 when not recording. */
  val elapsedMs: Long @Synchronized get() = if (mic == null) 0L else clock() - startedMs

  @Synchronized
  fun start(dir: File, onLimit: () -> Unit): File {
    cancel()
    val f = File(dir, "rec-${System.currentTimeMillis()}.m4a")
    try {
      mic = open(f, onLimit)
    } catch (e: Exception) {
      f.delete()
      throw e
    }
    file = f
    startedMs = clock()
    return f
  }

  /**
   * -> (file, seconds), or null when nothing was recorded. A stop error never deletes a
   * file that has audio in it: MediaRecorder throws when it already stopped by itself at
   * the limit, and the file is complete then.
   */
  @Synchronized
  fun stop(): Pair<File, Int>? {
    val m = mic ?: return null
    val f = file
    val secs = ((clock() - startedMs) / 1000).toInt().coerceIn(1, MAX_SEC)
    mic = null
    file = null
    try { m.stop() } catch (e: RuntimeException) { }
    try { m.release() } catch (e: RuntimeException) { }
    if (f == null) return null
    if (!f.exists() || f.length() == 0L) {
      f.delete()
      return null
    }
    return f to secs
  }

  /** The owner pressed Discard: the recording is thrown away. */
  @Synchronized
  fun cancel() {
    mic?.let { m ->
      try { m.stop() } catch (e: RuntimeException) { }
      try { m.release() } catch (e: RuntimeException) { }
    }
    mic = null
    file?.delete()
    file = null
  }

  companion object {
    const val MAX_SEC = 600

    /** The phone's MediaRecorder. */
    fun android(context: Context): (File, () -> Unit) -> Mic = { f, onLimit ->
      val r = if (Build.VERSION.SDK_INT >= 31) MediaRecorder(context) else @Suppress("DEPRECATION") MediaRecorder()
      try {
        r.setAudioSource(MediaRecorder.AudioSource.MIC)
        r.setOutputFormat(MediaRecorder.OutputFormat.MPEG_4)
        r.setAudioEncoder(MediaRecorder.AudioEncoder.AAC)
        r.setAudioChannels(1)
        r.setAudioSamplingRate(16000)
        r.setAudioEncodingBitRate(32000)
        r.setMaxDuration(MAX_SEC * 1000)
        r.setOutputFile(f.absolutePath)
        // at the limit (or on an error) MediaRecorder stops by itself: finish and queue the note
        r.setOnInfoListener { _, what, _ ->
          if (what == MediaRecorder.MEDIA_RECORDER_INFO_MAX_DURATION_REACHED || what == MediaRecorder.MEDIA_RECORDER_INFO_MAX_FILESIZE_REACHED) onLimit()
        }
        r.setOnErrorListener { _, _, _ -> onLimit() }
        r.prepare()
        r.start()
      } catch (e: Exception) {
        r.release()
        throw e
      }
      object : Mic {
        override fun stop() = r.stop()
        override fun release() = r.release()
      }
    }
  }
}
