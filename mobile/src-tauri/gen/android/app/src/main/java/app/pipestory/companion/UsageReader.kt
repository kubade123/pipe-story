package app.pipestory.companion

import android.app.AppOpsManager
import android.app.usage.UsageEvents
import android.app.usage.UsageStatsManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Process
import java.security.MessageDigest

/** One foreground app session. Times are UTC epoch milliseconds. */
data class Session(val pkg: String, val label: String?, val start: Long, val end: Long) {
  fun id(deviceId: String): String =
    MessageDigest.getInstance("SHA-1").digest("$deviceId|$pkg|$start".toByteArray()).joinToString("") { "%02x".format(it) }
}

/**
 * Foreground app sessions from UsageStatsManager (Usage Access). Only package names,
 * launcher labels and times: never notification content, text, URLs or titles.
 */
object UsageReader {
  private const val MIN_MS = 5_000L
  private const val MERGE_GAP_MS = 2_000L
  private const val MAX_BACK_MS = 7L * 24 * 3600 * 1000

  fun hasAccess(context: Context): Boolean {
    val ops = context.getSystemService(Context.APP_OPS_SERVICE) as AppOpsManager
    val mode = if (Build.VERSION.SDK_INT >= 29) {
      ops.unsafeCheckOpNoThrow(AppOpsManager.OPSTR_GET_USAGE_STATS, Process.myUid(), context.packageName)
    } else {
      @Suppress("DEPRECATION")
      ops.checkOpNoThrow(AppOpsManager.OPSTR_GET_USAGE_STATS, Process.myUid(), context.packageName)
    }
    return mode == AppOpsManager.MODE_ALLOWED
  }

  /** Launchers, System UI, keyboards and PipeStory itself are never characters. */
  fun skip(context: Context, pkg: String): Boolean {
    if (pkg == context.packageName || pkg == "com.android.systemui" || pkg == "android") return true
    if (pkg.contains("launcher") || pkg.contains("inputmethod") || pkg.endsWith(".honeyboard")) return true
    if (pkg == "com.google.android.apps.nexuslauncher" || pkg == "com.miui.home" || pkg.contains("permissioncontroller")) return true
    return homePackages(context).contains(pkg)
  }

  /** The launcher in use. Not every app with a HOME activity: on AOSP the Settings app
   *  has one (FallbackHome) and would vanish from the story. */
  private fun homePackages(context: Context): Set<String> {
    val i = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_HOME)
    @Suppress("DEPRECATION")
    val home = context.packageManager.resolveActivity(i, PackageManager.MATCH_DEFAULT_ONLY)?.activityInfo?.packageName
    return setOfNotNull(home?.takeIf { it != "android" && it != "com.android.settings" })
  }

  fun label(context: Context, pkg: String): String? = try {
    val pm = context.packageManager
    @Suppress("DEPRECATION")
    pm.getApplicationLabel(pm.getApplicationInfo(pkg, 0)).toString().take(60)
  } catch (e: PackageManager.NameNotFoundException) {
    null
  }

  /**
   * Sessions that ended in [from, to). Returns the sessions and where the next read
   * should start (the start of a session still open at `to`, else `to`).
   */
  fun read(context: Context, fromMs: Long, toMs: Long): Pair<List<Session>, Long> {
    val from = maxOf(fromMs, toMs - MAX_BACK_MS)
    val usm = context.getSystemService(Context.USAGE_STATS_SERVICE) as UsageStatsManager
    val events = usm.queryEvents(from, toMs)
    val ev = UsageEvents.Event()
    val raw = mutableListOf<Session>()
    var cur: String? = null
    var curStart = 0L
    fun close(t: Long) {
      val p = cur ?: return
      if (t > curStart) raw.add(Session(p, null, curStart, t))
      cur = null
    }
    while (events.hasNextEvent()) {
      events.getNextEvent(ev)
      val t = ev.timeStamp
      when (ev.eventType) {
        UsageEvents.Event.ACTIVITY_RESUMED -> {
          if (cur != ev.packageName) {
            close(t)
            cur = ev.packageName
            curStart = t
          }
        }
        UsageEvents.Event.ACTIVITY_PAUSED, UsageEvents.Event.ACTIVITY_STOPPED -> if (cur == ev.packageName) close(t)
        UsageEvents.Event.SCREEN_NON_INTERACTIVE, UsageEvents.Event.KEYGUARD_SHOWN -> close(t)
      }
    }
    val next = if (cur != null) curStart else toMs
    // neighbours of the same app a moment apart are one session
    val merged = mutableListOf<Session>()
    for (s in raw.sortedBy { it.start }) {
      val last = merged.lastOrNull()
      if (last != null && last.pkg == s.pkg && s.start - last.end <= MERGE_GAP_MS) {
        merged[merged.size - 1] = last.copy(end = maxOf(last.end, s.end))
      } else merged.add(s)
    }
    val labels = HashMap<String, String?>()
    val out = merged.filter { it.end - it.start >= MIN_MS && !skip(context, it.pkg) }
      .map { it.copy(label = labels.getOrPut(it.pkg) { label(context, it.pkg) }) }
    return out to next
  }
}
