package app.pipestory.companion

import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.format.DateTimeParseException

/** Story days (docs/NOTES_FORMAT.md §3): real dates only, and the PC's day start. */
object Days {
  private val SHAPE = Regex("^\\d{4}-\\d{2}-\\d{2}$")

  /** A real calendar day as YYYY-MM-DD: `2026-13-45` and `2026-02-30` are refused. */
  fun valid(s: String): Boolean {
    if (!SHAPE.matches(s)) return false
    return try { LocalDate.parse(s); true } catch (e: DateTimeParseException) { false }
  }

  /** "HH:MM" -> minutes after midnight; anything else -> the default 04:00. */
  fun startMinutes(hhmm: String?): Int {
    val m = Regex("^(\\d{1,2}):(\\d{2})$").find(hhmm?.trim() ?: "") ?: return 240
    val (h, min) = m.destructured
    val v = h.toInt() * 60 + min.toInt()
    return if (h.toInt() in 0..23 && min.toInt() in 0..59) v else 240
  }

  /** The story day of a moment: local time minus the day start (01:30 on the 28th -> the 27th). */
  fun storyDay(ms: Long, dayStart: String?, zone: ZoneId = ZoneId.systemDefault()): String =
    Instant.ofEpochMilli(ms - startMinutes(dayStart) * 60_000L).atZone(zone).toLocalDate().toString()
}
