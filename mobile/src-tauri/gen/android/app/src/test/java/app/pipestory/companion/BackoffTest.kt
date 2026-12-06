package app.pipestory.companion

import org.junit.Assert.assertEquals
import org.junit.Test

/** A PC that does not answer is probed again after 5 s, 10 s, 20 s ... never more often than every 5 minutes. */
class BackoffTest {
  @Test fun growsThenStopsAtFiveMinutes() {
    assertEquals(0L, Backoff.delayMs(0))
    assertEquals(listOf(5_000L, 10_000L, 20_000L, 40_000L), (1..4).map { Backoff.delayMs(it) })
    assertEquals(300_000L, Backoff.delayMs(7))
    assertEquals(300_000L, Backoff.delayMs(1000))
  }
}
