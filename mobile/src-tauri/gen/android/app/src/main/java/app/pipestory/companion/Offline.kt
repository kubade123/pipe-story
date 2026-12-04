package app.pipestory.companion

import java.text.SimpleDateFormat
import java.util.Calendar
import java.util.Locale
import java.util.TimeZone

/**
 * 0.21.2 the phone works without the PC. A sync keeps on the phone everything the screens read:
 * episodes (all parts and modes), the owner's photos, a day's notes with each voice note's words and
 * audio, the Stats pages and their icons. The screens read the stored copy first. Photos and audio
 * are the big ones: only the last [KEEP_DAYS] days are kept; older ones are fetched when opened
 * (and dropped again by a later sync). Episodes, text, words and Stats pages are small and all stay.
 * A failed sync never removes what is stored.
 */
object Offline {
  const val KEEP_DAYS = 60

  /** `yyyy-MM-dd` of the first day whose photos and audio are kept (today minus [KEEP_DAYS]). */
  fun cutoff(nowMs: Long, days: Int = KEEP_DAYS): String {
    val c = Calendar.getInstance().apply { timeInMillis = nowMs; add(Calendar.DAY_OF_YEAR, -days) }
    return SimpleDateFormat("yyyy-MM-dd", Locale.US).apply { timeZone = c.timeZone }.format(c.time)
  }

  fun trim(store: Store, nowMs: Long = System.currentTimeMillis()) {
    val cutoff = cutoff(nowMs)
    Photos.trim(store, cutoff)
    Notes.trimAudio(store, cutoff)
  }
}
