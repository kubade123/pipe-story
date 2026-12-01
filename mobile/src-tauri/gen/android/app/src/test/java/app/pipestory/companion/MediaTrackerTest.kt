package app.pipestory.companion

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** 0.15 music: plays from media-session snapshots, the upload body, old-PC handling. */
class MediaTrackerTest {
  private fun np(title: String, playing: Boolean = true, pkg: String = "com.spotify.music") = NowPlaying(pkg, title, "Tulus", "", playing)

  @Test fun pausesChangesAndClosedSessions() {
    val t = MediaTracker()
    assertTrue(t.observe(0, listOf(np("A")), true).isEmpty())
    val paused = t.observe(180_000, listOf(np("A", playing = false)), true)
    assertEquals(listOf(Play("com.spotify.music", "A", "Tulus", "", 0, 180_000, "paused")), paused)
    t.observe(200_000, listOf(np("A")), true)
    val changed = t.observe(260_000, listOf(np("B")), true)
    assertEquals("changed", changed.single().reason)
    val closed = t.observe(300_000, emptyList(), true)
    assertEquals("B" to "closed", closed.single().title to closed.single().reason)
    assertEquals(0, t.openCount)
  }

  @Test fun offOrPausedRecordsNothing() {
    val t = MediaTracker()
    assertTrue(t.observe(0, listOf(np("A")), false).isEmpty())
    assertEquals(0, t.openCount)
    t.observe(0, listOf(np("A")), true)
    assertEquals("off", t.observe(60_000, listOf(np("A")), false).single().reason)
    assertTrue("a blank title is not a song", MediaTracker().also { it.observe(0, listOf(np("  ")), true) }.openCount == 0)
  }

  @Test fun uploadBodyDropsShortPlays() {
    val plays = listOf(Play("com.spotify.music", "Sial", "Mahalini", "", 0, 200_000, "paused"), Play("com.spotify.music", "Skip", "", "", 0, 5_000, "changed"))
    val b = MediaTracker.batch("android-00000000000000bb", "0b-01", plays) { "Spotify" }
    val tracks = b.getJSONArray("tracks")
    assertEquals(1, tracks.length())
    val t = tracks.getJSONObject(0)
    assertEquals("Sial", t.getString("title"))
    assertEquals("Spotify", t.getString("label"))
    assertTrue(t.isNull("album"))
    assertEquals(40, t.getString("id").length)
  }

  @Test fun oldPcAndPcWithPhoneMusicOff() {
    assertEquals(MediaOutcome.SENT, MediaSync.outcome(200, true))
    assertEquals(MediaOutcome.PC_OFF, MediaSync.outcome(200, false))
    assertEquals(MediaOutcome.OLD_PC, MediaSync.outcome(404, null))
    assertEquals(MediaOutcome.RETRY, MediaSync.outcome(500, null))
  }
}
