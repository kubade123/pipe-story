package app.pipestory.companion

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** F2/I1 on the phone: a tap shows at once over the PC's saved answer; dates and values are checked. */
class BetsTest {
  private val stored = JSONObject()
    .put("days", JSONObject().put("2026-11-29", JSONObject()
      .put("checkable", true)
      .put("yesterday", JSONObject().put("date", "2026-11-28").put("prediction", "p").put("verdict", "hit"))))
    .put("sides", JSONObject().put("2026-11-29", "agree"))
    .put("ratings", JSONObject().put("2026-11-29", JSONObject().put("rating", "so").put("reasons", JSONArray().put("too_long"))))
    .put("score", JSONObject().put("narrator", JSONObject().put("hit", 5).put("of", 8)))

  private fun side(date: String, v: String, ms: Long) = JSONObject().put("kind", "side").put("date", date).put("side", v).put("updated_ms", ms)
  private fun rate(date: String, v: String, ms: Long) =
    JSONObject().put("kind", "rating").put("date", date).put("rating", v).put("reasons", JSONArray().put("not_funny")).put("updated_ms", ms)

  @Test fun dates() {
    assertTrue(Bets.validDate("2026-11-29"))
    assertFalse(Bets.validDate("../2026-11-29"))
    assertFalse(Bets.validDate("2026-13-01"))
    assertFalse(Bets.validDate("2026-11-29x"))
  }

  @Test fun savedAnswerIsShownAsIs() {
    val v = Bets.view(stored, emptyList(), "2026-11-29")
    assertEquals("hit", v.getJSONObject("yesterday").getString("verdict"))
    assertTrue(v.getBoolean("checkable"))
    assertEquals("agree", v.getString("side"))
    assertEquals("so", v.getJSONObject("rating").getString("rating"))
    assertEquals(0, v.getInt("pending"))
  }

  @Test fun anUnsentTapShowsAtOnce() {
    val v = Bets.view(stored, listOf(side("2026-11-29", "disagree", 5), rate("2026-11-29", "no", 6)), "2026-11-29")
    assertEquals("disagree", v.getString("side"))
    assertEquals("no", v.getJSONObject("rating").getString("rating"))
    assertEquals("not_funny", v.getJSONObject("rating").getJSONArray("reasons").getString(0))
    assertEquals(2, v.getInt("pending"))
  }

  @Test fun takingBackClearsItAndOtherDaysAreUntouched() {
    val v = Bets.view(stored, listOf(side("2026-11-29", "none", 5), rate("2026-11-29", "none", 6), side("2026-11-30", "agree", 7)), "2026-11-29")
    assertTrue(v.isNull("side"))
    assertTrue(v.isNull("rating"))
    assertEquals(2, v.getInt("pending"))
  }

  @Test fun anEmptyCacheIsFine() {
    val v = Bets.view(JSONObject(), emptyList(), "2026-11-29")
    assertTrue(v.isNull("yesterday"))
    assertFalse(v.getBoolean("checkable"))
    assertTrue(v.isNull("side"))
  }
}
