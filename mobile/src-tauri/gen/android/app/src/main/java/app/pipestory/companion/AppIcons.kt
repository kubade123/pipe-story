package app.pipestory.companion

import android.content.Context
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.Canvas
import android.util.Base64
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.security.MessageDigest

/**
 * 0.10 (desktop 0.12): the launcher icon of each phone app PipeStory saw, so the PC's
 * Stats page and lists show the real icon instead of a letter. Rendered here as a small
 * PNG and sent to the paired PC only (POST /v1/icons over the pinned TLS connection),
 * once per package; sent again only when the icon changed (another SHA-256). Nothing
 * else leaves the phone, and nothing goes anywhere but the paired PC.
 */
object AppIcons {
  const val SIZE = 96
  private const val BATCH = 12
  private const val MAX_PER_SYNC = 60
  private const val RECHECK_MS = 24L * 3600 * 1000
  private const val MAX_BYTES = 60 * 1024

  /** Remember the packages seen in usage (their icons are sent on the next sync). */
  fun remember(store: Store, pkgs: Collection<String>) {
    if (pkgs.isEmpty()) return
    val seen = store.iconPackages
    if (seen.containsAll(pkgs)) return
    store.iconPackages = seen + pkgs
  }

  /** A package's launcher icon as a SIZE x SIZE PNG (adaptive icons included); null when not installed. */
  fun render(context: Context, pkg: String): ByteArray? = try {
    val d = context.packageManager.getApplicationIcon(pkg)
    val bmp = Bitmap.createBitmap(SIZE, SIZE, Bitmap.Config.ARGB_8888)
    d.setBounds(0, 0, SIZE, SIZE)
    d.draw(Canvas(bmp))
    val out = ByteArrayOutputStream()
    bmp.compress(Bitmap.CompressFormat.PNG, 100, out)
    bmp.recycle()
    out.toByteArray().takeIf { it.size <= MAX_BYTES }
  } catch (e: PackageManager.NameNotFoundException) {
    null
  } catch (e: RuntimeException) {
    null
  }

  fun sha256(b: ByteArray): String = MessageDigest.getInstance("SHA-256").digest(b).joinToString("") { "%02x".format(it) }

  /**
   * What is new or changed since the last send, at most MAX_PER_SYNC. A package whose
   * icon was sent is looked at again once a day (an app update can change it).
   */
  fun pending(context: Context, store: Store, now: Long = System.currentTimeMillis()): List<JSONObject> {
    val sent = store.iconsSent
    val checked = store.iconsChecked
    val out = mutableListOf<JSONObject>()
    for (pkg in store.iconPackages.sorted()) {
      if (out.size >= MAX_PER_SYNC) break
      if (sent.has(pkg) && now - checked.optLong(pkg, 0) < RECHECK_MS) continue
      val png = render(context, pkg)
      checked.put(pkg, now)
      if (png == null) continue
      val sha = sha256(png)
      if (sent.optString(pkg) == sha) continue
      out.add(JSONObject().put("package", pkg).put("label", UsageReader.label(context, pkg) ?: JSONObject.NULL)
        .put("sha256", sha).put("png_b64", Base64.encodeToString(png, Base64.NO_WRAP)))
    }
    store.iconsChecked = checked
    return out
  }

  /** Send new or changed icons. A PC older than desktop 0.12 has no /v1/icons: then nothing happens. */
  fun sync(context: Context, store: Store, client: PinnedClient): Int {
    if (store.iconPackages.isEmpty()) return 0
    try {
      if (!store.iconsListed) {
        // after (re)pairing: what this PC already has is not sent again
        val have = client.call("GET", "/v1/icons", store.token).optJSONObject("icons") ?: JSONObject()
        val sent = store.iconsSent
        have.keys().forEach { sent.put(it, have.optString(it)) }
        store.iconsSent = sent
        store.iconsListed = true
      }
      val todo = pending(context, store)
      var stored = 0
      for (chunk in todo.chunked(BATCH)) {
        val r = client.call("POST", "/v1/icons", store.token, JSONObject().put("icons", JSONArray(chunk)), timeoutMs = 30000)
        stored += r.optInt("stored", 0)
        val sent = store.iconsSent
        chunk.forEach { sent.put(it.getString("package"), it.getString("sha256")) }
        store.iconsSent = sent
      }
      return stored
    } catch (e: SyncException) {
      if (e.code == 404) return 0 // an older PC
      throw e
    }
  }
}
