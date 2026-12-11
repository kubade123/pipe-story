package app.pipestory.companion

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.nio.file.Files

/** The recorder at the 10-minute limit and when stop() throws (B3), and the start-up recovery (B6). */
class NoteRecorderTest {
  private val dir: File = Files.createTempDirectory("rec").toFile()
  private var now = 1_000L
  private var limit: (() -> Unit)? = null

  /** a fake microphone that writes some bytes; `stop` throws like MediaRecorder after it stopped by itself */
  private fun recorder(stopThrows: Boolean = false, bytes: Int = 500) = NoteRecorder({ f, onLimit ->
    f.writeBytes(ByteArray(bytes))
    limit = onLimit
    object : Mic {
      override fun stop() { if (stopThrows) throw IllegalStateException("stop failed") }
      override fun release() {}
    }
  }, clock = { now })

  @Test fun atTheLimitTheNoteIsFinishedNotLost() {
    val r = recorder(stopThrows = true)
    var finished: Pair<File, Int>? = null
    r.start(dir) { finished = r.stop() }
    now += 600_000
    limit!!.invoke() // MediaRecorder's MAX_DURATION_REACHED
    val (f, s) = finished!!
    assertTrue("the file stays even though stop() threw", f.exists() && f.length() > 0)
    assertEquals(600, s)
    assertFalse(r.recording)
  }

  @Test fun aStopErrorNeverDeletesAFileWithAudio() {
    val r = recorder(stopThrows = true)
    r.start(dir) {}
    now += 42_000
    assertEquals(42_000L, r.elapsedMs)
    val (f, s) = r.stop()!!
    assertTrue(f.exists())
    assertEquals(42, s)
  }

  @Test fun anEmptyFileIsNothingRecorded() {
    val r = recorder(stopThrows = true, bytes = 0)
    r.start(dir) {}
    assertNull(r.stop())
    assertTrue(dir.listFiles()!!.isEmpty())
  }

  @Test fun discardDeletes() {
    val r = recorder()
    val f = r.start(dir) {}
    r.cancel()
    assertFalse(f.exists())
    assertFalse(r.recording)
  }

  @Test fun recoveryQueuesPlayableAndCleansUpBrokenFiles() {
    val hour = 3_600_000L
    val t = 1_800_000_000_000L
    assertEquals(Recovery.Action.Queue(t, 83), Recovery.decide("rec-$t.m4a", 5000, 83_400, t + 90_000, t + 2 * hour))
    assertEquals(Recovery.Action.Keep, Recovery.decide("rec-$t.m4a", 5000, null, t + 60_000, t + 30 * 60_000))
    assertEquals(Recovery.Action.Delete, Recovery.decide("rec-$t.m4a", 5000, null, t + 60_000, t + 2 * hour))
    assertEquals(Recovery.Action.Delete, Recovery.decide("rec-$t.m4a", 0, 1000, t, t + 2 * hour))
  }

  @Test fun realDatesAndTheDayStart() {
    assertTrue(Days.valid("2026-11-28") && Days.valid("2028-02-29"))
    assertFalse(Days.valid("2026-13-45") || Days.valid("2026-02-30") || Days.valid("2026-1-5") || Days.valid("x"))
    val utc = java.time.ZoneId.of("UTC")
    val at0500 = java.time.ZonedDateTime.of(2026, 11, 28, 5, 0, 0, 0, utc).toInstant().toEpochMilli()
    assertEquals("2026-11-28", Days.storyDay(at0500, "04:00", utc))
    assertEquals("2026-11-27", Days.storyDay(at0500, "05:30", utc))
    assertEquals("2026-11-28", Days.storyDay(at0500, "nonsense", utc))
  }
}
