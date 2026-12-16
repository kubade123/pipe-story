package app.pipestory.companion

import android.app.Activity
import android.os.Bundle
import android.widget.TextView

/** What Health Connect's "why does this app ask?" link opens (Android requires it). */
class HealthRationaleActivity : Activity() {
  override fun onCreate(savedInstanceState: Bundle?) {
    super.onCreate(savedInstanceState)
    val pad = (24 * resources.displayMetrics.density).toInt()
    setContentView(TextView(this).apply {
      setPadding(pad, pad * 2, pad, pad)
      textSize = 17f
      text = I18n.text(Store(this@HealthRationaleActivity), "health_why",
        "PipeStory reads your sleep times and step counts only to tell them in your own story. They go to your paired PC and nowhere else from the phone.")
    })
  }
}
