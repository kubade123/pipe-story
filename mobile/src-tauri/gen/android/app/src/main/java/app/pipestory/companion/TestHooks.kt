package app.pipestory.companion

/**
 * End-to-end tests drive the published release APK. Two hooks exist only for that, and
 * only when someone with adb shell access set `adb shell setprop debug.pipestory.test 1`
 * (debug.* properties are writable by the shell user, not by apps): WebView DevTools
 * (how the test reads and taps the screen) and `simulateDay`. Debug builds always have them.
 */
object TestHooks {
  val enabled: Boolean by lazy {
    BuildConfig.DEBUG || try {
      val p = Runtime.getRuntime().exec(arrayOf("getprop", "debug.pipestory.test"))
      p.inputStream.bufferedReader().use { it.readText() }.trim() == "1"
    } catch (e: Exception) {
      false
    }
  }
}
