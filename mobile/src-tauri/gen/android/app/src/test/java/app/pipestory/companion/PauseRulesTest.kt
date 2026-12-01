package app.pipestory.companion

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** 0.16 pause for PC + phone: windows, cutting usage, taking over the PC's state, compat. */
class PauseRulesTest {
  private val m = 60_000L

  @Test fun windowsAndClipping() {
    var w = PauseRules.pause(emptyList(), 10 * m, PauseRules.FOREVER, 10 * m)
    assertTrue(PauseRules.paused(PauseRules.FOREVER, 10 * m))
    w = PauseRules.resume(w, 40 * m)
    assertEquals(listOf(PauseWindow(10 * m, 40 * m)), w)
    w = PauseRules.pause(w, 60 * m, 75 * m, 60 * m)
    // a session 0..90 min keeps 0..10, 40..60 and 75..90
    assertEquals(listOf(0L to 10 * m, 40 * m to 60 * m, 75 * m to 90 * m), PauseRules.clip(0, 90 * m, w))
    assertEquals(emptyList<Pair<Long, Long>>(), PauseRules.clip(11 * m, 39 * m, w))
    assertTrue(PauseRules.overlaps(5 * m, 11 * m, w))
    assertFalse(PauseRules.overlaps(41 * m, 59 * m, w))
    // a new pause while one runs: the old one ends where the new one starts
    val again = PauseRules.pause(listOf(PauseWindow(0, PauseRules.FOREVER)), 5 * m, 20 * m, 5 * m)
    assertEquals(listOf(PauseWindow(0, 5 * m), PauseWindow(5 * m, 20 * m)), again)
    assertEquals(w, PauseRules.fromJson(PauseRules.toJson(w)))
    assertEquals(emptyList<PauseWindow>(), PauseRules.fromJson("not json"))
    assertEquals(PauseRules.FOREVER, PauseRules.untilFor(null, 0))
    assertEquals(15 * m, PauseRules.untilFor(15, 0))
  }

  @Test fun takesOverWhatThePcChanged() {
    val now = 100 * m
    val paused = JSONObject("""{"paused": true, "forever": false, "until_ms": ${now + 15 * m}, "updated_ms": 500, "from_ms": ${now - 2 * m}}""")
    assertEquals(PauseRules.Adopt.Pause(now - 2 * m, now + 15 * m), PauseRules.adopt(paused, 400, now))
    assertEquals("already applied", PauseRules.Adopt.Keep, PauseRules.adopt(paused, 500, now))
    val forever = JSONObject("""{"paused": true, "forever": true, "until_ms": null, "updated_ms": 600, "from_ms": null}""")
    assertEquals(PauseRules.Adopt.Pause(now, PauseRules.FOREVER), PauseRules.adopt(forever, 500, now))
    val resumed = JSONObject("""{"paused": false, "forever": false, "until_ms": null, "updated_ms": 700}""")
    assertEquals(PauseRules.Adopt.Resume, PauseRules.adopt(resumed, 600, now))
    // a PC that never paused the phone (updated_ms 0) changes nothing
    assertEquals(PauseRules.Adopt.Keep, PauseRules.adopt(JSONObject("""{"paused": false, "updated_ms": 0}"""), 0, now))
    assertEquals(PauseRules.Adopt.Keep, PauseRules.adopt(null, 0, now))
    assertEquals(0L, PauseRules.untilOf(JSONObject("""{"paused": false}""")))
  }

  @Test fun commandsForThePc() {
    val c = PauseRules.command("both", true, PauseRules.FOREVER, 42)
    assertEquals("pause", c.getString("action"))
    assertTrue(c.isNull("until_ms"))
    assertEquals(42L, c.getLong("at_ms"))
    val r = PauseRules.command("pc", false, 0, 43)
    assertEquals("resume", r.getString("action"))
    assertFalse(r.has("until_ms"))
    try {
      PauseRules.command("tv", true, 0, 0)
      throw AssertionError("a bad scope must fail")
    } catch (e: IllegalArgumentException) { }
  }
}
