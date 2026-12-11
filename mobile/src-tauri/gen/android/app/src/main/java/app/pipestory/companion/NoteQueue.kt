package app.pipestory.companion

import org.json.JSONObject
import java.io.File
import java.util.Base64

/**
 * Sending the queued notes (`queue/note-*.json`), oldest first. One note the PC refuses
 * (400 bad note, 413 too large) or whose audio is gone never blocks the queue: it moves
 * to `failed/`, the Note screen lists it as "could not send" (retry or delete), and the
 * sync goes on. A network error or another answer stops the loop (the note waits).
 * Plain JVM code: unit-tested in NoteQueueTest.
 */
object NoteQueue {
  /** The PC reads at most 12 MB for a note (app/src-tauri/src/sync/api.rs MAX_NOTE_BODY). */
  const val MAX_BODY = 12L * 1024 * 1024

  class Result(val sent: Int, val failed: Int)

  /** `post` sends one note and throws [SyncException] with the HTTP code on a refusal. */
  fun send(files: List<File>, failedDir: File, post: (JSONObject) -> Unit): Result {
    var sent = 0
    var failed = 0
    for (f in files) {
      val n = try { JSONObject(f.readText()) } catch (e: Exception) {
        fail(f, failedDir, null, 400, "unreadable"); failed++; continue
      }
      val audio = n.optString("audio_path", "").takeIf { it.isNotEmpty() }?.let { File(it) }
      val image = n.optString("image_path", "").takeIf { it.isNotEmpty() }?.let { File(it) }
      if ((audio != null && !audio.exists()) || (n.optString("kind") == "voice" && audio == null) || (image != null && !image.exists())) {
        fail(f, failedDir, n, 0, "file_missing"); failed++; continue
      }
      // base64 makes the file a third bigger; the PC would refuse it before reading it (413)
      if ((audio?.length() ?: 0L) * 4 / 3 + (image?.length() ?: 0L) * 4 / 3 + 64 * 1024 > MAX_BODY) {
        fail(f, failedDir, n, 413, "too_large"); failed++; continue
      }
      val body = JSONObject(n.toString())
      audio?.let { body.put("audio_b64", Base64.getEncoder().encodeToString(it.readBytes())) }
      image?.let { body.put("image_b64", Base64.getEncoder().encodeToString(it.readBytes())) }
      body.remove("audio_path")
      body.remove("image_path")
      try {
        post(body)
      } catch (e: SyncException) {
        // an older PC does not know pictures (400): the picture waits for an update, the rest goes on
        if (image != null && e.code == 400 && n.optString("kind") == "photo") continue
        if (e.code == 400 || e.code == 413) {
          fail(f, failedDir, n, e.code, e.message ?: ""); failed++; continue
        }
        throw e
      }
      f.delete()
      audio?.delete()
      image?.delete()
      sent++
    }
    return Result(sent, failed)
  }

  /** The note moves to failed/ with the reason; its audio or picture stays where it is. */
  private fun fail(f: File, failedDir: File, n: JSONObject?, code: Int, reason: String) {
    failedDir.mkdirs()
    val dest = File(failedDir, f.name)
    if (n != null) {
      n.put("fail_code", code).put("fail_reason", reason.take(200))
      val tmp = File(failedDir, f.name + ".tmp")
      tmp.writeText(n.toString())
      if (tmp.renameTo(dest)) { f.delete(); return }
      tmp.delete()
    }
    if (!f.renameTo(dest)) f.delete()
  }

  /** The owner tapped Retry: the note goes back into the queue (without the reason). */
  fun retry(failedDir: File, queueDir: File, id: String): Boolean {
    for (f in failedDir.listFiles { x -> x.name.endsWith(".json") } ?: emptyArray()) {
      val n = runCatching { JSONObject(f.readText()) }.getOrNull() ?: continue
      if (n.optString("note_id") != id) continue
      n.remove("fail_code")
      n.remove("fail_reason")
      val tmp = File(queueDir, f.name + ".tmp")
      tmp.writeText(n.toString())
      if (!tmp.renameTo(File(queueDir, f.name))) { tmp.delete(); throw StorageFullException() }
      f.delete()
      return true
    }
    return false
  }
}
