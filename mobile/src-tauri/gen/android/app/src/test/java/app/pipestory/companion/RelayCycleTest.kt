package app.pipestory.companion

import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Before
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.nio.file.Files
import java.util.Base64

/**
 * The phone's relay cycle against a fake Drive (the `folder` backend), with the test playing the PC:
 * outbox blobs (same calls, §5 edits), manifest diffing, applying published entries, the ready marker.
 */
class RelayCycleTest {
  private val root: File = Files.createTempDirectory("relay").toFile()
  private val drive = FolderBackend(File(root, "drive"))
  private val key = RelayKey(ByteArray(32) { it.toByte() })

  private inner class Home : RelayHome {
    override val deviceId = "android-0123456789abcdef"
    override val queueDir = File(root, "queue").apply { mkdirs() }
    override val failedDir = File(root, "failed").apply { mkdirs() }
    override val episodesDir = File(root, "episodes").apply { mkdirs() }
    override val statsDir = File(root, "stats").apply { mkdirs() }
    override val todosDir = File(root, "todos").apply { mkdirs() }
    override var music = true
    override var health = true
    var state = JSONObject()
    val pauses = mutableListOf<JSONObject>()
    val ready = mutableListOf<JSONObject>()
    override fun loadState() = JSONObject(state.toString())
    override fun saveState(s: JSONObject) { state = JSONObject(s.toString()) }
    override fun adoptPause(answer: JSONObject) { pauses.add(answer) }
    override fun episodeReady(ready: JSONObject) { this.ready.add(ready) }
    fun enqueue(name: String, body: JSONObject) = File(queueDir, "$name.json").writeText(body.toString())
  }

  private val home = Home()
  private fun cycle(now: Long = 1_000L) = RelayCycle(drive, key, home).run(now)

  @After fun clean() { root.deleteRecursively() }

  /** The PC has run once with this key (an empty manifest): the phone may send. */
  @Before fun pcUp() = publishManifest()

  // --------------------------------------------------------------- the PC --

  private fun outbox(): List<Pair<String, JSONObject>> = drive.list().filter { it.path.startsWith("outbox/") }
    .map { it.path to JSONObject(String(key.open(it.path, drive.get(it.path)!!))) }

  private val manifest = JSONObject()

  private fun publish(label: String, doc: JSONObject, sha: String = doc.toString().hashCode().toString()) {
    val name = key.name("pub:$label")
    drive.create("published/$name", key.seal("published/$name", doc.toString().toByteArray()))
    manifest.put(label, JSONObject().put("name", name).put("sha256", sha).put("size", 1))
  }

  private fun publishManifest(keyId: String = key.keyIdHex) {
    val p = key.published("manifest")
    val doc = JSONObject().put("v", 1).put("pc_id", "pc").put("pc_name", "Desk").put("key_id", keyId).put("generated_ms", 1).put("entries", manifest)
    drive.create(p, key.seal(p, doc.toString().toByteArray()))
  }

  private fun publishReady(at: Long, title: String) {
    val p = key.published("ready")
    drive.create(p, key.seal(p, JSONObject().put("date", "2026-12-15").put("episode_id", "2026-12-15").put("title", title).put("at_ms", at).toString().toByteArray()))
  }

  // ---------------------------------------------------------------- outbox --

  @Test fun queueGoesOutAsTheSameCallsAndEdits() {
    val usage = JSONObject().put("batch_id", "b-1").put("events", JSONArray().put(JSONObject().put("id", "e1").put("package", "x").put("start_ms", 1).put("end_ms", 9000)))
    home.enqueue("usage-1-b-1", usage)
    home.enqueue("todo-td-a1", JSONObject().put("id", "td-a1").put("status", "done").put("updated_ms", 500))
    home.enqueue("fb-side-2026-12-14", JSONObject().put("kind", "side").put("date", "2026-12-14").put("side", "agree").put("updated_ms", 400))
    home.enqueue("fb-rating-2026-12-14", JSONObject().put("kind", "rating").put("date", "2026-12-14").put("rating", "so").put("reasons", JSONArray().put("too_long")).put("updated_ms", 400))
    home.enqueue("pause-1-x", PauseRules.command("both", true, PauseRules.FOREVER, 300))
    home.enqueue("todo-bad", JSONObject().put("id", "../x").put("status", "done"))
    val audio = File(root, "n1.m4a").apply { writeBytes(byteArrayOf(1, 2, 3)) }
    home.enqueue("note-1-n1", JSONObject().put("note_id", "n1").put("kind", "voice").put("story_date", "2026-12-14").put("audio_path", audio.absolutePath))

    val r = cycle()
    assertEquals(1, r.blobsSent)
    assertEquals(2, r.callsSent)
    assertEquals(4, r.editsSent)
    assertEquals(1, r.sessionsSent)
    assertEquals(1, r.notesSent)
    assertEquals(0, home.queueDir.listFiles()!!.size) // sent (and the malformed one dropped alone)
    assertFalse(audio.exists())

    val (path, doc) = outbox().single()
    assertTrue(Regex("^outbox/${key.deviceFolder(home.deviceId)}/[0-9a-f]{32}$").matches(path))
    assertEquals(home.deviceId, doc.getString("device_id"))
    val calls = doc.getJSONArray("calls")
    assertEquals("/v1/usage", calls.getJSONObject(0).getString("path"))
    assertEquals(usage.toString(), calls.getJSONObject(0).getJSONObject("body").toString()) // the LAN body, same batch id
    assertEquals("/v1/notes", calls.getJSONObject(1).getString("path"))
    assertEquals(Base64.getEncoder().encodeToString(byteArrayOf(1, 2, 3)), calls.getJSONObject(1).getJSONObject("body").getString("audio_b64"))
    assertFalse(calls.getJSONObject(1).getJSONObject("body").has("audio_path"))

    val edits = doc.getJSONArray("edits")
    val ops = (0 until edits.length()).map { edits.getJSONObject(it) }
    assertEquals(listOf("pause.set", "rating.set", "bet.side", "todo.status"), ops.map { it.getString("op") }) // by time, then queue order
    val stamps = ops.map { it.getString("hlc") }
    assertEquals(stamps.sorted(), stamps)
    assertEquals("000000000000300-0000-android-0123456789abcdef", stamps[0])
    assertEquals("000000000000400-0001-android-0123456789abcdef", stamps[2]) // same ms: counter + 1
    assertEquals(JSONObject().put("action", "pause").put("until_ms", JSONObject.NULL).toString(), ops[0].getJSONObject("value").toString())
    assertEquals("both", ops[0].getString("target"))
    assertEquals("so", ops[1].getJSONObject("value").getString("rating"))
    assertEquals("agree", ops[2].getString("value"))
    assertEquals("td-a1", ops[3].getString("target"))
    assertEquals(home.deviceId, ops[3].getString("device"))

    // the next stamp never goes back, even for an older edit
    home.enqueue("todo-td-a2", JSONObject().put("id", "td-a2").put("status", "open").put("updated_ms", 100))
    cycle()
    val next = outbox().map { it.second }.first { it.getJSONArray("edits").length() == 1 }.getJSONArray("edits").getJSONObject(0).getString("hlc")
    assertEquals("000000000000500-0001-android-0123456789abcdef", next)
  }

  @Test fun healthGoesOutLikeOnLanAndIsDroppedWhenOffOrOld() {
    val body = JSONObject().put("batch_id", "h1").put("sleep", JSONArray()).put("steps", JSONArray().put(JSONObject().put("id", "s1").put("start_ms", 1).put("end_ms", 2).put("count", 30)))
    val now = 20L * 86_400_000
    home.enqueue("health-${now - 1000}-h1", body)
    home.enqueue("health-1-old", JSONObject().put("batch_id", "old")) // 20 days old: dropped (14 days at most)
    val r = cycle(now = now)
    assertEquals(1, r.callsSent)
    val call = outbox().single().second.getJSONArray("calls").getJSONObject(0)
    assertEquals("/v1/health", call.getString("path"))
    assertEquals(body.toString(), call.getJSONObject("body").toString())
    home.health = false
    home.enqueue("health-${now}-h2", body)
    assertEquals(0, cycle(now = now + 1000).callsSent)
    assertEquals(0, home.queueDir.listFiles()!!.size)
  }

  @Test fun musicOffDropsSongsAndBigNotesGetTheirOwnBlob() {
    home.music = false
    home.enqueue("media-1-x", JSONObject().put("batch_id", "m").put("tracks", JSONArray()))
    val big = File(root, "big.m4a").apply { writeBytes(ByteArray((8L * 1024 * 1024).toInt())) }
    val big2 = File(root, "big2.m4a").apply { writeBytes(ByteArray((8L * 1024 * 1024).toInt())) }
    home.enqueue("note-1-a", JSONObject().put("note_id", "a").put("kind", "voice").put("audio_path", big.absolutePath))
    home.enqueue("note-2-b", JSONObject().put("note_id", "b").put("kind", "voice").put("audio_path", big2.absolutePath))
    val r = cycle()
    assertEquals(2, r.blobsSent)
    assertEquals(2, r.callsSent)
    assertTrue(outbox().all { it.second.getJSONArray("calls").length() == 1 })
    assertTrue(drive.list().all { it.size < 16L * 1024 * 1024 })
  }

  @Test fun anUploadThatFailsKeepsTheQueue() {
    home.enqueue("todo-td-a1", JSONObject().put("id", "td-a1").put("status", "done").put("updated_ms", 500))
    val broken = object : RelayBackend by drive {
      override fun create(path: String, bytes: ByteArray) = throw java.io.IOException("offline")
    }
    try { RelayCycle(broken, key, home).run(1L); throw AssertionError("no error") } catch (e: java.io.IOException) { }
    assertEquals(1, home.queueDir.listFiles()!!.size)
  }

  // ------------------------------------------------------------- published --

  @Test fun manifestDiff() {
    val have = JSONObject().put("episodes", "a").put("episode/2026-12-01", "x").put("stats", "s")
    val entries = JSONObject()
      .put("episodes", JSONObject().put("sha256", "b"))
      .put("episode/2026-12-15", JSONObject().put("sha256", "y"))
      .put("stats", JSONObject().put("sha256", "s"))
      .put("thumb/2026-12-15/shot/shot-1.jpg", JSONObject().put("sha256", "t"))
      .put("ready", JSONObject().put("sha256", "r"))
    val (fetch, gone) = RelayCycle.diff(have, entries)
    assertEquals(listOf("episode/2026-12-15", "thumb/2026-12-15/shot/shot-1.jpg", "episodes"), fetch) // pieces first, the list last
    assertEquals(listOf("episode/2026-12-01"), gone)
  }

  @Test fun publishedEntriesLandWhereLanSyncWritesThem() {
    publish("episode/2026-12-15", JSONObject().put("title", "Hari"))
    publish("episode/2026-12-15-p2", JSONObject().put("title", "Part 2"))
    publish("modes/2026-12-15", JSONObject().put("modes", JSONArray()))
    publish("notes/2026-12-15", JSONObject().put("date", "2026-12-15").put("notes", JSONArray()))
    publish("photos/2026-12-15", JSONObject().put("date", "2026-12-15").put("photos", JSONArray()))
    publish("thumb/2026-12-15/shot/shot-20261215T010203Z-0a1b2c3d.jpg", JSONObject().put("data", Base64.getEncoder().encodeToString(byteArrayOf(9, 9))))
    publish("stats", JSONObject().put("pages", JSONObject().put("day", JSONObject().put("2026-12-15", "h1"))))
    publish("stats/day.2026-12-15", JSONObject().put("total", 5))
    publish("todos", JSONObject().put("todos", JSONArray().put(JSONObject().put("id", "td-a1").put("status", "open").put("updated_ms", 1))))
    publish("feedback", JSONObject().put("days", JSONObject()).put("sides", JSONObject()))
    publish("pause", JSONObject().put("pc", JSONObject().put("paused", false)))
    publish("episodes", JSONObject().put("episodes", JSONArray().put(JSONObject().put("story_date", "2026-12-15"))))
    publish("brand-new-thing", JSONObject())
    publishManifest()

    val r = cycle()
    assertEquals(13, r.fetched)
    assertTrue(r.published)
    assertEquals("Hari", JSONObject(File(home.episodesDir, "2026-12-15.json").readText()).getString("title"))
    assertTrue(File(home.episodesDir, "2026-12-15-p2.json").exists())
    assertTrue(File(home.episodesDir, "2026-12-15.modes.json").exists())
    assertTrue(File(home.episodesDir, "notes/2026-12-15/notes.json").exists())
    assertTrue(File(home.episodesDir, "photos/2026-12-15/mine.json").exists())
    assertEquals(2, File(home.episodesDir, "photos/2026-12-15/thumb-shot-20261215T010203Z-0a1b2c3d.jpg.jpg").readBytes().size)
    assertEquals(1, JSONObject(File(home.episodesDir, "index.json").readText()).getJSONArray("episodes").length())
    assertTrue(File(home.statsDir, "day.2026-12-15.json").exists())
    assertTrue(JSONObject(File(home.statsDir, "index.json").readText()).has("synced_ms"))
    assertTrue(File(home.todosDir, "todos.json").exists())
    assertTrue(File(home.todosDir, "feedback.json").exists())
    assertEquals(1, home.pauses.size)

    // nothing changed: the manifest is not even read again
    assertEquals(0, cycle().fetched)

    // one episode changed, a stats page dropped: only that is fetched; the dropped page goes
    publish("episode/2026-12-15", JSONObject().put("title", "Hari (new voice)"))
    publish("stats", JSONObject().put("pages", JSONObject()))
    publishManifest()
    assertEquals(2, cycle().fetched)
    assertEquals("Hari (new voice)", JSONObject(File(home.episodesDir, "2026-12-15.json").readText()).getString("title"))
    assertFalse(File(home.statsDir, "day.2026-12-15.json").exists())
  }

  @Test fun sentTicksShowUntilThePcPublishes() {
    File(home.todosDir, "todos.json").writeText(JSONObject().put("todos", JSONArray().put(JSONObject().put("id", "td-a1").put("status", "open").put("updated_ms", 1))).toString())
    File(home.todosDir, "feedback.json").writeText(JSONObject().put("days", JSONObject()).toString())
    home.enqueue("todo-td-a1", JSONObject().put("id", "td-a1").put("status", "done").put("updated_ms", 500))
    home.enqueue("fb-side-2026-12-14", JSONObject().put("kind", "side").put("date", "2026-12-14").put("side", "agree").put("updated_ms", 400))
    cycle()
    assertEquals("done", JSONObject(File(home.todosDir, "todos.json").readText()).getJSONArray("todos").getJSONObject(0).getString("status"))
    assertEquals("agree", JSONObject(File(home.todosDir, "feedback.json").readText()).getJSONObject("sides").getString("2026-12-14"))
  }

  @Test fun tamperedEntryIsSkippedNotUsed() {
    publish("episode/2026-12-15", JSONObject().put("title", "Hari"))
    val name = manifest.getJSONObject("episode/2026-12-15").getString("name")
    val good = drive.get("published/$name")!!
    drive.create("published/$name", good.copyOf().also { it[it.size - 1] = (it[it.size - 1].toInt() xor 1).toByte() })
    publishManifest()
    val r = cycle()
    assertEquals(1, r.bad)
    assertFalse(File(home.episodesDir, "2026-12-15.json").exists())
  }

  @Test fun anotherKeyOnThePcSendsNothingAndKeepsTheQueue() {
    home.enqueue("todo-td-a1", JSONObject().put("id", "td-a1").put("status", "done").put("updated_ms", 500))
    home.enqueue("usage-1-b", JSONObject().put("batch_id", "b").put("events", JSONArray()))
    publishManifest(keyId = "0000000000000000")
    try { cycle(); throw AssertionError("no error") } catch (e: RelayException) {
      assertEquals(RelayException.Kind.KEY_CHANGED, e.kind)
      assertEquals("i18n:phone.err.relay_key_changed", e.plain)
    }
    // a manifest sealed with another key does not even open: the same
    val p = key.published("manifest")
    drive.create(p, RelayKey(ByteArray(32) { 5 }).seal(p, "{}".toByteArray()))
    try { cycle(); throw AssertionError("no error") } catch (e: RelayException) { assertEquals(RelayException.Kind.KEY_CHANGED, e.kind) }
    assertEquals(0, outbox().size)
    assertEquals(2, home.queueDir.listFiles()!!.size)
    // the PC is back on this key (the next LAN sync brought the new one): the queue goes
    publishManifest()
    assertEquals(1, cycle().blobsSent)
    assertEquals(0, home.queueDir.listFiles()!!.size)
  }

  @Test fun noManifestYetSendsNothing() {
    File(root, "drive/" + key.published("manifest")).delete()
    home.enqueue("todo-td-a1", JSONObject().put("id", "td-a1").put("status", "done").put("updated_ms", 500))
    val r = cycle()
    assertEquals(0, r.blobsSent)
    assertFalse(r.published)
    assertEquals(1, home.queueDir.listFiles()!!.size)
  }

  @Test fun theListWaitsForAnEpisodeThatDidNotLand() {
    publish("episode/2026-12-15", JSONObject().put("title", "Hari"))
    // an entry that opens but is not an episode the phone can store: tried again next time
    val name = key.name("pub:episode/2026-12-16")
    drive.create("published/$name", key.seal("published/$name", "not json".toByteArray()))
    manifest.put("episode/2026-12-16", JSONObject().put("name", name).put("sha256", "z"))
    publish("episodes", JSONObject().put("episodes", JSONArray().put(JSONObject().put("story_date", "2026-12-16"))))
    publishManifest()
    cycle()
    assertTrue(File(home.episodesDir, "2026-12-15.json").exists())
    assertFalse(File(home.episodesDir, "index.json").exists())
    // fixed on the PC: now the list lands
    publish("episode/2026-12-16", JSONObject().put("title", "Next"))
    publishManifest()
    cycle()
    assertTrue(File(home.episodesDir, "index.json").exists())
  }

  @Test fun onlyTheNewestAnswerPerDayLandsInFeedback() {
    File(home.todosDir, "feedback.json").writeText(JSONObject().put("days", JSONObject()).toString())
    home.enqueue("fb-side-2026-12-14", JSONObject().put("kind", "side").put("date", "2026-12-14").put("side", "agree").put("updated_ms", 900))
    home.enqueue("fb-side-2026-12-14-old", JSONObject().put("kind", "side").put("date", "2026-12-14").put("side", "disagree").put("updated_ms", 100))
    cycle()
    assertEquals("agree", JSONObject(File(home.todosDir, "feedback.json").readText()).getJSONObject("sides").getString("2026-12-14"))
  }

  @Test fun anotherPcForgetsTheRelay() {
    assertFalse(Relay.otherPc(null, null, "pc-a"))
    assertFalse(Relay.otherPc("pc-a", "pc-a", "pc-a"))
    assertTrue(Relay.otherPc("pc-a", null, "pc-b"))
    assertTrue(Relay.otherPc(null, "pc-a", "pc-b")) // unpaired in between, the relay kept: still another PC
  }

  @Test fun readyNotifiesOnceForANewerEpisode() {
    publishReady(500, "Old")
    cycle(now = 1_000L) // set up after that episode: no news
    assertEquals(0, home.ready.size)
    publishReady(2_000, "Hari yang panjang")
    cycle(now = 3_000L)
    assertEquals(listOf("Hari yang panjang"), home.ready.map { it.getString("title") })
    cycle(now = 4_000L)
    assertEquals(1, home.ready.size)
  }

  @Test fun hlcOrder() {
    val d = "android-a"
    assertEquals("000001765843200000-0000-android-a".substring(3), Hlc.next(null, 1765843200000, d))
    assertEquals("001765843200000-0001-android-a", Hlc.next("001765843200000-0000-android-a", 1765843200000, d))
    assertEquals("001765843200000-0002-android-a", Hlc.next("001765843200000-0001-android-a", 1765843100000, d))
    assertEquals("001765843200001-0000-android-a", Hlc.next("001765843200000-0001-android-a", 1765843200001, d))
  }
}
