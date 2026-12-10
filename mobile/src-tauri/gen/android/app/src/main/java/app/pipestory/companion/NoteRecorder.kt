package app.pipestory.companion

import android.content.Context
import android.media.MediaRecorder
import android.os.Build
import java.io.File

/**
 * Voice notes: AAC in an .m4a file, mono 32 kbps, at most 10 minutes. The microphone
 * is open only between start() and stop()/cancel(); there is no background audio.
 */
class NoteRecorder(private val context: Context) {
  private var rec: MediaRecorder? = null
  private var file: File? = null
  private var startedMs = 0L

  val recording: Boolean get() = rec != null

  fun start(dir: File): File {
    cancel()
    val f = File(dir, "rec-${System.currentTimeMillis()}.m4a")
    val r = if (Build.VERSION.SDK_INT >= 31) MediaRecorder(context) else @Suppress("DEPRECATION") MediaRecorder()
    r.setAudioSource(MediaRecorder.AudioSource.MIC)
    r.setOutputFormat(MediaRecorder.OutputFormat.MPEG_4)
    r.setAudioEncoder(MediaRecorder.AudioEncoder.AAC)
    r.setAudioChannels(1)
    r.setAudioSamplingRate(16000)
    r.setAudioEncodingBitRate(32000)
    r.setMaxDuration(10 * 60 * 1000)
    r.setOutputFile(f.absolutePath)
    r.prepare()
    r.start()
    rec = r
    file = f
    startedMs = System.currentTimeMillis()
    return f
  }

  /** -> (file, seconds) */
  fun stop(): Pair<File, Int>? {
    val r = rec ?: return null
    val f = file
    rec = null
    file = null
    return try {
      r.stop()
      r.release()
      if (f == null) null else f to ((System.currentTimeMillis() - startedMs) / 1000).toInt().coerceIn(1, 600)
    } catch (e: RuntimeException) {
      r.release()
      f?.delete()
      null
    }
  }

  fun cancel() {
    rec?.let { r -> try { r.stop() } catch (e: RuntimeException) { } ; r.release() }
    rec = null
    file?.delete()
    file = null
  }
}
