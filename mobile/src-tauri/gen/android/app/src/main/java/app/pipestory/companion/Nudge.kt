package app.pipestory.companion

import android.Manifest
import android.app.AlarmManager
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import java.time.ZoneId
import java.time.ZonedDateTime

/**
 * 0.17 daily nudge: one notification a day at the time chosen in Settings (default 21:00,
 * can be off): "Your story for today is ready". A tap opens today's episode. The alarm is
 * inexact (no special permission) and re-armed after every firing and after a reboot.
 * The text comes from the UI's language (`setStrings`), like the other notifications.
 */
object Nudge {
  const val EXTRA_OPEN = "pipestory.open_today"
  private const val CHANNEL = "nudge"
  private const val ID = 3

  /** The tap on the notification, until the UI has taken it. */
  @Volatile var openRequested = false

  fun parse(hhmm: String): Pair<Int, Int>? {
    val m = Regex("^(\\d{1,2}):(\\d{2})$").matchEntire(hhmm.trim()) ?: return null
    val h = m.groupValues[1].toInt()
    val min = m.groupValues[2].toInt()
    return if (h < 24 && min < 60) h to min else null
  }

  /** The next time `hhmm` happens after `now` (today if still ahead, else tomorrow). */
  fun nextAt(now: ZonedDateTime, hhmm: String): ZonedDateTime {
    val (h, m) = parse(hhmm) ?: (21 to 0)
    val today = now.withHour(h).withMinute(m).withSecond(0).withNano(0)
    return if (today.isAfter(now)) today else today.plusDays(1)
  }

  private fun pending(ctx: Context): PendingIntent =
    PendingIntent.getBroadcast(ctx, 3, Intent(ctx, NudgeReceiver::class.java).setPackage(ctx.packageName), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)

  fun schedule(ctx: Context) {
    val store = Store(ctx)
    val am = ctx.getSystemService(AlarmManager::class.java)
    if (!store.nudge) {
      am.cancel(pending(ctx))
      return
    }
    val at = nextAt(ZonedDateTime.now(ZoneId.systemDefault()), store.nudgeTime)
    am.setAndAllowWhileIdle(AlarmManager.RTC, at.toInstant().toEpochMilli(), pending(ctx))
  }

  fun show(ctx: Context) {
    val store = Store(ctx)
    if (Build.VERSION.SDK_INT >= 33 && ContextCompat.checkSelfPermission(ctx, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) return
    val nm = ctx.getSystemService(NotificationManager::class.java)
    nm.createNotificationChannel(NotificationChannel(CHANNEL, I18n.text(store, "nudge_channel", "Daily reminder"), NotificationManager.IMPORTANCE_DEFAULT))
    val open = PendingIntent.getActivity(
      ctx, 3, Intent(ctx, MainActivity::class.java).putExtra(EXTRA_OPEN, true).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
      PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
    )
    val n = NotificationCompat.Builder(ctx, CHANNEL)
      .setSmallIcon(android.R.drawable.ic_menu_agenda)
      .setContentTitle(I18n.text(store, "nudge_title", "Your story for today is ready"))
      .setContentIntent(open).setAutoCancel(true).build()
    nm.notify(ID, n)
  }
}

/** The alarm: show the notification, arm tomorrow's. */
class NudgeReceiver : BroadcastReceiver() {
  override fun onReceive(ctx: Context, intent: Intent) {
    if (Store(ctx).nudge) Nudge.show(ctx)
    Nudge.schedule(ctx)
  }
}

/** Alarms do not survive a reboot. */
class NudgeBootReceiver : BroadcastReceiver() {
  override fun onReceive(ctx: Context, intent: Intent) {
    if (intent.action == Intent.ACTION_BOOT_COMPLETED) Nudge.schedule(ctx)
  }
}
