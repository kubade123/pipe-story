package app.pipestory.companion

import android.app.Activity
import android.view.HapticFeedbackConstants
import android.widget.Toast
import java.lang.ref.WeakReference

/**
 * 0.24 a short toast and a tap of vibration when a note is saved, queued or uploaded (a setting in
 * Settings, on by default). Only while the app is open: a sync running in the background says
 * nothing. The text is the UI's, in its language (`setStrings`).
 */
object Feedback {
  private var current: WeakReference<Activity>? = null

  fun resumed(a: Activity) { current = WeakReference(a) }
  fun paused(a: Activity) { if (current?.get() === a) current = null }

  /** `key` is a setStrings key; `fallback` is English until the UI has handed the text over. */
  fun show(store: Store, key: String, fallback: String) {
    if (!store.feedback) return
    toast(I18n.text(store, key, fallback), haptic = true)
  }

  /** A note was saved on the phone: sent at once when the PC is there, else it waits in the queue. */
  fun saved(store: Store) {
    if (store.paired && PcState.peek(store) != null) show(store, "fb_saved", "Note saved")
    else show(store, "fb_queued", "Saved on your phone. It goes to the PC when it is on.")
  }

  fun uploaded(store: Store, count: Int) {
    if (count > 0) show(store, "fb_uploaded", "Sent to your PC")
  }

  /** A message the screen asked for (pull to refresh with the PC off): never switched off. */
  fun toast(text: String, haptic: Boolean = false) {
    val a = current?.get() ?: return
    a.runOnUiThread {
      Toast.makeText(a.applicationContext, text, Toast.LENGTH_SHORT).show()
      if (haptic) a.window?.decorView?.performHapticFeedback(HapticFeedbackConstants.CONFIRM)
    }
  }
}
