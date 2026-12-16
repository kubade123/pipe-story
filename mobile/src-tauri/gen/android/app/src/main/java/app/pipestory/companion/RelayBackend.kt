package app.pipestory.companion

import java.io.File

/** One blob in the relay: its relay path, and a token that changes whenever the blob does (Drive `modifiedTime`). */
data class RelayEntry(val path: String, val version: String, val size: Long = 0L)

/**
 * Why a relay cycle stopped, as one plain line for the Sync screen (docs/RELAY.md §9/§10). The text is an
 * `i18n:phone.err.relay_*` key the web UI translates.
 */
/** `consent`: Google needs the owner to agree again (only then is the phone's sign-in dropped). */
class RelayException(val kind: Kind, detail: String? = null, val consent: Boolean = false) : Exception(detail ?: kind.name) {
  enum class Kind { OFFLINE, SIGN_IN, DRIVE_FULL, NOT_GOOGLE, KEY_CHANGED, FAILED }

  val plain: String
    get() = when (kind) {
      Kind.OFFLINE -> I18n.msg("relay_offline")
      Kind.SIGN_IN -> I18n.msg("relay_sign_in")
      Kind.DRIVE_FULL -> I18n.msg("relay_full")
      Kind.NOT_GOOGLE -> I18n.msg("relay_not_google")
      Kind.KEY_CHANGED -> I18n.msg("relay_key_changed")
      Kind.FAILED -> I18n.msg("relay_failed", "error" to (message ?: "").take(120))
    }
}

/**
 * Where the relay's blobs live (docs/RELAY.md §1/§3). The phone only creates outbox blobs and reads
 * published ones; it never deletes (the PC's delete of an outbox blob is the acknowledgement).
 */
interface RelayBackend {
  /** Every blob (one Drive `files.list`); unknown paths are ignored by the caller. */
  fun list(): List<RelayEntry>
  /** A blob's bytes, null if it is gone. */
  fun get(path: String): ByteArray?
  /** A new blob (outbox names are random, so this never overwrites). */
  fun create(path: String, bytes: ByteArray)
}

/**
 * The `folder` backend: relay paths as files under a folder. JVM tests use it as the fake Drive (it is
 * also what a PC writes with the folder backend, so a test can play the PC with it).
 */
class FolderBackend(private val root: File) : RelayBackend {
  override fun list(): List<RelayEntry> =
    root.walkTopDown().filter { it.isFile && !it.name.endsWith(".tmp") }.map {
      RelayEntry(it.relativeTo(root).invariantSeparatorsPath, "${it.lastModified()}-${it.length()}-${it.hashCode()}-${sum(it)}", it.length())
    }.toList()

  // a content hash in the version: two writes within one clock tick still look different
  private fun sum(f: File): String = java.security.MessageDigest.getInstance("SHA-256").digest(f.readBytes()).take(6).joinToString("") { "%02x".format(it) }

  override fun get(path: String): ByteArray? = File(root, safe(path)).takeIf { it.isFile }?.readBytes()

  override fun create(path: String, bytes: ByteArray) {
    val f = File(root, safe(path))
    f.parentFile?.mkdirs()
    writeAtomic(f, bytes)
  }

  /** What the PC does after applying an outbox blob (tests). */
  fun delete(path: String) { File(root, safe(path)).delete() }

  private fun safe(path: String): String {
    require(path.split('/').none { it.isEmpty() || it == "." || it == ".." }) { "bad relay path" }
    return path
  }
}
