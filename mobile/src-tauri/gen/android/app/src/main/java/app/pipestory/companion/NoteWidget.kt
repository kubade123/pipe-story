package app.pipestory.companion

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.widget.RemoteViews

/**
 * 0.24 home-screen widget (2x1): two buttons, "Record note" (opens straight into voice recording)
 * and "Write note" (opens the text note). The owner puts it on the home screen; it shows nothing
 * but the two buttons. The text follows the app's language (`setStrings`).
 */
class NoteWidget : AppWidgetProvider() {
  override fun onUpdate(ctx: Context, mgr: AppWidgetManager, ids: IntArray) {
    for (id in ids) mgr.updateAppWidget(id, views(ctx))
  }

  companion object {
    const val EXTRA_NOTE = "pipestory.widget_note"
    /** The tap, until the UI has taken it: "record" or "text". */
    @Volatile var requested: String? = null

    /** The language changed: draw the buttons again. */
    fun refresh(ctx: Context) {
      val mgr = AppWidgetManager.getInstance(ctx)
      val ids = mgr.getAppWidgetIds(ComponentName(ctx, NoteWidget::class.java))
      if (ids.isNotEmpty()) for (id in ids) mgr.updateAppWidget(id, views(ctx))
    }

    private fun views(ctx: Context): RemoteViews {
      val store = Store(ctx)
      val v = RemoteViews(ctx.packageName, R.layout.widget_note)
      v.setTextViewText(R.id.widget_record, I18n.text(store, "widget_record", "Record note"))
      v.setTextViewText(R.id.widget_write, I18n.text(store, "widget_write", "Write note"))
      v.setOnClickPendingIntent(R.id.widget_record, open(ctx, "record", 41))
      v.setOnClickPendingIntent(R.id.widget_write, open(ctx, "text", 42))
      return v
    }

    private fun open(ctx: Context, what: String, code: Int): PendingIntent =
      PendingIntent.getActivity(
        ctx, code, Intent(ctx, MainActivity::class.java).putExtra(EXTRA_NOTE, what).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
      )
  }
}
