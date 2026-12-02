package app.pipestory.companion

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** 0.13 Stats on the phone: what to fetch and drop after the PC's index changed. */
class StatsSyncTest {
  private fun index(day: Map<String, String>, week: Map<String, String> = emptyMap()) =
    JSONObject().put("pages", JSONObject().put("day", JSONObject(day)).put("week", JSONObject(week)).put("month", JSONObject()))

  @Test fun keys() {
    assertTrue(StatsSync.validKey("day.2026-11-29"))
    assertTrue(StatsSync.validKey("month.2026-11-01"))
    assertFalse(StatsSync.validKey("../index"))
    assertFalse(StatsSync.validKey("day.2026-11-29.json"))
    assertFalse(StatsSync.validKey("year.2026-11-29"))
  }

  @Test fun firstSyncFetchesEverything() {
    val remote = index(mapOf("2026-11-29" to "a", "2026-11-28" to "b"), mapOf("2026-11-23" to "c"))
    val p = StatsSync.plan(null, remote) { false }
    assertEquals(setOf("day.2026-11-29", "day.2026-11-28", "week.2026-11-23"), p.fetch.toSet())
    assertTrue(p.drop.isEmpty())
  }

  @Test fun onlyChangedMissingAndGonePagesMove() {
    val local = index(mapOf("2026-11-29" to "a", "2026-11-28" to "b", "2026-11-27" to "z"))
    val remote = index(mapOf("2026-11-29" to "a2", "2026-11-28" to "b", "2026-11-30" to "n"))
    val p = StatsSync.plan(local, remote) { true }
    assertEquals(setOf("day.2026-11-29", "day.2026-11-30"), p.fetch.toSet())
    assertEquals(listOf("day.2026-11-27"), p.drop)
    // an unchanged page whose file is gone is fetched again
    val q = StatsSync.plan(remote, remote) { it != "day.2026-11-28" }
    assertEquals(listOf("day.2026-11-28"), q.fetch)
    // a hostile index cannot name a file outside stats/
    val bad = index(mapOf("../../x" to "h"))
    assertTrue(StatsSync.plan(null, bad) { false }.fetch.isEmpty())
  }
}
