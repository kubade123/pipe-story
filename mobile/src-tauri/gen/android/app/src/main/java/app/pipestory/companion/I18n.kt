package app.pipestory.companion

import org.json.JSONObject

/**
 * Messages for the screens travel as `i18n:<key>|<json values>` and are translated by
 * the web UI (pipeline/pipestory/locales/<code>.json, docs/I18N.md), so Kotlin keeps no
 * text of its own. Text Android shows itself (the episode notification, the QR prompt)
 * is handed over by the UI in the chosen language (`setStrings`) and kept in prefs.
 */
object I18n {
  fun msg(key: String, vararg values: Pair<String, Any?>): String =
    "i18n:phone.err.$key" + if (values.isEmpty()) "" else "|" + JSONObject(values.toMap()).toString()

  /** A string the UI handed over, with `{name}` values filled in; English if none yet. */
  fun text(store: Store, key: String, fallback: String, vararg values: Pair<String, Any?>): String {
    var s = store.prefs.getString("i18n.$key", null) ?: fallback
    for ((k, v) in values) s = s.replace("{$k}", v?.toString() ?: "")
    return s
  }
}
