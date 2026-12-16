package app.pipestory.companion

import android.app.PendingIntent
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.result.IntentSenderRequest
import androidx.activity.result.contract.ActivityResultContracts

/**
 * Shows Google's own consent screen for the relay's Drive scope (the PendingIntent AuthorizationClient
 * returned) and hands the answer back to the plugin's `relayConnect`. No UI of its own.
 */
class ConsentActivity : ComponentActivity() {
  private val launcher = registerForActivityResult(ActivityResultContracts.StartIntentSenderForResult()) { r ->
    setResult(r.resultCode, r.data)
    finish()
  }

  override fun onCreate(savedInstanceState: Bundle?) {
    super.onCreate(savedInstanceState)
    if (savedInstanceState != null) return // recreated while Google's screen is up: its answer still comes here
    @Suppress("DEPRECATION")
    val pi: PendingIntent? = if (Build.VERSION.SDK_INT >= 33) intent.getParcelableExtra(EXTRA, PendingIntent::class.java) else intent.getParcelableExtra(EXTRA)
    if (pi == null) { setResult(RESULT_CANCELED); finish(); return }
    launcher.launch(IntentSenderRequest.Builder(pi.intentSender).build())
  }

  companion object { const val EXTRA = "consent" }
}
