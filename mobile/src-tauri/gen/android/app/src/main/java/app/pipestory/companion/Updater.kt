package app.pipestory.companion

import android.Manifest
import android.app.Activity
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInfo
import android.content.pm.PackageInstaller
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.provider.Settings
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import androidx.work.Constraints
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.Worker
import androidx.work.WorkerParameters
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest
import java.util.concurrent.TimeUnit

class UpdateException(val key: String, detail: String = "") : Exception(if (detail.isEmpty()) "i18n:phone.updates.err.$key" else "i18n:phone.updates.err.$key|" + JSONObject().put("detail", detail))

/** What `android-latest.json` says (docs/RELEASING.md). */
data class UpdateFeed(
  val versionCode: Long,
  val versionName: String,
  val url: String,
  val sha256: String,
  val signer: String,
  val packageName: String,
  val minSdk: Int,
  val notes: Map<String, String>,
  val pubDate: String?,
  val releaseUrl: String?,
) {
  fun toJson(): JSONObject {
    val n = JSONObject()
    notes.forEach { (k, v) -> n.put(k, v) }
    return JSONObject().put("version", versionName).put("version_code", versionCode).put("notes", n)
      .put("date", pubDate ?: JSONObject.NULL).put("url", releaseUrl ?: JSONObject.NULL)
  }
}

/**
 * Updates without the Play Store (0.9): the GitHub release feed of the chosen channel
 * (same channels as the desktop: preview, stable), checked when the app opens (at most
 * every 6 h) and once a day by WorkManager when the battery is not low. Nothing about the
 * user is sent: one GET of a public JSON file.
 *
 * Install: the APK is downloaded into the app's cache, its SHA-256 must equal the feed's,
 * it must be this package with a higher versionCode, and its signing certificate must be
 * the installed app's (and the one the feed names). Only then it goes to PackageInstaller,
 * and Android asks the user to confirm. The first time, Android also asks to allow
 * "Install unknown apps" for PipeStory.
 */
object Updater {
  const val FEED = "https://github.com/kubade123/pipe-story/releases/download/updates-%s/android-latest.json"
  val CHANNELS = listOf("preview", "stable")
  const val DEFAULT_CHANNEL = "preview"
  const val ACTION_INSTALLED = "app.pipestory.companion.UPDATE_STATUS"
  private const val OPEN_CHECK_MS = 6 * 3_600_000L
  private const val MAX_APK = 200L * 1024 * 1024

  // ------------------------------------------------------------ pure parts (unit tests) --

  private val HEX64 = Regex("^[0-9a-f]{64}$")

  /** "AB:CD:..." or "abcd..." -> 64 lowercase hex; else null. */
  fun normHex(s: String?): String? {
    val h = (s ?: "").replace(":", "").replace(" ", "").trim().lowercase()
    return if (HEX64.matches(h)) h else null
  }

  fun isNewer(remote: Long, installed: Long): Boolean = remote > installed

  fun parseFeed(text: String): UpdateFeed {
    val o = try { JSONObject(text) } catch (e: Exception) { throw UpdateException("feed") }
    val code = o.optLong("versionCode", o.optLong("version_code", -1))
    val url = o.optString("url", "")
    val sha = normHex(o.optString("sha256", ""))
    val signer = normHex(o.optString("signer_sha256", ""))
    if (code <= 0 || sha == null || signer == null || !url.startsWith("https://") && !url.startsWith("http://127.0.0.1")) throw UpdateException("feed")
    val notes = linkedMapOf<String, String>()
    o.optString("notes", "").takeIf { it.isNotBlank() }?.let { notes["en"] = it }
    o.keys().forEach { k -> if (k.startsWith("notes_")) o.optString(k, "").takeIf { it.isNotBlank() }?.let { notes[k.removePrefix("notes_")] = it } }
    return UpdateFeed(code, o.optString("version", code.toString()), url, sha, signer,
      o.optString("package", "app.pipestory.companion"), o.optInt("min_sdk", 26), notes,
      o.optString("pub_date", "").ifBlank { null }, o.optString("release_url", "").ifBlank { null })
  }

  /** Every check an APK must pass before PackageInstaller sees it; the error key or null. */
  fun verdict(feed: UpdateFeed, fileSha: String, apkPackage: String?, apkCode: Long, apkSigners: Set<String>,
              ownPackage: String, installedCode: Long, installedSigners: Set<String>): String? = when {
    normHex(fileSha) != feed.sha256 -> "hash"
    apkPackage != ownPackage || feed.packageName != ownPackage -> "package"
    !isNewer(apkCode, installedCode) || apkCode != feed.versionCode -> "older"
    apkSigners.isEmpty() || apkSigners != installedSigners || feed.signer !in apkSigners -> "signer"
    else -> null
  }

  fun channel(store: Store): String = store.prefs.getString("upd.channel", null)?.takeIf { it in CHANNELS } ?: DEFAULT_CHANNEL
  fun auto(store: Store): Boolean = store.prefs.getBoolean("upd.auto", true)

  fun feedUrl(store: Store): String {
    // tests only: a local feed (set through the test hook, adb-only property)
    val o = store.prefs.getString("upd.feed_override", null)
    if (o != null && TestHooks.enabled) return o.replace("{channel}", channel(store))
    return FEED.format(channel(store))
  }

  // ------------------------------------------------------------------ state --

  @Volatile var stage = "idle" // idle, downloading, verifying, verified, needs_permission, installing, error
  @Volatile var received = 0L
  @Volatile var total = 0L
  @Volatile var error: String? = null
  @Volatile private var apk: File? = null

  fun installedCode(ctx: Context): Long {
    val pi = ctx.packageManager.getPackageInfo(ctx.packageName, 0)
    return if (Build.VERSION.SDK_INT >= 28) pi.longVersionCode else @Suppress("DEPRECATION") pi.versionCode.toLong()
  }

  fun canInstall(ctx: Context): Boolean = ctx.packageManager.canRequestPackageInstalls()

  fun state(ctx: Context, store: Store): JSONObject {
    val avail = store.prefs.getString("upd.available", null)?.let { runCatching { JSONObject(it) }.getOrNull() }
      ?.takeIf { isNewer(it.optLong("version_code"), installedCode(ctx)) }
    val later = store.prefs.getLong("upd.later_until", 0) > System.currentTimeMillis() && store.prefs.getLong("upd.later_code", -1) == avail?.optLong("version_code")
    return JSONObject()
      .put("auto", auto(store)).put("channel", channel(store))
      .put("current", BuildConfig.VERSION_NAME).put("current_code", installedCode(ctx))
      .put("last_check_utc", store.prefs.getLong("upd.last_check_ms", 0).let { if (it > 0) Sync.isoUtc(it) else JSONObject.NULL })
      .put("last_error", store.prefs.getString("upd.last_error", null) ?: JSONObject.NULL)
      .put("available", avail ?: JSONObject.NULL).put("snoozed", later)
      .put("stage", stage).put("received", received).put("total", total).put("error", error ?: JSONObject.NULL)
      .put("can_install", canInstall(ctx)).put("install_status", store.prefs.getString("upd.install_status", null) ?: JSONObject.NULL)
  }

  // ------------------------------------------------------------------ check --

  private fun get(url: String, timeoutMs: Int = 20_000): HttpURLConnection {
    var u = URL(url)
    repeat(5) {
      val c = (u.openConnection() as HttpURLConnection).apply {
        connectTimeout = timeoutMs; readTimeout = timeoutMs; instanceFollowRedirects = false
        setRequestProperty("User-Agent", "PipeStory-Android")
      }
      val code = c.responseCode
      if (code in 300..399) {
        val loc = c.getHeaderField("Location") ?: throw UpdateException("network")
        c.disconnect()
        u = URL(u, loc)
        // GitHub sends downloads to its asset host over https; never downgrade to http
        if (u.protocol != "https" && !(u.protocol == "http" && u.host == "127.0.0.1")) throw UpdateException("network")
      } else if (code == 200) {
        return c
      } else {
        c.disconnect()
        throw UpdateException(if (code == 404) "feed" else "network")
      }
    }
    throw UpdateException("network")
  }

  /** One check of the feed. `manual`: Check now (allowed with automatic checks off). */
  fun check(ctx: Context, manual: Boolean): JSONObject {
    val store = Store(ctx)
    if (!manual && !auto(store)) return state(ctx, store)
    val e = store.prefs.edit().putLong("upd.last_check_ms", System.currentTimeMillis())
    try {
      val feed = parseFeed(get(feedUrl(store)).inputStream.bufferedReader().use { it.readText() })
      if (isNewer(feed.versionCode, installedCode(ctx)) && Build.VERSION.SDK_INT >= feed.minSdk) {
        e.putString("upd.available", feed.toJson().put("raw", JSONObject().put("url", feed.url).put("sha256", feed.sha256)
          .put("signer", feed.signer).put("package", feed.packageName)).toString())
      } else {
        e.remove("upd.available")
      }
      e.remove("upd.last_error").apply()
    } catch (x: UpdateException) {
      e.putString("upd.last_error", x.key).apply()
    } catch (x: Exception) {
      e.putString("upd.last_error", "network").apply()
    }
    return state(ctx, store)
  }

  fun checkIfDue(ctx: Context): JSONObject {
    val store = Store(ctx)
    val last = store.prefs.getLong("upd.last_check_ms", 0)
    return if (auto(store) && System.currentTimeMillis() - last > OPEN_CHECK_MS) check(ctx, false) else state(ctx, store)
  }

  // --------------------------------------------------------- download, verify --

  private fun feedOf(store: Store): UpdateFeed {
    val a = store.prefs.getString("upd.available", null)?.let { JSONObject(it) } ?: throw UpdateException("feed")
    val raw = a.getJSONObject("raw")
    return UpdateFeed(a.getLong("version_code"), a.optString("version"), raw.getString("url"), raw.getString("sha256"),
      raw.getString("signer"), raw.getString("package"), 26, emptyMap(), null, null)
  }

  fun sha256(f: File): String {
    val md = MessageDigest.getInstance("SHA-256")
    f.inputStream().use { input ->
      val buf = ByteArray(64 * 1024)
      while (true) { val n = input.read(buf); if (n < 0) break; md.update(buf, 0, n) }
    }
    return md.digest().joinToString("") { "%02x".format(it) }
  }

  fun certSha256(bytes: ByteArray): String = MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }

  @Suppress("DEPRECATION")
  fun signers(info: PackageInfo?): Set<String> {
    if (info == null) return emptySet()
    val sigs = if (Build.VERSION.SDK_INT >= 28) {
      val si = info.signingInfo ?: return emptySet()
      if (si.hasMultipleSigners()) si.apkContentsSigners else si.signingCertificateHistory
    } else info.signatures
    return (sigs ?: emptyArray()).map { certSha256(it.toByteArray()) }.toSet()
  }

  @Suppress("DEPRECATION")
  private fun flags() = if (Build.VERSION.SDK_INT >= 28) PackageManager.GET_SIGNING_CERTIFICATES else PackageManager.GET_SIGNATURES

  /** Download and verify (runs on the plugin's background thread). */
  fun download(ctx: Context) {
    val store = Store(ctx)
    error = null; received = 0; total = 0; stage = "downloading"
    try {
      val feed = feedOf(store)
      val dir = File(ctx.cacheDir, "updates").apply { mkdirs() }
      dir.listFiles()?.forEach { it.delete() }
      val f = File(dir, "PipeStory-${feed.versionCode}.apk")
      val c = get(feed.url, 60_000)
      total = c.contentLengthLong.takeIf { it > 0 } ?: 0
      if (total > MAX_APK) throw UpdateException("hash")
      c.inputStream.use { input ->
        f.outputStream().use { out ->
          val buf = ByteArray(64 * 1024)
          while (true) {
            val n = input.read(buf); if (n < 0) break
            out.write(buf, 0, n); received += n
            if (received > MAX_APK) throw UpdateException("hash")
          }
        }
      }
      stage = "verifying"
      val pm = ctx.packageManager
      val archive = pm.getPackageArchiveInfo(f.absolutePath, flags())
      val apkCode = if (archive == null) -1 else if (Build.VERSION.SDK_INT >= 28) archive.longVersionCode else @Suppress("DEPRECATION") archive.versionCode.toLong()
      val bad = verdict(feed, sha256(f), archive?.packageName, apkCode, signers(archive), ctx.packageName,
        installedCode(ctx), signers(pm.getPackageInfo(ctx.packageName, flags())))
      if (bad != null) {
        f.delete()
        throw UpdateException(bad)
      }
      apk = f
      stage = if (canInstall(ctx)) "verified" else "needs_permission"
    } catch (e: UpdateException) {
      stage = "error"; error = e.message
    } catch (e: Exception) {
      stage = "error"; error = UpdateException("network").message
    }
  }

  /** Hand the verified APK to PackageInstaller; Android shows its confirmation. */
  fun install(ctx: Context) {
    val f = apk ?: throw UpdateException("hash")
    if (!f.exists()) throw UpdateException("hash")
    if (!canInstall(ctx)) { stage = "needs_permission"; return }
    stage = "installing"
    Store(ctx).prefs.edit().remove("upd.install_status").apply()
    val pi = ctx.packageManager.packageInstaller
    val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL)
    params.setAppPackageName(ctx.packageName)
    val id = pi.createSession(params)
    pi.openSession(id).use { s ->
      s.openWrite("base.apk", 0, f.length()).use { out ->
        f.inputStream().use { it.copyTo(out) }
        s.fsync(out)
      }
      val i = Intent(ctx, UpdateReceiver::class.java).setAction(ACTION_INSTALLED).setPackage(ctx.packageName)
      val flags = PendingIntent.FLAG_UPDATE_CURRENT or (if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0)
      s.commit(PendingIntent.getBroadcast(ctx, id, i, flags).intentSender)
    }
  }

  fun openUnknownSources(activity: Activity) {
    activity.startActivity(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:${activity.packageName}")))
  }

  // ---------------------------------------------------------- daily, notify --

  fun schedule(ctx: Context) {
    val c = Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).setRequiresBatteryNotLow(true).build()
    val req = PeriodicWorkRequestBuilder<UpdateWorker>(24, TimeUnit.HOURS).setConstraints(c).build()
    WorkManager.getInstance(ctx).enqueueUniquePeriodicWork("pipestory-update", ExistingPeriodicWorkPolicy.KEEP, req)
  }

  fun unschedule(ctx: Context) {
    WorkManager.getInstance(ctx).cancelUniqueWork("pipestory-update")
  }

  /** A newer version than the one last announced: one notification (if allowed). */
  fun notifyIfNew(ctx: Context) {
    val store = Store(ctx)
    val a = store.prefs.getString("upd.available", null)?.let { JSONObject(it) } ?: return
    val code = a.optLong("version_code")
    if (store.prefs.getLong("upd.notified", -1) == code) return
    store.prefs.edit().putLong("upd.notified", code).apply()
    if (Build.VERSION.SDK_INT >= 33 && ContextCompat.checkSelfPermission(ctx, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) return
    val nm = ctx.getSystemService(NotificationManager::class.java)
    nm.createNotificationChannel(NotificationChannel("updates", I18n.text(store, "update_channel", "Updates"), NotificationManager.IMPORTANCE_LOW))
    val open = PendingIntent.getActivity(ctx, 2, Intent(ctx, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
    val n = NotificationCompat.Builder(ctx, "updates")
      .setSmallIcon(android.R.drawable.stat_sys_download_done)
      .setContentTitle(I18n.text(store, "update_title", "PipeStory {version} is available", "version" to a.optString("version")))
      .setContentText(I18n.text(store, "update_body", "Open PipeStory to see what's new and install it."))
      .setContentIntent(open).setAutoCancel(true).build()
    nm.notify(2, n)
  }
}

/** PackageInstaller's answer: show Android's confirmation, record the outcome. */
class UpdateReceiver : BroadcastReceiver() {
  override fun onReceive(ctx: Context, intent: Intent) {
    val status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)
    val store = Store(ctx)
    when (status) {
      PackageInstaller.STATUS_PENDING_USER_ACTION -> {
        @Suppress("DEPRECATION")
        val confirm = if (Build.VERSION.SDK_INT >= 33) intent.getParcelableExtra(Intent.EXTRA_INTENT, Intent::class.java) else intent.getParcelableExtra<Intent>(Intent.EXTRA_INTENT)
        store.prefs.edit().putString("upd.install_status", "confirm").apply()
        confirm?.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)?.let { ctx.startActivity(it) }
      }
      PackageInstaller.STATUS_SUCCESS -> store.prefs.edit().putString("upd.install_status", "done").apply()
      else -> {
        val m = intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE) ?: status.toString()
        Updater.stage = "error"
        Updater.error = UpdateException("install", m.take(120)).message
        store.prefs.edit().putString("upd.install_status", "failed").apply()
      }
    }
  }
}

class UpdateWorker(context: Context, params: WorkerParameters) : Worker(context, params) {
  override fun doWork(): Result {
    Updater.check(applicationContext, false)
    Updater.notifyIfNew(applicationContext)
    return Result.success()
  }
}
