package app.pipestory.companion

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.nio.file.Files

/** One note the PC refuses (400, 413) or whose audio is gone never blocks the notes after it (B4). */
class NoteQueueTest {
  private val root: File = Files.createTempDirectory("notequeue").toFile()
  private val queue = File(root, "queue").apply { mkdirs() }
  private val notes = File(root, "notes").apply { mkdirs() }
  private val failed = File(root, "failed")

  private fun voice(name: String, id: String, audio: Boolean = true): File {
    val a = File(notes, "$id.m4a")
    if (audio) a.writeBytes(ByteArray(100) { 1 })
    val n = JSONObject().put("note_id", id).put("kind", "voice").put("story_date", "2026-11-28")
      .put("audio_path", a.absolutePath).put("audio_mime", "audio/mp4").put("duration_sec", 3)
    return File(queue, "note-$name.json").apply { writeText(n.toString()) }
  }

  private fun text(name: String, id: String) =
    File(queue, "note-$name.json").apply { writeText(JSONObject().put("note_id", id).put("kind", "text").put("story_date", "2026-11-28").put("text", "hi").toString()) }

  private fun files() = (queue.listFiles() ?: emptyArray()).filter { it.name.endsWith(".json") }.sortedBy { it.name }

  @Test fun refusedNotesMoveToFailedAndTheRestIsSent() {
    voice("1", "a-bad")
    voice("2", "b-big")
    voice("3", "c-gone", audio = false)
    text("4", "d-ok")
    val posted = mutableListOf<String>()
    val r = NoteQueue.send(files(), failed) { n ->
      when (n.getString("note_id")) {
        "a-bad" -> throw SyncException("empty audio", 400)
        "b-big" -> throw SyncException("request too large", 413)
        else -> posted += n.getString("note_id")
      }
    }
    assertEquals(listOf("d-ok"), posted) // the missing audio was never sent without its audio
    assertEquals(1, r.sent)
    assertEquals(3, r.failed)
    assertTrue(files().isEmpty())
    val f = failed.listFiles()!!.map { JSONObject(it.readText()) }.associateBy { it.getString("note_id") }
    assertEquals(400, f.getValue("a-bad").getInt("fail_code"))
    assertEquals(413, f.getValue("b-big").getInt("fail_code"))
    assertEquals("file_missing", f.getValue("c-gone").getString("fail_reason"))
    assertTrue("the audio of a refused note stays for a retry", File(notes, "a-bad.m4a").exists())
  }

  @Test fun aNetworkErrorStopsTheLoopAndKeepsTheNote() {
    voice("1", "a")
    text("2", "b")
    try {
      NoteQueue.send(files(), failed) { throw SyncException("not reachable", 0) }
      throw AssertionError("expected the error")
    } catch (e: SyncException) {
      assertEquals(0, e.code)
    }
    assertEquals(2, files().size)
    assertFalse(failed.exists() && failed.listFiles()!!.isNotEmpty())
  }

  @Test fun aSentNoteCarriesItsAudioAndIsDeleted() {
    voice("1", "a")
    var b64 = ""
    NoteQueue.send(files(), failed) { n -> b64 = n.getString("audio_b64"); assertFalse(n.has("audio_path")) }
    assertEquals(java.util.Base64.getEncoder().encodeToString(ByteArray(100) { 1 }), b64)
    assertTrue(files().isEmpty())
    assertFalse(File(notes, "a.m4a").exists())
  }

  @Test fun retryPutsTheNoteBackWithoutTheReason() {
    voice("1", "a")
    NoteQueue.send(files(), failed) { throw SyncException("bad", 400) }
    assertTrue(NoteQueue.retry(failed, queue, "a"))
    val n = JSONObject(files().single().readText())
    assertFalse(n.has("fail_code"))
    assertTrue(failed.listFiles()!!.none { it.name.endsWith(".json") })
  }
}
