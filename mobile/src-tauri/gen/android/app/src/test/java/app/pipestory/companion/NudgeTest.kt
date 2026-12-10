package app.pipestory.companion

import java.time.ZoneId
import java.time.ZonedDateTime
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** 0.17 daily nudge: which moment is next. */
class NudgeTest {
  private val z = ZoneId.of("Asia/Jakarta")
  private fun at(s: String) = ZonedDateTime.parse("$s[Asia/Jakarta]")

  @Test fun todayIfStillAheadElseTomorrow() {
    assertEquals(at("2026-11-28T21:00:00+07:00"), Nudge.nextAt(at("2026-11-28T20:59:00+07:00"), "21:00"))
    assertEquals(at("2026-11-29T21:00:00+07:00"), Nudge.nextAt(at("2026-11-28T21:00:00+07:00"), "21:00"))
    assertEquals(at("2026-11-29T07:05:00+07:00"), Nudge.nextAt(at("2026-11-28T22:00:00+07:00"), "7:05"))
  }

  @Test fun badTimeFallsBackTo2100() {
    assertEquals(at("2026-11-28T21:00:00+07:00"), Nudge.nextAt(at("2026-11-28T08:00:00+07:00"), "soon"))
    assertNull(Nudge.parse("24:00"))
    assertNull(Nudge.parse("08:3"))
    assertEquals(8 to 30, Nudge.parse("08:30"))
  }
}
