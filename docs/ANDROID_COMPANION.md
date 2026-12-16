# PipeStory Android companion — design

Status: v0.5 preview. Owner's choice: **companion**. The PC stays the brain (collector,
DuckDB pipeline, narrator); the phone reads episodes, records notes and contributes
phone screen time. Nothing goes through a cloud: phone and PC talk directly over the
local network, TLS-pinned.

```
 Android phone (PipeStory companion)                 Windows PC (PipeStory app)
 ┌──────────────────────────────────┐   Wi-Fi/LAN   ┌────────────────────────────────────┐
 │ UsageStatsManager ─┐              │  HTTPS, cert  │ sync service (Rust, in the app;     │
 │ notes (text/voice) ├─► queue ─► WorkManager ────► │  only while "Phone companion" is on)│
 │ episode cache  ◄───┘   (files)   │  pinned by    │   ├─ inbox/android/<dev>/*.jsonl ──► pipeline: bronze (source=android)
 │ Svelte UI (shared journal look)  │  SHA-256      │   ├─ media/<day>/note-*.json|.m4a ─► M4 note ingest
 └──────────────────────────────────┘               │   └─ episodes/*.json (read only) ──► phone reader
                                                    └────────────────────────────────────┘
```

## 1. Screens (phone)

| Screen | What it shows |
|---|---|
| Pair | "Scan the QR code on your PC" (camera asked for here only), or "Enter code" (paste the text under the QR). Explains what pairing does. |
| Episodes | The episodes the PC has written, newest first (cached on the phone, readable offline). |
| Reader | One episode in the same journal style as the desktop (shared `Episode.svelte`, phone layout). The voice switch is hidden: voices are rewritten on the PC. |
| Note | Record a voice note (mic asked for here only; max 10 min) or type a text note, for a chosen day (default: yesterday's episode day). |
| Sync | PC name and address, last sync, queued items, "Sync now", the last error in plain words. |
| Settings | Language (0.6: Automatic = Android, English, Bahasa Indonesia), pause phone tracking, Usage Access status, **Music** (0.11, off by default: an explainer, then notification access), notifications (optional), "What is collected", Unpair. |

Languages (0.6, [I18N.md](I18N.md)): the screens follow the phone's language or the one chosen in
Settings; the episodes are shown in the language the PC wrote them in, and a custom storyteller's
name is shown in the list and the byline ("Told by …"). Kotlin keeps no text of its own: its errors
are message keys the UI translates, and the notification and QR prompt texts are handed over by the
UI (`setStrings`).

## 2. What the phone collects and sends

| Data | Source | Sent as | Never |
|---|---|---|---|
| Foreground app sessions | `UsageStatsManager.queryEvents` (`ACTIVITY_RESUMED`/`PAUSED`, `SCREEN_INTERACTIVE`/`NON_INTERACTIVE`) | `{id, package, label, start_ms, end_ms}` per session; `label` is the launcher name ("Instagram") | notification content, text, URLs, window titles, keystrokes |
| Text notes | typed by you | `{note_id, kind:"text", story_date, recorded_utc, text}` | — |
| App icons (0.10) | `PackageManager.getApplicationIcon` of each app seen in usage, drawn as a 96 px PNG | `{package, label, sha256, png_b64}` once per package; again only when the icon changed (another SHA-256, compared at most once a day) | anything but the paired PC; the PC never sends them on |
| Voice notes | `MediaRecorder` (AAC/m4a mono 32 kbps), only while you hold "Record" | metadata + audio bytes | background audio, wake word |
| Songs (0.11, only with Settings › Music on) | Android's media sessions (`MediaSessionManager` through a `NotificationListenerService` the user allows) | `{id, package, label, title, artist, album, start_ms, end_ms}` per play while it was playing, ≥ 30 s | notification content, messages, audio |
| Sleep and steps (off by default; Settings › Sleep and steps) | Health Connect `SleepSessionRecord` and `StepsRecord`, read only; steps aggregated per hour by Health Connect (two sources counting one walk count once) | sleep `{id, start_ms, end_ms}` per session, steps `{id, start_ms, end_ms, count}` per hour; the last 3 days are re-read and only new or changed records are sent | any other record type (heart rate, weight, location, exercise routes…), sleep stages, writing to Health Connect |
| Device | generated once | `device_id = "android-" + 16 hex`, a name you can change ("Pixel 8") | IMEI, phone number, accounts |

Sessions shorter than 5 s, the launcher, System UI and PipeStory itself are dropped on the
phone. Not collected at all: location, contacts, SMS, call log, photos, clipboard, other
apps' notifications.

## 3. Sync protocol (v1)

HTTPS (TLS 1.3, rustls) on a random high port (default 47823) of the PC's LAN address.
JSON bodies, `Authorization: Bearer <device token>` on every call except `pair`.

| Call | Body → answer |
|---|---|
| `POST /v1/pair` | `{secret, device_id, device_name, app_version}` → `{token, pc_id, pc_name}`. The secret is one-time, expires after 10 minutes, and dies after 5 wrong tries. |
| `GET /v1/status` | → `{pc_name, server_time_utc, device_name, last_upload_utc, music}` (`music`, 0.15: the PC's `[music] phone`) |
| `POST /v1/usage` | `{batch_id, events:[{id, package, label, start_ms, end_ms}]}` (≤ 5000 events) → `{accepted, duplicates}` |
| `POST /v1/media` (0.11 phone / 0.15 PC) | `{batch_id, tracks:[{id, package, label, title, artist?, album?, start_ms, end_ms}]}` (≤ 2000) → `{accepted, rejected, duplicates, music}`. Stored in `inbox/android/<device_id>/media-YYYY-MM-DD.jsonl` only when `[music] phone = true` on the PC; otherwise `{accepted: 0, music: false}` and the phone drops its songs. A PC before 0.15 answers 404: the phone drops the songs and syncs the rest as before; a phone before 0.11 never calls it. |
| `POST /v1/health` | `{batch_id, sleep:[{id, start_ms, end_ms}] (≤ 200), steps:[{id, start_ms, end_ms, count}] (≤ 2000)}` → `{accepted, rejected, duplicates, health}`. Stored in `inbox/android/<device_id>/health-YYYY-MM-DD.jsonl` (UTC date of the start; `type: sleep\|steps`) only when `[health] phone = true` on the PC; otherwise `{accepted: 0, health: false}` and the phone drops its queue and sends the last 3 days again once it is on. A PC without this call answers 404: the files stay queued and are dropped after 14 days. An id is sent again when its value changes; the pipeline keeps the latest. |
| `GET /v1/pause` (0.12 phone / 0.16 PC) | → `{v, pc:{paused, forever, until_ms}, phone:{paused, forever, until_ms, from_ms, updated_ms}, server_time_ms}`. The phone asks on app open and every sync and takes the phone side over when `updated_ms` is newer than the last one it applied (a resume is a newer `paused: false`). |
| `POST /v1/pause` (0.12 phone / 0.16 PC) | `{scope: both\|pc\|phone, action: pause\|resume, until_ms? (null = until resumed), at_ms}` → the same state. Every change is logged in `pause_log.jsonl`; the pipeline drops Chrome visits and phone usage/songs inside paused windows. A PC before 0.16 answers 404: only the phone pauses. A phone before 0.12 never calls it; its usage from a phone pause is dropped on the PC. |
| `POST /v1/notes` | `{note_id, kind, story_date, recorded_utc, text?, duration_sec?, audio_b64?, audio_mime?, language?}` (≤ 12 MB) → `{stored}`. `kind: "photo"` (Share menu): `{image_b64, image_mime: image/jpeg\|png\|gif, caption?}` (≤ 8 MB, already scaled and stripped of metadata on the phone) is dropped as `media/<day>/phone-photos/phone-<recorded>-<hex>.<ext>` + `.json`; `pipestory notes process` adds it to the day's own pictures and renames the JSON `.done`. An older PC answers 400 and the picture waits in the phone's queue. |
| `GET /v1/episodes` | → `{episodes:[index entries]}` (the PC's `episodes/index.json`) |
| `GET /v1/episodes/YYYY-MM-DD` | → the episode JSON |
| `GET /v1/episodes/YYYY-MM-DD/modes` | → `{date, modes:{data?, portfolio?, learner?, balance?}}`: the mode pages the PC has built (M7, read-only on the phone; an older PC answers 404 and the phone shows the story only) |
| `GET /v1/episodes/YYYY-MM-DD/notes` | → `{date, notes:[{note_id, stem, kind, recorded_utc, text (scrubbed), mood, promises, audio?, timed, state…}]}`: the day's notes, read-only on the phone (0.21.1). `GET …/note/<stem>/words` → `{words:[{w,start,end}]}` and `GET …/note/<stem>/audio` → `{mime, data}` (base64, ≤ 16 MB) feed the player with word highlight; the words are the PC's raw transcript, sent only to a paired phone like the audio. An older PC answers 404 and the phone shows no notes |
| `GET /v1/icons` | → `{icons:{package: sha256}}`: the phone app icons this PC has (asked once after pairing, so nothing is sent twice) |
| `POST /v1/icons` | `{icons:[{package, label, sha256, png_b64}]}` (≤ 24 icons, each a PNG ≤ 64 KB and ≤ 256 px, the hash must match) → `{stored, unchanged, rejected}`. An older PC answers 404 and the phone simply keeps its icons. |
| `GET /v1/relay` (relay, [RELAY.md](RELAY.md) §2.2) | → `{v, enabled, backend, pc_id, key_id?, key_b64?, account_email?}`: the relay's library key for this paired phone while Sync & backup is on on the PC (`enabled: false`, no key, otherwise). An older PC answers 404: the phone syncs over LAN only. |
| `POST /v1/unpair` | → `{ok}`; the token stops working |

Idempotency: `batch_id`, event `id` (SHA-1 of device, package, start) and `note_id` (UUID)
are set on the phone. The PC remembers batch ids and skips repeats; the pipeline dedupes
events by `id` again at ingest, so a retried upload never doubles screen time.

The PC writes what it receives into its data folder and never touches DuckDB (the
pipeline stays the single writer):

```
inbox/android/<device_id>/usage-YYYY-MM-DD.jsonl   one event per line (UTC date of start)
inbox/android/<device_id>/media-YYYY-MM-DD.jsonl   0.15: one song per line, only with [music] phone = true
inbox/android/<device_id>/health-YYYY-MM-DD.jsonl  one sleep session or step hour per line, only with [health] phone = true
media/<story_date>/note-<recorded>-<hex>.json       the note (docs/NOTES_FORMAT.md v1), written last via .tmp
media/<story_date>/note-<recorded>-<hex>.m4a        voice audio (if any), written first
icons/phone/<package>.png  icons/phone/index.json    phone app icons (0.14), shown next to phone apps in the app's lists
sync/devices.json  sync/cert.der  sync/key.der  sync/state.json  logs/sync.log
```

Notes follow [NOTES_FORMAT.md](NOTES_FORMAT.md) exactly: `note_id = <device_id>-<stem>`,
`source = "android"`, the phone decides `story_date` (the episode the note was made from,
else the current story day with the 04:00 start), text ≤ 5000 characters, audio ≤ 10 min.
The desktop pipeline ingests and transcribes them; the sync service never writes DuckDB.

### 3.7 Stats on the phone (desktop 0.21 / Android 0.13.2)

The phone's **Stats** tab is the desktop Stats page (`app/src/lib/stats/StatsPage.svelte`, given a
`source`) over answers the PC computed; nothing is computed on the phone (the phone's own usage
is already in them: the PC merges synced phone sessions).

```
GET  /v1/stats               -> {v, generated_utc, today, language, pages: {day|week|month: {<first day>: hash}}}
GET  /v1/stats/<period>.<from>  -> one `pipestory stats show` answer (404 for a page that is not listed)
POST /v1/icons/find {apps, names, sites} -> {apps, names, sites}: data: URIs of the icons the PC has
```

`pipestory stats export` (pipeline/pipestory/stats_export.py) writes `stats/phone/` for the last 14
days, 8 weeks and 4 months in the story language; the desktop app runs it when a phone asks and the
files are missing (the phone waits) or older than 10 minutes (served as they are, refreshed in the
background). The phone fetches only pages whose hash changed (`StatsSync.kt`), keeps them in
`files/stats/`, and shows the last ones with "as of <generated_utc>" when the PC is off. Earlier/later
are disabled where the neighbouring page is not on the phone; per-app history needs the PC's database
and is not offered. A PC before 0.21 answers 404: the tab says stats arrive after updating the PC.

## 4. Pairing

1. On the PC: Settings → **Phone companion** → on. The service starts and Settings shows
   a QR code and, under it, the same text:
   `pipestory-pair:v1?h=192.168.1.20&a=10.0.0.5&p=47823&s=<one-time secret>&f=<SHA-256 of the TLS cert>&n=<PC name>&i=<pc id>`.
   `h` is the best of the PC's private addresses, `a` (optional, comma separated, a
   backward-compatible v1 extension older phones ignore) lists the others: real Wi-Fi/Ethernet
   first and the default-route address first among them, virtual adapters (WSL, Hyper-V,
   Docker, VPN, Bluetooth) last, link-local and public addresses never.
2. The phone scans it (or the text is pasted), tries `h` then each `a` with a 2.5 s TCP
   connect, uses the first that answers (and keeps the list for later syncs), and accepts the TLS
   certificate **only** if its SHA-256 equals `f`. No CA, no hostname check: the pin is the trust.
3. `POST /v1/pair` with the secret → a 256-bit device token. The PC stores only the token's
   SHA-256 in `sync/devices.json`, the phone stores the token in its private app storage.
4. Unpair from either side: the PC deletes the device (its token stops working at once);
   the phone calls `/v1/unpair` if it can reach the PC and forgets the PC either way.

Every pairing, failed secret, unpair and rejected connection is a line in `logs/sync.log`
(no secrets, no tokens).

## 5. Security and privacy

- Off by default. The service only runs while "Phone companion" is on in Settings.
- Listens on TCP 47823 on all IPv4 interfaces (so every address in the QR code answers,
  whichever adapter the phone's network is on); connections from non-private addresses are
  dropped before TLS, and the start is refused when the PC has no private address at all.
  The port is fixed (no fallback port): the firewall rule is for 47823.
- Windows Firewall: the installer adds an inbound rule **"PipeStory phone companion"** (allow
  `pipestory-app.exe`, TCP 47823, **Private** networks only), after deleting any rule Windows
  created for the exe when its first-run question was dismissed (those are *block* rules, and
  block wins over allow); the uninstaller removes it. Public networks (cafés, hotels) and Domain
  (work) networks are not opened; a home Wi-Fi Windows marked Public is shown in Settings with
  a button to the Windows network settings.
- Settings → Phone companion → **Phone reachability** (`sync/diag.rs`): listener, the QR
  addresses with their adapters, the network profile, the firewall rules for the app (Windows,
  read-only), and the last connection a phone made (or "none": the packets never arrived).
  **Repair Windows Firewall** re-adds the rule with Windows' permission prompt.
- Self-signed certificate (ECDSA P-256), generated once on the PC, pinned by SHA-256 on the phone.
- Rate limits: 10 requests/s per address with bursts of 20; `pair` 5 tries/minute; body
  caps (usage 2 MB, notes 12 MB); 15 s read timeouts.
- Phone screen time is treated like PC data before any LLM sees it: package names become
  app display names, labels go through the same scrubber as window titles, the app and
  title denylists in `pipestory.toml` apply to packages too, and only gold-level facts
  reach the narrator. The full-prompt privacy test covers phone data.
- Episodes sent to the phone are the same scrubbed JSON the desktop shows.
- App icons (desktop 0.14 / companion 0.10) are pictures only: the launcher icon the phone
  already shows. They go to the paired PC over the same pinned TLS connection, are stored in
  `icons/phone/`, and are shown in the PC app's lists (Stats, pickers, the cast). They never
  go to an LLM, back to the phone or anywhere else.

## 6. Battery

- No foreground service, no polling loop. A WorkManager periodic job (every 30 min,
  `NetworkType.UNMETERED`, battery not low) reads usage events since the last read and
  uploads the queue. Opening the app or pressing "Sync now" runs a one-off job.
- UsageStatsManager keeps several days of events, so missed runs lose nothing.
- With the relay set up and Google connected on the phone ([RELAY.md](RELAY.md),
  [GOOGLE_SETUP.md](GOOGLE_SETUP.md)) the same job runs every 15 min on any network (`NetworkType.CONNECTED`, battery not low). It tries the
  PC on the LAN first; only when the PC does not answer it uses the relay: one Drive `files.list`
  per run, the manifest and the `ready` marker are downloaded only when their Drive version
  changed. Opening the app, saving a note and a pause change add a one-off job (network
  connected). No wakelocks, no FCM, nothing on the main thread.

### 6.1 Relay on the phone (`Relay.kt`, `RelayCore.kt`, `RelayCrypto.kt`, `RelayDrive.kt`)

| What | How |
|---|---|
| Key | `GET /v1/relay` over the paired LAN connection on every LAN sync; kept AES-GCM-wrapped by an Android Keystore key (`pipestory-relay`), never logged; the app's data is excluded from Android backups (`no_backup.xml`). Unpairing forgets it. |
| Google | Play services AuthorizationClient, scope `drive.appdata`, the PC's account as the hint; Google's consent screen once (`ConsentActivity`). No client id in the APK. |
| Key check | before anything is sent, the PC's manifest must name this phone's `key_id` (and open with it); otherwise nothing leaves the queue and the Sync screen asks for one sync on home Wi-Fi, which brings the new key. Pairing with another PC, or a PC answering 404 to `/v1/relay`, forgets the relay key and sign-in. |
| Sending | the offline queue as outbox blobs: the same `/v1/usage`, `/v1/media`, `/v1/notes` bodies as LAN (same ids), to-do ticks, bet sides, ratings and pause changes as RELAY.md §5 events with HLC stamps. A blob ≤ 14 MiB; queue files are deleted only after their blob is uploaded. |
| Reading | the manifest's changed entries are written where a LAN sync writes them (`episodes/`, `stats/`, `todos/`), so every screen works unchanged. |
| Notification | the `ready` marker: "Episode 15 Des udah jadi: <title>" (UI language), once per episode, only if notifications are allowed. |
| Sync screen | route (Home Wi-Fi / Google Drive), last sync, what waits (sessions, notes, changes), the last relay error in plain words, Connect / stop using Drive. |

## 7. Permissions (asked only when needed)

| Permission | When | Why we say |
|---|---|---|
| Usage Access (`PACKAGE_USAGE_STATS`, special access) | Settings / after pairing, opens the system page | "To count how long you used each app. PipeStory sees app names and times, never what is inside them." |
| Microphone | when you press Record | "Only while you are recording a note." While recording, an ongoing notification ("Recording a note", with the time and Stop) keeps the microphone with the screen off (a `microphone` foreground service). |
| Camera | when you press Scan | "Only to read the pairing QR code." |
| Notifications (Android 13+, optional) | Settings | "Only to say when a new episode is ready." |
| Notification access (special access, 0.11, only with Music on) | Settings › Music, opens the system page | "Android only lets an app see what is playing if it has notification access. PipeStory uses it for the playing song only: it never reads, keeps or sends your notifications or messages." |
| Health Connect `READ_SLEEP`, `READ_STEPS`, `READ_HEALTH_DATA_IN_BACKGROUND` (only with Sleep and steps on) | Settings › Sleep and steps | "PipeStory reads only sleep times and steps, never anything else in Health Connect, and only reads." Background reading is for the 30-minute sync; without it they are read when the app is opened. Without Health Connect (not installed, or too old) Settings shows a note instead of the switch. |
| Local network (Android 17+, `ACCESS_LOCAL_NETWORK`) | when you pair | "To reach your PC on your home network." |
| Internet / network state | install time (normal) | local network sync; the update check (one public file from GitHub) |
| Install unknown apps (`REQUEST_INSTALL_PACKAGES`, special access) | the first time you install an update, opens the system page | "PipeStory is not from the Play Store, so Android asks once before it installs an update. You still confirm every update." |

No location, contacts, SMS, call log, photos or storage permissions.

Sleep and steps follow the phone pause: nothing is read while paused, and a sleep session or step hour that touches a paused window is never sent (and is dropped again on the PC). They are health data: the story may mention them (the storyteller, a cloud AI too if chosen, sees bedtime, wake time and step counts), posters, memes and reels never do. The `health-*.jsonl` files follow the same raw retention as the other phone files.

Updates (0.9, docs/RELEASING.md): the app reads `android-latest.json` of its channel from
PipeStory's GitHub releases when it opens (at most every 6 h) and once a day in WorkManager
(network connected, battery not low; off with the Settings toggle). A downloaded APK goes to
Android's installer only after its SHA-256 equals the feed's and its signing certificate
equals the installed app's. Plain HTTP is refused except to 127.0.0.1 (the emulator test's
local feed, `res/xml/network_security_config.xml`).

## 8. Pipeline

- `pipestory/sources/android.py` reads `inbox/android/*/usage-*.jsonl` for the story day
  (the files of the day before, the day and the day after, cut to the day's bounds),
  dedupes by event id, applies the denylists and writes `bronze_window_segments` rows with
  `source = "android"`, the phone's `device_id`, `app_key = package`, no title and state
  `active`. Labels go to `dim_app.display_name` (known packages have a built-in name).
- Silver keeps the phone as its own device: overlaps are trimmed per device, focus arcs,
  coverage and the desktop totals stay PC-only, so phone time never doubles screen time.
- Gold adds `phone` to `gold_daily_metrics` (time on the phone, sessions, top apps,
  after-23:00 time, longest session) and a `phone_strip`.
- Story: phone apps join the cast (temptation when no web temptation; never the
  sidekick), post-credits counts phone use after 23:00, the interlude says what the phone
  did while the PC was away, and an evening phone binge (≥ 30 min) can be the spiral when
  the PC has none. The narrator input gets `day.phone_*`.

- Sleep and steps (`pipestory/health.py`, only with `[health] phone = true`): `inbox/android/*/health-*.jsonl` → `bronze_health` → `silver_health` → `gold_daily_metrics.health` (bedtime, wake time, duration, total steps, the busiest hour) → narrator `INPUT.health` ([DATA_MODEL.md](DATA_MODEL.md)).
- Music (0.15, `pipestory/music.py`): `inbox/android/*/media-*.jsonl` is read only with
  `[music] phone = true`; the phone's songs join the PC's in `bronze_media_plays` with
  `source = "android_media"` and are shown with "phone" in the soundtrack.

## 9. Failure cases

| Case | Behaviour |
|---|---|
| PC off / other network | Items stay queued (files on the phone); Sync shows "PC not reachable" and the time of the last success. |
| Certificate changed (PC reinstalled, someone in the middle) | Connection refused, "The PC's certificate changed. Pair again." Nothing is sent. |
| Token revoked on the PC | 401 → "This phone was unpaired on the PC." The queue is kept until you pair again or clear it. |
| Usage Access revoked | Tracking stops, Settings shows "Usage Access is off" with a button to the system page. |
| Paused | No usage is read for the paused time (the read window skips it), notes still work. |
| Clock skew | Events carry UTC ms from the phone; the PC logs skew > 2 min from `/v1/status` and still accepts. |
| Duplicate upload | Skipped by batch id; event ids deduped at ingest. |
| PC IP changes (DHCP) | The phone also tries the last known address; if unreachable, re-scan the QR (same pin, no new token needed: pairing again replaces the old token). |

## 10. Build and test

- `mobile/`: Tauri v2 Android app (Svelte UI importing `app/src/lib/Episode.svelte`, its
  CSS and types) with a Kotlin plugin for UsageStatsManager, WorkManager, recording and QR.
  minSdk 26, target/compile SDK 37.
- `app/src-tauri/src/sync/`: the PC sync service (no Tauri types); the desktop app runs it
  in-process, `mobile/pc-sync/` builds the same code as a Linux/Windows CLI
  (`pipestory-sync`) for CI and headless use.
- CI (`.github/workflows/android.yml`): debug APK + signed release APK, then an emulator
  job that pairs the app with `pipestory-sync`, syncs a simulated phone day and a text
  note, builds the day with the fake LLM, opens the episode on the phone and saves
  screenshots of every screen (artifact `android-screenshots`). See `docs/TESTING-ANDROID.md`.


## 11. Quick ways in

- **Share menu:** pictures, text and links from any app (`ShareAlias`, switchable in Settings). The picture is copied into the app's own storage, scaled to 2048 px and re-encoded as JPEG from pixels (no location or camera data), then a small sheet asks which day (today / yesterday) and an optional caption. Nothing is saved before "Add". A picture is queued as a `photo` note, text or a link as a `text` note (shared text, then the caption).
- **Quick Settings tile** (`PauseTile`): pauses or resumes this phone's tracking (the same phone pause as the app); lit = tracking.
- **Home-screen widget 2x1** (`NoteWidget`): "Record note" opens the Note screen and starts recording; "Write note" focuses the text box.
- **Pull to refresh** (Home and Stats): a sync when the PC answers; otherwise a short "PC offline, showing saved data" toast. It never blocks the screen.
- **Feedback** (`Feedback`, Settings switch, on by default): a toast and a tap of vibration when a note is saved, saved while the PC is off (queued) or sent. Only while the app is open.
