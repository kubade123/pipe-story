package app.pipestory.companion

import org.junit.Assert.assertEquals
import org.junit.Test

class HealthRulesTest {
  private val sleep = HealthItem("sleep", "r1", 1_000, 5_000, null)
  private val hour = HealthItem("steps", "3600000", 3_600_000, 7_200_000, 100)

  @Test fun onlyNewAndChangedAreSent() {
    val (first, sent) = HealthRules.changed(listOf(sleep, hour), "android-x", emptyMap())
    assertEquals(2, first.size)
    val (again, _) = HealthRules.changed(listOf(sleep, hour.copy(count = 250)), "android-x", sent)
    assertEquals(listOf(250L), again.map { it.count })
  }

  @Test fun pausedItemsStayOnThePhone() {
    assertEquals(listOf(hour), HealthRules.outsidePause(listOf(sleep, hour), listOf(PauseWindow(4_000, 6_000))))
  }
}
