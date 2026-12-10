package app.pipestory.companion

import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Matrix
import android.media.ExifInterface
import android.net.Uri
import android.os.Build
import android.util.Base64
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.File
import java.util.UUID

/**
 * 0.24 Share into PipeStory: Android's Share menu hands over a picture, some text or a link. The
 * picture is copied into the app's own storage right away, scaled down and re-encoded from pixels
 * only (so no location or camera data survives), and waits for the owner's confirmation (a small
 * sheet: which day, an optional caption). Nothing is queued before that. Only the app's own
 * storage and the PC the phone is paired with ever see it.
 */
object Share {
  const val MAX_EDGE = 2048
  private const val PREVIEW_EDGE = 360
  private const val MAX_TEXT = 5000

  /** The shared thing waiting for the sheet: `{id, kind: image|text, text?, preview?}`. */
  @Volatile private var pending: JSONObject? = null
  @Volatile private var job: Thread? = null

  private fun dir(store: Store) = File(store.queueDir.parentFile, "share").apply { mkdirs() }

  private fun clear(store: Store) { dir(store).listFiles()?.forEach { it.delete() } }

  /** From MainActivity: read a SEND intent (a no-op for any other intent). */
  fun accept(ctx: Context, intent: Intent?) {
    if (intent?.action != Intent.ACTION_SEND) return
    val store = Store(ctx)
    val type = intent.type ?: return
    val text = intent.getStringExtra(Intent.EXTRA_TEXT)?.trim().orEmpty()
    val subject = (intent.getStringExtra(Intent.EXTRA_SUBJECT) ?: intent.getStringExtra(Intent.EXTRA_TITLE))?.trim().orEmpty()
    val uri: Uri? = if (Build.VERSION.SDK_INT >= 33) intent.getParcelableExtra(Intent.EXTRA_STREAM, Uri::class.java)
      else @Suppress("DEPRECATION") intent.getParcelableExtra(Intent.EXTRA_STREAM)
    intent.action = null // not read twice (the window being recreated)
    clear(store)
    if (type.startsWith("image/") && uri != null) {
      val t = Thread {
        pending = try { image(ctx, store, uri, text) } catch (e: Exception) { null }
      }
      job = t
      t.start()
    } else if (type.startsWith("text/") && text.isNotEmpty()) {
      val body = if (subject.isNotEmpty() && !text.contains(subject)) "$subject\n$text" else text
      pending = JSONObject().put("id", UUID.randomUUID().toString()).put("kind", "text").put("text", body.take(MAX_TEXT))
    }
  }

  private fun image(ctx: Context, store: Store, uri: Uri, caption: String): JSONObject? {
    val cr = ctx.contentResolver
    val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
    cr.openInputStream(uri)?.use { BitmapFactory.decodeStream(it, null, bounds) }
    if (bounds.outWidth <= 0 || bounds.outHeight <= 0) return null
    var sample = 1
    while (maxOf(bounds.outWidth, bounds.outHeight) / (sample * 2) >= MAX_EDGE) sample *= 2
    val raw = cr.openInputStream(uri)?.use { BitmapFactory.decodeStream(it, null, BitmapFactory.Options().apply { inSampleSize = sample }) } ?: return null
    val turn = cr.openInputStream(uri)?.use {
      when (ExifInterface(it).getAttributeInt(ExifInterface.TAG_ORIENTATION, ExifInterface.ORIENTATION_NORMAL)) {
        ExifInterface.ORIENTATION_ROTATE_90 -> 90f
        ExifInterface.ORIENTATION_ROTATE_180 -> 180f
        ExifInterface.ORIENTATION_ROTATE_270 -> 270f
        else -> 0f
      }
    } ?: 0f
    val scale = minOf(1f, MAX_EDGE.toFloat() / maxOf(raw.width, raw.height))
    val m = Matrix().apply { postRotate(turn); postScale(scale, scale) }
    val turned = Bitmap.createBitmap(raw, 0, 0, raw.width, raw.height, m, true)
    // a picture with see-through parts (a PNG screenshot) goes onto white before it becomes a JPEG
    val flat = Bitmap.createBitmap(turned.width, turned.height, Bitmap.Config.ARGB_8888)
    Canvas(flat).apply { drawColor(Color.WHITE); drawBitmap(turned, 0f, 0f, null) }
    val id = UUID.randomUUID().toString()
    val f = File(dir(store), "$id.jpg")
    f.outputStream().use { flat.compress(Bitmap.CompressFormat.JPEG, 85, it) }
    val ps = minOf(1f, PREVIEW_EDGE.toFloat() / maxOf(flat.width, flat.height))
    val small = Bitmap.createScaledBitmap(flat, maxOf(1, (flat.width * ps).toInt()), maxOf(1, (flat.height * ps).toInt()), true)
    val bos = ByteArrayOutputStream()
    small.compress(Bitmap.CompressFormat.JPEG, 70, bos)
    return JSONObject().put("id", id).put("kind", "image").put("text", caption.take(140))
      .put("preview", "data:image/jpeg;base64," + Base64.encodeToString(bos.toByteArray(), Base64.NO_WRAP))
  }

  /** The thing waiting for the sheet (waits a moment for a picture still being prepared); null = none. */
  fun peek(): JSONObject? {
    job?.join(5000)
    return pending
  }

  fun drop(store: Store) {
    pending = null
    clear(store) // nothing the owner did not confirm stays on the phone
  }

  /**
   * The owner confirmed: queue it like any note (offline first). `day` is a story day, `caption`
   * the owner's own words. -> the note's id.
   */
  fun save(store: Store, id: String, day: String, caption: String): String {
    val p = pending
    require(p != null && p.optString("id") == id) { I18n.msg("share_gone") }
    val cap = caption.trim()
    val noteId = if (p.optString("kind") == "image") {
      val f = File(dir(store), "$id.jpg")
      require(f.exists()) { I18n.msg("share_gone") }
      Sync.queuePhoto(store, day, f, cap.take(140))
    } else {
      val body = if (cap.isEmpty()) p.optString("text") else p.optString("text") + "\n\n" + cap
      Sync.queueNote(store, "text", day, body.take(MAX_TEXT), null, null)
    }
    pending = null
    return noteId
  }
}
