# PipeStory relay: encrypted sync and backup through your own Google Drive

Status: design for Phase 1 (PRD "Arsitektur sync", "Privasi & keamanan", "Rilis bertahap").
PR a (this one) builds the PC side. PR b builds the phone side, PR c restore + recovery phrase +
revoke. Everything here is written so PR b and PR c can start from this file alone.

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

## 2. Keys and crypto

| Thing | What |
|---|---|
| Library key `K` | 32 random bytes, made once on the main PC (`ring::rand::SystemRandom`). |
| `key_id` | first 8 bytes of `HMAC-SHA256(K, "pipestory relay key id")`, 16 hex. Lets a reader tell which key a blob needs (rotation, PR c). |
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

`<data folder>/relay/keyring.json`:

```json
{"v": 1, "key_id": "9f1c…", "created_ms": 1765843200000,
 "wraps": [{"kind": "dpapi", "blob": "<base64>"}]}
```

* `dpapi` (Windows): `K` protected with `CryptProtectData` for the current Windows user. A copy of
  the data folder on another machine or user cannot open it.
* `file` (Linux/macOS, tests): `{"kind": "file", "key": "<base64 K>"}`, the file is mode 600.
* Reserved for PR c: `{"kind": "phrase", "kdf": "argon2id", "salt", "m", "t", "p", "nonce", "wrapped"}`:
  a **24-word BIP39 phrase** → seed → Argon2id → KEK, `wrapped = XChaCha20-Poly1305(KEK, K)`.
  Restoring on a new PC types the words, unwraps `K`, then re-wraps it with DPAPI.
* Key rotation (PR c, revoking a lost phone): a new `K'` with a new `key_id`; the PC re-encrypts
  `published/` and new backups with `K'`, keeps `K` only to read old outbox blobs and old
  backups, and hands `K'` to the devices that stay. `wraps` then holds one entry per key, and
  `keys: [{key_id, wraps, retired_ms}]` replaces the top-level fields (readers accept both).

`relay/` (the key) and `google/` (the sign-in) are **never** put in the backup.

### 2.2 How a phone gets the key (PR b)

Over the existing pinned-TLS LAN pairing: `GET /v1/relay` (paired devices only) →
`{v, enabled, backend: "gdrive"|"folder"|null, key_b64, key_id, pc_id, account_email}`.
`enabled: false` (and no key) while the relay is off on the PC. The phone stores the key with the
Android Keystore and signs into the same Google account itself (§8). The key is never put in a
QR code in this phase.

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
* **Restore** (PR c builds the UI): read the manifests, pick one, fetch its chunks, check each
  file's `sha256`, write the files into an empty data folder. This PR has the function and a test.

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
  works) and publishes the pause state, but publishes no episodes and makes no backup.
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
| Relay turned off | Nothing more is read or written; the relay content stays until "Delete relay data" (PR c). |
| Lost key (PC reinstalled without the phrase) | Relay content cannot be read by anyone, by design; PR c's recovery phrase prevents this. |

## 11. Privacy

Google sees: the number and sizes of blobs, when they change, and which Google account owns them.
Not: names of apps, sites, notes, episodes, dates, devices or anything inside. A test
(`relay_privacy` in `sync/relay/tests.rs`) runs a full PC cycle and a backup over the folder
backend and scans every byte written for known plaintext (episode text, note text, app names,
device ids, dates) and fails if one is found.

## 12. Code map (PR a)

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
| `…/relay/backup.rs` | snapshot, retention, restore |
| `…/relay/google.rs`, `gdrive.rs` | OAuth loopback + PKCE, token store; Drive v3 backend |
| `…/relay/service.rs` | the 2-minute thread, wake-ups, backoff |
| `…/relay/tests.rs` | two phones + PC over a folder, backup/restore, the privacy scan |
| `app/src-tauri/src/relay_service.rs` | Tauri commands, the build lock for the database copy, `relay-cycle` events |
| `app/src/lib/settings/SyncBackup.svelte`, `app/src/lib/relay.ts` | Settings › Phone › Sync & backup |
| `tests/vectors/relay.json` | the crypto vector both sides check |
