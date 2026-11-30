package app.pipestory.companion

import android.os.Bundle
import android.webkit.WebView
import androidx.activity.enableEdgeToEdge

class MainActivity : TauriActivity() {
  override fun onCreate(savedInstanceState: Bundle?) {
    enableEdgeToEdge()
    if (TestHooks.enabled) WebView.setWebContentsDebuggingEnabled(true)
    super.onCreate(savedInstanceState)
  }
}
