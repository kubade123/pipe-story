package app.pipestory.companion

import android.content.Intent
import android.os.Bundle
import android.webkit.WebView
import androidx.activity.enableEdgeToEdge

class MainActivity : TauriActivity() {
  override fun onCreate(savedInstanceState: Bundle?) {
    enableEdgeToEdge()
    if (TestHooks.enabled) WebView.setWebContentsDebuggingEnabled(true)
    super.onCreate(savedInstanceState)
    take(intent)
  }

  override fun onNewIntent(intent: Intent) {
    super.onNewIntent(intent)
    take(intent)
  }

  // the daily reminder, the home-screen widget and the Share menu all open this activity
  private fun take(i: Intent?) {
    if (i == null) return
    if (i.getBooleanExtra(Nudge.EXTRA_OPEN, false)) Nudge.openRequested = true
    if (i.getBooleanExtra(RecordService.EXTRA_OPEN, false)) Recording.openRequested = true
    i.getStringExtra(NoteWidget.EXTRA_NOTE)?.let { NoteWidget.requested = it }
    Share.accept(applicationContext, i)
  }

  override fun onResume() {
    super.onResume()
    Feedback.resumed(this)
  }

  override fun onPause() {
    Feedback.paused(this)
    super.onPause()
  }
}
