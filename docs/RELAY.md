# PipeStory relay: encrypted sync and backup through your own Google Drive

Status: design for Phase 1 (PRD "Arsitektur sync", "Privasi & keamanan", "Rilis bertahap").
PR a built the PC side, PR b the phone side, PR c (Phase 1c) the recovery phrase (§2.3), key
rotation when a device is removed (§2.4) and restore on a new PC (§7.1).

## 1. Why and what

Today the phone syncs only over the home network while the PC is on
([ANDROID_COMPANION.md](ANDROID_COMPANION.md)). The relay lets the phone (and later a second PC)
sync from any network:

```
 phone ──► outbox/<device>/<blob> ──┐                  ┌──► inbox/android/<dev>/*.jsonl, media/<day>/note-*
 (any network)                      │   main PC polls  │    (the same files LAN sync writes)
                                    ├── every 2 min ───┤
 phone ◄── published/<blob> ◄───────┘   and publishes  └──► feedback_inbox/, todo_inbox/, pause files
                                        after builds
                          backup/<blob>  ◄── main PC, once a day
```

* The **main PC stays the brain**: the only DuckDB writer, the only one that builds episodes.
  Phones only drop data into the relay and read what the PC published.
* The relay is a folder the owner owns: **Google Drive `appDataFolder`** (scope `drive.appdata`
  only: PipeStory sees nothing else of the Drive, the owner sees no clutter), or any local folder
  (`folder` backend: tests, a Drive-for-desktop or Syncthing folder).
* **No PipeStory server, no FCM.** Google only stores encrypted blobs.
* **Everything in the relay is end-to-end encrypted** with a key that never leaves the owner's
  devices. Names are random or keyed hashes: no dates, no app names, no device names.
* The relay is also the **backup** (§7).
* LAN sync stays. Older phones keep using it; a phone with both prefers LAN when it answers.

### 1.1 One main PC (the claim)

Two PCs running against the same relay (after a restore the old PC may still be on) would apply
the same outboxes, publish over each other and, worst, collect each other's backup chunks. So the
relay holds one small blob, `brain`: `{v, brain_id, epoch, at_ms}`, sealed with the **brain
key** = `HKDF-SHA256(salt = "pipestory-phrase-v1", ikm = the phrase's KEK (§2.3), info =
"pipestory brain claim v1")`. Phones have the same Drive access and the library key, but never
the phrase key, so **a phone cannot make a claim that counts**, not even a removed one.
`brain_id` is a random id of this data folder's relay (`relay/brain.json`; `relay/` is never
backed up, so a restored PC has a new one). A restored PC has the phrase key from the phrase.

* Every cycle starts with the claim (`relay/brain.rs`):
  * **no claim**: this PC writes its own (`epoch + 1`);
  * a claim that **opens with the brain key**: this PC's own (go on), or another PC's: this PC
    **stands down**. It applies, publishes, backs up, collects and deletes nothing, and does not
    change the key; it only reads the claim each cycle;
  * anything else is **junk**: garbage, or a blob sealed with a library key (current or retired),
    as a phone could write. It is **ignored**: this PC goes on as the main one, writes its own
    claim over it, logs it, and Settings shows a quiet note. Junk never makes a PC stand down,
    so a removed phone cannot block its own key change (§2.4). Older claims (sealed with the
    library key) are replaced the same way on the first cycle, without a note.
* Every action that changes the relay needs the claim: applying outboxes, publishing, the key
  change after removing a device (§2.4), the keywrap, backups and their chunk clean-up. The
  claim is read again right before deleting what an old key published and right before a backup.
* Settings says "Another PC is now the main PC (since …)" with **Make this PC the main again**
  (`relay/take_over`). It **needs the phrase key**: a PC without the recovery phrase cannot take
  over (Settings says so). Taking over never reads the other claim: when `backup/keywrap`
  (opened with the phrase key) holds a ring whose current key this PC does not have (the other
  PC changed the key), this PC adopts it first (its own keys stay, as retired); then it writes
  its claim, and the other PC stands down.
* A restore (§7.1) asks to take over, so the restored PC becomes the main one on its first cycle.
* A PC without the phrase key cannot claim or check claims: it goes on as the main one. Two PCs
  share a relay only after a restore, which needs the phrase, so both have it.
* Limits: two cycles that start at the same moment can both work once before one of them sees
  the other's claim (Drive has no compare-and-swap). Two PCs with **different** phrases (a new
  phrase made on one, then the other restored from an older keywrap) see each other's claims as
  junk and both go on; make the phrase on the main PC and restore from that.

## 2. Keys and crypto

| Thing | What |
|---|---|
| Library key `K` | 32 random bytes, made once on the main PC (`ring::rand::SystemRandom`). |
| `key_id` | first 8 bytes of `HMAC-SHA256(K, "pipestory relay key id")`, 16 hex. Lets a reader tell which key a blob needs (rotation, §2.4). |
| Blob key | `HKDF-SHA256(salt = "pipestory-relay-v1", ikm = K, info = "blob")`, 32 bytes. |
| Name key | `HKDF-SHA256(salt = "pipestory-relay-v1", ikm = K, info = "name")`, 32 bytes. |
| Cipher | **XChaCha20-Poly1305** (RustCrypto `chacha20poly1305`; on Android, libsodium/Tink's `XChaCha20Poly1305` or the same construction), a fresh random 24-byte nonce per blob. |
| No home-made crypto | AEAD, HKDF and HMAC come from `chacha20poly1305` and `ring`. |

**Blob format** (every file in the relay, version 1):

```
 offset  size  field
 0       4     magic "PSR1"
 4       8     key_id (raw bytes)
 12      24    nonce
 36      n+16  XChaCha20-Poly1305(blob key, nonce, plaintext, aad)
 aad = the first 12 bytes (magic + key_id) || the blob's relay path in UTF-8, e.g. "outbox/3fa2…/9c1e…"
```

The path in the AAD binds a blob to where it is stored: a blob copied or renamed to another place
does not open. Any change to a byte fails the tag: the reader drops the blob ("tampered or not
ours"), logs it, and never uses partial plaintext. Plaintext is UTF-8 JSON (or raw bytes for
backup chunks); no compression in v1.

**Opaque names.** `name(label) = hex(HMAC-SHA256(name key, label))[..32]`. Labels are never
stored. A device folder is `name("device:" + device_id)[..16]`.

### 2.1 Where the key lives

`<data folder>/relay/keyring.json` (v2; a v1 file, without `old` and `phrase`, still loads):

```json
{"v": 2, "key_id": "9f1c…", "created_ms": 1765843200000,
 "wraps": [{"kind": "dpapi", "blob": "<base64>"}],
 "old": [{"key_id": "4a7e…", "created_ms": …, "retired_ms": …, "wraps": [ … ]}],
 "phrase": {"kek_id": "c03b…", "created_ms": …, "wraps": [ … ]}}
```

* `key_id` + `wraps`: the **current** key `K`, which seals everything new.
* `dpapi` (Windows): a secret protected with `CryptProtectData` for the current Windows user. A
  copy of the data folder on another machine or user cannot open it.
* `file` (Linux/macOS, tests): `{"kind": "file", "key": "<base64>"}`, the file is mode 600.
* `old`: retired keys after a rotation (§2.4), newest first, each wrapped the same way.
* `phrase`: the recovery phrase's **KEK** (§2.3), wrapped the same way, so a later rotation can
  wrap the new keyring for the relay without asking for the words again. The words themselves
  are never stored.

`relay/` (the keys) and `google/` (the sign-in) are **never** put in the backup.

### 2.2 How a phone gets the key (PR b)

Over the existing pinned-TLS LAN pairing: `GET /v1/relay` (paired devices only) →
`{v, enabled, backend: "gdrive"|"folder"|null, key_b64, key_id, pc_id, account_email}`.
`enabled: false` (and no key) while the relay is off on the PC. The phone stores the key with the
Android Keystore and signs into the same Google account itself (§8). The key is never put in a
QR code in this phase.

### 2.3 Recovery phrase (PR c)

Without it, the library key lives only on the PC: if the PC dies, every backup is unreadable.

* **Words:** 24 BIP39 English words (crate `bip39`) = 256 random bits + an 8-bit checksum. Shown
  once in Settings › Sync & backup when the relay is turned on; the owner types back 3 random
  words to confirm. An install that had the relay on before this version is asked once (then a
  "Make my recovery phrase" notice stays until there is one). There is no "show again" (the
  words are not stored): **"Make a new phrase"** makes new words and re-wraps; the old words
  stop working once the new keywrap is uploaded.
* **KEK** = `HKDF-SHA256(salt = "pipestory-phrase-v1", ikm = the 32 entropy bytes, info = "kek")`.
  Why HKDF and not Argon2id: the input is 256 uniformly random bits, not a password. Stretching
  only helps against guessing low-entropy secrets; 2^256 guesses are out of reach with or without
  it. (BIP39's own PBKDF2 seed is not used either: same reason, and we need no wallet compat.)
  Typed words are lower-cased and their spaces collapsed; the checksum catches almost every typo
  or swap before the network is touched.
* **`backup/keywrap`**: the keyring as JSON `{v, pc_id, made_ms, keys: [{key_id, key_b64,
  created_ms, retired_ms}], unknown: [...]}` (current key first), sealed in the usual blob format (§2) with
  `Key(KEK)` (so its header carries the KEK's id: a wrong phrase is told apart from damage). The
  relay thread uploads it whenever the phrase or the keys change (`state.json` `keywrap` = KEK id
  + key ids), always with the current key and every key this PC can open. A retired-key entry
  this PC cannot open (another Windows user's wrap, damage) goes along verbatim in `unknown`; it
  never stops the upload, so the phrase always opens the newest backups and the current claim.
  The phrase + the Google account alone restore (§7.1).
* Never logged, never persisted; the entropy, KEK and key bytes are `zeroize`d when dropped. The
  words pass through the UI's memory while shown (cleared when the panel closes).

### 2.4 Removing a device: key rotation (PR c)

Settings › Phone › Unpair (`companion_unpair` → `relay::revoke`) forgets the pairing, remembers
the device as removed and, when the relay has a key, asks for a **key change** (`relay/rotate`).
The relay thread does it on its next cycle (woken at once), and **only while this PC holds the
main-PC claim** (§1.1): a new `K'` becomes current, `K` moves to `old`, and the claim is sealed
again with `K'`. A PC that is not the main one keeps the request (Settings says so) until it is;
remove the phone on the main PC too. The same cycle then:

* republishes everything with `K'` and deletes every `published/` blob the new manifest does not
  name (the old key's set), so the removed phone cannot read anything new;
* **closes the old key** (below) and deletes, unread, the outbox blobs of the removed device
  under any key (`relay/revoked.json`);
* uploads `backup/keywrap` again (both keys);
* starts sealing backups with `K'` (chunk names come from the key, so the first backup after a
  rotation uploads everything once). **Old backups stay readable**: they open with the retired
  key, which the keyring and the keywrap keep. They age out with the normal retention (§7); a
  retired key is kept as long as the keyring is (it is small).

**Closing the old key.** Upload times in Drive (`modifiedTime`) are set by the uploader, so they
prove nothing; the PC does not use them. Closing needs **both** counted cycles and this PC's own
clock (`state.json` › `closing`: cycles, when the manifest went, items waiting):

1. The first cycle after the key change deletes the old key's `manifest` and `ready`. A phone
   sends only after it has seen the manifest under its own key with that key's id (#71,
   `RelayCore.verifyKey`), and it seals a blob only when it sends it. So from here no phone
   with the old key starts a new upload; it keeps its queue (KEY_CHANGED) until its next home
   sync brings `K'`.
2. That cycle lists the outbox **again, after the deletion**, and reads the old-key folders of
   the phones that stay. Later cycles read them too, until the key closes: a phone that listed
   the relay just before the deletion and uploads just after (and has already deleted its local
   copy) is read.
3. The key closes once **at least 2 cycles** read its folders with nothing waiting **and at
   least 5 minutes** have passed since the manifest went (`CLOSE_AFTER_CYCLES`,
   `CLOSE_MIN_MS`). Both, because cycles can run seconds apart ("Sync now", the end of an
   episode build or stats export wake the thread).
4. A blob kept for a retry (a call that failed for a passing reason, a 5xx, §4) holds the key
   open, so it is never deleted unread. Settings shows "An old sync key is still open: N items
   … are being retried". The hold lasts **at most 7 days** (`CLOSE_HOLD_MAX_MS`); then the key
   closes anyway, the log and Settings name how many items from which phones were dropped.
5. Closed (`closed_keys`): from then on, every outbox blob in an old-key folder is **deleted
   unread**. Only blobs sealed with `K'` apply.

A restored PC (§7.1) starts with every retired key already closed.

**Phones that stay** get `K'` on their next home (LAN) sync (`GET /v1/relay`) and then send their
queue with it. Nothing they queued is lost: the queue is sealed only when it is sent, and what
they sent with the old key is read before the key closes.

**Limits**, by design:

* The removed phone still holds `K`. It can read the backups made before the key change (if it
  can still reach the Drive). **Until the old key closes** (normally 5 minutes, at most 7 days
  while an item waits for a retry) it could also put blobs in a staying phone's old-key folder,
  and those would be applied.
* A phone upload that takes longer than a whole cycle and lands after the key closed is deleted
  unread. A phone lists the relay and uploads within seconds, so this needs a phone stuck mid
  upload for minutes, right at a key change.
* The relay is the owner's own Drive, and Google signs in a whole account, not a device. To cut
  the removed phone's Drive access, sign out of that Google account on that phone, or change the
  account's password. **Do not** remove PipeStory from the account's "connected apps": that
  signs out **every** device, including this PC and the phones that stay (they then have to
  connect again).

## 3. Layout

All paths are relay paths, `/`-separated. The `folder` backend stores them as files under the
chosen folder. The `gdrive` backend stores each blob as one file in `appDataFolder` whose Drive
**name is the whole relay path** (Drive allows `/` in names; there are no Drive folders), so one
`files.list` (filtered on the client) sees everything.

| Path | Writer | What |
|---|---|---|
| `outbox/<dev>/<rand32>` | each device, **create only** | data and edit events from that device (§4, §5). `<rand32>` = 16 random bytes, hex. The main PC deletes a blob after applying it (the deletion is the acknowledgement). |
| `published/<name("pub:" + label)>` | main PC | what phones read (§6) |
| `backup/s/<name("snap:" + date)>` | main PC | one snapshot manifest per day (§7) |
| `backup/c/<name("chunk:" + sha256 of plaintext)>` | main PC | content-addressed backup chunks (≤ 4 MiB) |
| `backup/keywrap` | main PC | the keyring sealed with the recovery phrase's KEK (§2.3); fixed name |
| `brain` | main PC | the main-PC claim (§1.1); fixed name |

Nothing else is written. Unknown paths are ignored (newer versions may add some).

## 4. Outbox: data from a device

A blob in `outbox/<dev>/` is one JSON document:

```json
{"v": 1, "device_id": "android-0123456789abcdef", "created_ms": 1765843200000,
 "calls": [{"path": "/v1/usage", "body": {"batch_id": "…", "events": [ … ]}},
           {"path": "/v1/notes", "body": {"note_id": "…", "kind": "voice", "audio_b64": "…"}}],
 "edits": [ … §5 … ]}
```

* `calls` are **the same requests the phone POSTs over LAN today**, with the same bodies and
  limits: `/v1/usage`, `/v1/media`, `/v1/notes` (text, voice, photo), `/v1/health` (Health Connect,
  `inbox/android/<dev>/health-YYYY-MM-DD.jsonl`), `/v1/icons`. The PC runs them
  through the same code as the LAN API (`sync/api.rs`), so the files that land in
  `inbox/android/<dev>/…` and `media/<day>/…` are byte-for-byte the format LAN sync writes, and
  the pipeline does not change. Other paths are refused.
* A blob should stay under 16 MiB (one voice note of 10 min is ≈ 3 MiB). One blob = one upload
  batch; it is the unit of retry.
* `device_id` inside must match the folder (`name("device:" + device_id)`), else the blob is
  dropped as foreign. The device must be known to the PC (paired at least once).
* **Idempotency** is the LAN one, plus one more layer:
  `batch_id` (remembered per device; the relay keeps the last 2000 it applied in
  `relay/state.json`), event `id` (deduped again by the pipeline at ingest), `note_id` (a note whose
  file exists is a duplicate). A blob re-uploaded under a new name, or applied and then seen
  again because the delete failed, changes nothing.
* A blob that does not open (tampered, other key) is moved aside: its name is remembered in
  `relay/state.json` `bad` and it is not retried; Settings shows "1 item could not be read".

## 5. Edit event log

Edits (to-do done/open, bet sides, story ratings, pause, later moment captions) are events:

```json
{"op": "todo.status", "target": "td-1f3a9c0b2e", "value": "done",
 "device": "android-0123456789abcdef", "hlc": "001765843200000-0000-android-0123456789abcdef"}
```

| op | target | value | applied as (unchanged LAN path) |
|---|---|---|---|
| `todo.status` | to-do id (`td-…`) | `"open"` \| `"done"` | `todo_inbox/` (`sync/todos.rs`) |
| `bet.side` | story date `YYYY-MM-DD` | `"agree"` \| `"disagree"` \| `"none"` | `feedback_inbox/` (`sync/feedback.rs`) |
| `rating.set` | story date | `{"rating": "yes"\|"so"\|"no"\|"none", "reasons": [...]}` | `feedback_inbox/` |
| `pause.set` | `"phone"` \| `"pc"` \| `"both"` | `{"action": "pause"\|"resume", "until_ms": null\|ms}` | `phone_pause.json`, `pause_until`, `pause_log.jsonl` (`sync/pause.rs`) |
| `moment.caption` | reserved (phones cannot edit captions yet) | — | refused for now |

**Hybrid logical clock.** `hlc = <wall ms, 15 digits>-<counter, 4 hex>-<device id>`, so plain
string order is time order, then counter, then device (a stable tie-break). A device makes its
next stamp as `max(own wall clock, last stamp seen)`; same ms → counter + 1. The PC takes in every
stamp it applies, so its own clock never runs behind what it has seen.

**Apply on the main PC.** Each poll gathers the new events of all devices, sorts them by `hlc`
and applies them in that order. The field of an event is `op + "|" + target` (pause:
`pause.set|phone` and `pause.set|pc`; `both` touches both fields). **Last writer wins per
field:** `relay/lww.json` keeps the last applied `hlc` of each field; an event whose `hlc` is not
newer is skipped. A skipped event from another device that wanted another value is a
**conflict**: it is written to `relay/conflicts.jsonl` and shown on the Jobs page ("A change
from Pixel 8 to the to-do … lost to a newer one"). Applying writes the same small inbox file the
LAN call would, with `updated_ms` = the wall part of `hlc` (capped at now): edits made on the PC
itself keep their own timestamps there, so PC-vs-phone stays last-writer-wins by time, exactly
like LAN sync today.

An event that is malformed is dropped alone (not the whole blob) and counted in the status.

**Clocks ahead.** An event whose `hlc` wall time is more than **5 minutes** ahead of the PC's
clock is refused: it is not applied, does not enter `lww.json` and does not move the PC's clock
(otherwise a phone set to 2030 would win every later edit). It is logged in `conflicts.jsonl`
with `reason: "clock_ahead"` and shown on the Jobs page ("…'s clock is ahead of this PC").

## 6. Published: what phones read

The main PC writes, after each episode build, stats export and pause change (and at most every
2 minutes otherwise, only what changed). The stats pages are the ones the PC already exported for
phones; for the relay the PC exports them again at most once an hour:

| Label | Content (the JSON answer of the LAN call) |
|---|---|
| `manifest` | `{v, pc_id, pc_name, key_id, generated_ms, entries: {label: {name, sha256, size}}}`: what is there now; the phone fetches only entries whose `sha256` changed |
| `episodes` | `GET /v1/episodes` |
| `episode/<date>` | `GET /v1/episodes/<date>` (last 30 days) |
| `modes/<date>` | `GET /v1/episodes/<date>/modes` (when there are modes) |
| `notes/<date>` | `GET /v1/episodes/<date>/notes` (scrubbed text; no audio in v1) |
| `photos/<date>` | `GET /v1/episodes/<date>/photos` |
| `thumb/<date>/<kind>/<file>` | `GET /v1/episodes/<date>/thumb/<kind>/<file>`, `kind` = `shot` \| `mine` (moments, ≈ 480 px JPEG): every picture of the published episodes and the day's own pictures. Made once (a picture never changes). |
| `stats` + `stats/<page>` | `GET /v1/stats`, `GET /v1/stats/<page>` |
| `pause` | `GET /v1/pause` |
| `todos`, `feedback` | `GET /v1/todos`, `GET /v1/feedback` |
| `ready` | `{date, episode_id, title, at_ms}` of the newest episode: the **"episode ready" marker**. Small and fixed-name, so a phone can check it cheaply (Drive `modifiedTime`) and notify. |

Name of each blob: `published/name("pub:" + label)`. The phone derives the manifest's name from
the key, reads it, and derives nothing else (names are in the manifest). Blobs that drop out of
the manifest (an episode older than 30 days) are deleted by the PC after the new manifest is up.
Writes are ordered: entries first, then the manifest, then `ready`, so a reader never sees a
manifest that names a missing blob for longer than one upload. The manifest is rewritten only when
an entry changed, `ready` only when the newest episode changed. On Drive a blob whose name already
exists is **updated in place** (`files.update` on the same file id), never deleted and created
again, so a phone can watch the `modifiedTime` of the manifest and `ready` in one `files.list`
and download only when they change.

## 7. Backup

Once a day (the first poll after 24 h since the last good one, or "Back up now"), the main PC
snapshots the data folder:

* **What:** every file the pipeline needs to rebuild, which is the whole data folder except
  `logs/`, `relay/`, `google/`, `sync/` (LAN pairing: certificate, device tokens; re-paired after a
  restore), `stats/phone/` (regenerated), `*.tmp`, `*.lock` and `*.part`. That includes
  `pipestory.duckdb` (+ `.wal`), `spool/`, `media/`, `inbox/`, `episodes/`, `stories/`,
  `pipestory.toml`, and the JSON state files. The database files are read while the app holds the
  build lock, so no build writes to them mid-copy.
* **How:** each file is cut into ≤ 4 MiB chunks; a chunk is stored once at
  `backup/c/name("chunk:" + sha256(chunk))` (content-addressed: an unchanged photo or audio is
  never uploaded again). The snapshot manifest `backup/s/name("snap:" + YYYY-MM-DD)`:
  `{v, date, created_ms, pc_id, key_id, files: [{path, size, mtime_ms, sha256, chunks: [name…]}]}`.
  A local index (`relay/backup_index.json`: path → size, mtime, chunks) avoids re-reading files
  that did not change.
* **Retention:** the newest snapshot of each of the last **7 days** that have one, plus the newest
  of each of the last **4 ISO weeks**. Older manifests are deleted, then every chunk no kept
  manifest names. If any listed manifest cannot be read (a failed download, another key,
  damage), no chunk is deleted in that run: chunks are only collected from a complete view.
* Manifests and chunks open with whichever key of the ring sealed them (the blob header's
  `key_id`), so the GC rule above sees old-key snapshots as readable after a rotation.

### 7.1 Restore on a new or reinstalled PC (PR c)

First-run wizard ("Restore from Google Drive") or Settings › Sync & backup:

1. **Sign in** (or, under Advanced, a folder relay). "Look for backups" lists `backup/s/` and
   checks for `backup/keywrap`: only counts and Drive times, nothing is readable yet.
2. **Phrase**: the words open `backup/keywrap` → the keyring. Errors in plain words: word count,
   unknown word n, checksum (typo), "valid phrase but not this backup's", "no phrase was made".
3. **Pick a snapshot**: date, files, size (from the manifests the ring opens). Snapshots the
   ring does not open are counted, not hidden: when one is newer than every one it opens (a
   key the phrase's copy lacks), the step says so plainly, with its Drive time, before anything
   is restored.
4. **Download** into `relay/restore/<snapshot>/` with a progress bar and **Stop**. Every file is
   checked against its `sha256`; a file already staged with the right hash is not fetched again,
   so starting again **resumes**. Paths are checked (no `..`, no `relay/`, `google/`…).
5. **Install**: a data folder that already has files a backup would take is changed only after
   the owner ticks "replace the journal on this PC". Then, under a **journal**
   (`relay/restore.journal`, one JSON line per step, written before the step):
   * the keyring is installed (DPAPI-wrapped again; the phrase's KEK kept). A keyring already
     there is kept as `relay/keyring-before-restore-<ms>.json`; that path is in the journal's
     start line, written before the keyring is touched, so Undo finds it after a crash at any
     point;
   * the files that are there are moved to `relay/before-restore-<ms>/` (kept, never deleted);
   * the staged files are moved in;
   * the relay's local state (`state.json`, `backup_index.json`, `lww.json`) starts afresh, with
     every retired key closed (§2.4), and this PC asks to be the main one (§1.1);
   * the journal is deleted, and the relay is turned on.

   The relay is off while a restore runs, and the episode build lock is held.

   **Stopped while moving** (a file held open on Windows, a crash): the journal stays and the
   relay **stays off**; no cycle runs while the journal is there. Settings › Sync & backup shows
   "A restore stopped halfway" with **Finish the restore** (`restore::resume`: moves the rest, then
   the end steps above) and **Undo the restore** (`restore::rollback`: restored files go back to
   staging, the old files and the old keyring come back, and the relay is on again if it was on
   before). A new restore is refused until one of the two is done. The app restarts after either.
6. **Restart** PipeStory on the restored folder.

**This PC becomes the brain** with a **new `pc_id`** (`sync/` is not in the backup, so a new LAN
certificate and id are made): simplest, and there is never a doubt which PC is which. Do not
keep running the old PC against the same Drive; if it does run, it stands down (§1.1). **Phones are paired again** (Settings › Phone):
their LAN pairing pinned the old certificate, and `GET /v1/relay` from the new PC hands them the
same key, so their queued outbox blobs (sealed with that key) then apply. A phone seeing another
`pc_id` forgets its relay read-state and reads the manifest again; it keeps its queue.

The acceptance test (`restore_with_the_phrase_on_a_new_pc` in `sync/relay/tests.rs`): build a
data folder → phrase → backup over the folder backend → empty data folder → restore with the
phrase (stopped once, resumed) → every file §7 backs up has the same SHA-256; plus the
"not empty" guard and the move-aside. `a_failed_restore_is_undone_or_finished_and_one_pc_is_main`
covers the journal and §1.1; `removing_a_phone_rotates_the_key` and
`a_paused_rotation_waits_for_resume`, `a_retired_key_stays_open_while_a_blob_waits` cover §2.4;
`a_retry_hold_ends_after_seven_days` too; `only_the_main_pc_changes_the_key_and_the_phrase_takes_over`
and `junk_claims_never_stop_the_main_pc` cover §1.1.

## 8. Google sign-in and Drive

* OAuth 2.0 installed-app flow: the system browser, a loopback redirect
  `http://127.0.0.1:<random port>/`, **PKCE S256**, a random `state`, `access_type=offline`.
  Scopes are **incremental**: `include_granted_scopes=true`, and the app asks only for what a
  feature needs (`drive.appdata` for the relay; `calendar.readonly` when
  [Calendar](CALENDAR.md) is turned on, with the same sign-in). `openid email` is asked once to show the account.
* Client id/secret: build-time env `GOOGLE_OAUTH_CLIENT_ID` / `GOOGLE_OAUTH_CLIENT_SECRET`
  (`option_env!`; empty = missing; CI builds without them), or the owner's own in Settings ›
  Sync & backup › Advanced (used first). Neither: "Google sign-in isn't set up in this build".
* The refresh token, the granted scopes and the email are kept in `<data folder>/google/account.json`,
  the token protected like the key (§2.1). Disconnect revokes at Google and deletes the file.
* Drive v3 REST: `files.list` (`spaces=appDataFolder`, 1000 a page), `files.get?alt=media`,
  multipart create (≤ 5 MiB) or resumable upload, `files.update` (same name = overwrite in place,
  same file id),
  `files.delete`. Phones use an Android OAuth client of the same Google Cloud project, so they see
  the same `appDataFolder`. Setup: [GOOGLE_SETUP.md](GOOGLE_SETUP.md).

## 9. Polling

* The PC syncs every **2 minutes** while the app runs and the relay is on, in its own thread
  (never the UI thread); "Sync now" and the end of each episode build / stats export wake it.
* One cycle: list → apply new outbox blobs (oldest first) → apply edits in `hlc` order → publish
  what changed → back up if due.
* **Pause:** while the PC is paused, a cycle still applies edits (so a "resume" from the phone
  works) and publishes the pause state, but publishes no episodes and makes no backup. A paused
  cycle **never deletes** a published entry: it does not know the whole set. The first cycle
  after the pause publishes the whole set again and removes what dropped out.
* A key rotation while paused: the old key is closed at once (§2.4: its manifest goes, so phones
  with the old key stop sending), but nothing is published under the new key and nothing else is
  deleted until the pause ends. Phones keep what they have.
* **Offline / errors:** a failed cycle waits 2, 4, 8, 16, then 30 minutes (reset by a good cycle or
  "Sync now"). Every error is kept as one plain line for Settings ("No internet connection",
  "Google sign-in expired: connect again", "Google Drive is full").
* Phones (PR b): on app open, pull to refresh and the WorkManager job (every **15 min**, network
  connected, battery not low); upload the outbox, read the manifest, fetch changed blobs, notify
  when `ready` is newer.

## 10. Failure modes

| Case | What happens |
|---|---|
| No internet / Google down | Backoff; data waits in the phones' outboxes; nothing lost. Settings: last sync time + the plain error. |
| Sign-in expired or revoked (Testing-mode tokens die after 7 days) | Cycles stop with "Google sign-in expired: connect again"; nothing is deleted. |
| Drive full | Upload fails with "Google Drive is full"; outbox reads go on. |
| Blob tampered / wrong key | Dropped, remembered in `bad`, counted in the status; never partly applied. |
| Same blob twice, retried upload | No effect (batch, event and note ids; §4). |
| Two phones edit the same field | Newest `hlc` wins; the loser is a conflict on the Jobs page. |
| Phone clock wrong | HLC keeps order per device; `updated_ms` is capped at the PC's now (as on LAN). More than 5 min ahead: the event is refused and shown on the Jobs page (§5). |
| PC off for days | Phones keep reading the last published state; outboxes grow until the PC is back. |
| Relay turned off | Nothing more is read or written; the relay content stays. |
| PC lost or reinstalled | Restore with the recovery phrase (§7.1). Without a phrase the backup cannot be read by anyone, by design; Settings keeps asking for one while there is none. |
| Phrase lost, PC still fine | "Make a new phrase" (§2.3); the old words stop working. |
| Wrong or mistyped phrase | Refused before anything is written: count, unknown word, checksum, or "not this backup's". |
| Restore interrupted (closed, offline, Stop) | Staged files stay in `relay/restore/`; restoring again resumes. Nothing in the data folder changed yet. |
| Phone lost or stolen | Unpair it: the key rotates (§2.4); it reads nothing new. |
| A phone removed on a PC that is not the main one | No key change there (Settings says it waits); remove it on the main PC too. |
| An old-key blob waits for a retry when the key change is being closed | The old key stays open until it is applied (Settings shows how many wait), at most 7 days; then it closes and Settings names what was dropped. |
| A phone (even a removed one) writes a fake or garbage `brain` claim | Ignored: the main PC goes on, replaces it, shows a quiet note (§1.1). |
| The main PC changed the key; the other PC does not have it | That PC stands down; "Make this PC the main again" takes the newer key from `backup/keywrap` with the phrase key it keeps, then claims (§1.1). Without the phrase on that PC it cannot take over. |
| Newer backups made with a key the phrase's copy lacks | The restore says so before anything is restored (§7.1). |
| Staying phone not home for a while after a rotation | It sends nothing (the old manifest is gone) and keeps its queue; it gets the new key on its next home sync and sends then. |
| Restore stopped while moving files (held file, crash) | The journal stays; the relay stays off; Settings offers Finish or Undo (§7.1). |
| The old PC still runs after a restore | It stands down: nothing applied, published, backed up or deleted. Settings: "Another PC is now the main PC", with a button to take over again (§1.1). |
| A retired key this PC cannot open (another Windows user's wrap) | Kept in `keyring.json` exactly as it was, through rotations; Settings shows the problem; `backup/keywrap` still follows every key change and carries the entry verbatim. |
| A keyring already on a PC that is restored over | Kept as `relay/keyring-before-restore-<ms>.json` (Undo puts it back). |

## 11. Privacy

Google sees: the number and sizes of blobs, when they change, and which Google account owns them.
Not: names of apps, sites, notes, episodes, dates, devices or anything inside. A test
(`relay_privacy` in `sync/relay/tests.rs`) runs a full PC cycle and a backup over the folder
backend and scans every byte written for known plaintext (episode text, note text, app names,
device ids, dates) and fails if one is found.

## 12. Code map

Everything but the Tauri glue is in the sync module, which `mobile/pc-sync` also compiles, so the
FAST CI tier builds and tests it (fake Google and fake Drive servers on 127.0.0.1; nothing in CI
talks to Google).

| File | What |
|---|---|
| `app/src-tauri/src/sync/relay/mod.rs` | settings, state, one cycle, status, `GET /v1/relay` answer |
| `…/relay/backend.rs` | `Backend` trait + `FolderBackend` |
| `…/relay/crypto.rs`, `protect.rs` | key, wraps (DPAPI / mode-600 file), seal/open, names |
| `…/relay/outbox.rs` | applying device blobs through `api::relay_call` |
| `…/relay/edits.rs` | HLC, edit events, LWW, conflicts |
| `…/relay/publish.rs` | the published set (`api::relay_get`) |
| `…/relay/backup.rs` | snapshot, retention |
| `…/relay/phrase.rs` | recovery phrase (BIP39), KEK, `backup/keywrap` (PR c) |
| `…/relay/restore.rs` | restore: peek, list, staged + resumable fetch, install under a journal, finish / undo (PR c) |
| `…/relay/brain.rs` | the main-PC claim (§1.1) |
| `…/relay/google.rs`, `gdrive.rs` | OAuth loopback + PKCE, token store; Drive v3 backend |
| `…/relay/service.rs` | the 2-minute thread, wake-ups, backoff |
| `…/relay/tests.rs` | two phones + PC over a folder, backup/restore, the privacy scan |
| `app/src-tauri/src/relay_service.rs` | Tauri commands, the build lock for the database copy, `relay-cycle` events |
| `app/src/lib/settings/SyncBackup.svelte`, `app/src/lib/relay.ts` | Settings › Phone › Sync & backup |
| `app/src/lib/settings/RecoveryPhrase.svelte`, `Restore.svelte` | the phrase panel; the restore flow (also in `Wizard.svelte`) |
| `tests/vectors/relay.json` | the crypto vector both sides check |
