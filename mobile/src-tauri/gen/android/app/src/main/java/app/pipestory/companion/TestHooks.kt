package app.pipestory.companion

/**
 * Hooks for the end-to-end tests: WebView DevTools (how the test reads and taps the
 * screen), `simulateDay` and a local update feed. Debug builds always have them. A
 * release build has them only when it was built for CI's emulator tests
 * (`PIPESTORY_TEST_HOOKS=1`, android.yml) and someone with adb shell access set
 * `adb shell setprop debug.pipestory.test 1`. The published APK (release.yml) is built
 * without that flag, so it has no way to turn them on.
 */
object TestHooks {
  val enabled: Boolean by lazy {
    BuildConfig.DEBUG || BuildConfig.TEST_HOOKS && try {
      val p = Runtime.getRuntime().exec(arrayOf("getprop", "debug.pipestory.test"))
      p.inputStream.bufferedReader().use { it.readText() }.trim() == "1"
    } catch (e: Exception) {
      false
    }
  }
}
