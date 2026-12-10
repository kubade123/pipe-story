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
    if (intent?.getBooleanExtra(Nudge.EXTRA_OPEN, false) == true) Nudge.openRequested = true
  }

  override fun onNewIntent(intent: Intent) {
    super.onNewIntent(intent)
    if (intent.getBooleanExtra(Nudge.EXTRA_OPEN, false)) Nudge.openRequested = true
  }
}
