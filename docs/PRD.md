# PipeStory — Product Requirements Document v2.1

| | |
|---|---|
| Status | Draft v2.1, approved direction |
| Platform (MVP) | Windows 11 desktop app (Tauri v2) |
| Date | 2026-11-30 |
| Companion docs | [DATA_MODEL.md](DATA_MODEL.md) (diagrams, tables, rules) |

## 1. Vision

> Every day is a story worth keeping, even the ones lived behind a screen.
> PipeStory turns each day into a chapter of your life, so you can look back, see that you lived it fully, and leave a record that is yours.

PipeStory is a **self-writing life journal**. It quietly gathers what happened during your day, turns it overnight into a titled, narrated episode with a hook, acts and photos, and invites you to add your own voice. Over weeks and years the episodes become seasons: a personal history you own.

The screen is the first source of material, not the whole story. Phone and other devices plug in later through the same model.

### 1.1 Target user
A person who spends much of their day at a computer (first user: a data engineer on Windows 11 in Jakarta) who wants to remember and value their days without manual journaling, and without sterile time-tracking dashboards.

### 1.2 Principles
1. **Meaning over metrics.** The story leads. Numbers appear only as receipts that prove the story true.
2. **Celebrate, don't shame.** Humor is affectionate. A "bad" day is still a chapter, often the funniest one.
3. **Your voice completes the story.** The app supplies facts; you supply meaning through voice or text notes.
4. **Built to last decades.** Everything is exportable as plain Markdown, JSON and image files you own.
5. **Local and private by default.** Nothing leaves the device unless you explicitly allow it, on every device.
6. **Every day gets a story,** including quiet days with little screen time.

### 1.3 Non-goals (MVP)
- Phone, tablet, second-PC or calendar/health sources (designed for, built later).
- Browsers other than Chrome (Edge is a cheap follow-up: same History format).
- Team or multi-user use, cloud accounts, public sharing.
- Keystroke logging, or always-on microphone.

### 1.4 Success measures
- An episode is ready within 5 minutes of the morning trigger on at least 95% of days.
- At least 95% of unlocked screen time is attributed to a named app (daily coverage check).
- Zero secrets or PII leaks in a seeded test set of 200 titles, URLs, screenshots and transcripts.
- The user opens the episode on at least 5 of 7 days and records a voice note on at least 3 of 7.
- The user rates at least 70% of episodes "felt like my day" (one-tap rating at the end of each episode).

## 2. Daily cadence

- **Day D** runs from 04:00 to 04:00 the next calendar day (configurable), so late nights belong to the day they started.
- **During D:** the collector records foreground apps, idle and lock states, and, if enabled, candidate screenshots.
- **D+1 morning** (08:30, or first logon/unlock/wake after it): the pipeline builds Episode N for day D and shows a toast.
- **After reading:** the user can record a voice note (or type one). It is attached to Episode N and feeds Episode N+1.

## 3. Experience

### 3.1 The episode (journal UI)
Reference mockup: the journal prototype (Medium-style reading column).

Structure of every episode:

| Part | Content |
|---|---|
| Episode number + date | "Episode 27 · Friday, 27 November". Each day is numbered from install. |
| Title of the day | Generated last, from the strongest story beat. Example: *The Partition That Wouldn't Die*. |
| Dek | One-sentence subtitle that sets up the arc. |
| Cold-open hook | Opens on one concrete, timestamped moment, then rewinds. |
| Previously on | One or two sentences continuing from the last episode (and its voice note). |
| Cast | Recurring characters: You, the villain (blocking tool/problem), the temptation (distraction), the sidekick (most-helpful app). Appearance counts carry over across episodes. |
| Day strip | 04:00→04:00 band colored by app, plus 3–4 headline numbers. |
| Acts on a timeline | Setup → Spiral/Conflict → Interlude → Turn → Breakthrough → Post-credits. Only beats the data supports appear. Each act has a time on a left rail, narrative prose, highlighted phrases, optional polaroid photos and receipt chips. |
| In your own words (0.17) | Short quotes from the day's voice or text notes and the captions of your own pictures, each answered by the narrator. Quotes are checked word for word against what you wrote or said. |
| Lenses (0.17) | After the story, 3 more angles on the day (5 on "Go deeper"), rotating so they do not repeat: Energy (sharp vs fading by time of day), Avoidance (what was put off or switched away from), Patterns (today vs the usual week), Small wins, Influences (apps, sites, music, notes), Zoom out (today vs the week and the weekly goal). Each is backed by facts computed in the pipeline; anything speculative is a clearly marked "A guess". Quiet days get none. |
| A question to sit with tonight (0.17) | One open question drawn from the lenses. |
| Today's soundtrack (0.15) | What played that day ([§5.6](#56-music-the-episodes-soundtrack-015)): song, artist, time and app, a "Playing" line under each act, and the most-played artists. Shown unless Settings › Music › How it shows is Off. |
| Director's commentary | The user's voice note for this day: playback, transcript, mood. |
| Next time | A cliffhanger tied to the user's goal and recurring cast, plus a playful prediction. |
| What I've learned about you | 2–3 personal patterns from recent history. |
| Footer | Data coverage, privacy line ("0 secrets sent"), file path of the saved Markdown. |

Interaction and motion:
- Scroll progress bar; timeline rail fills as you read; each act's dot lights up when reached.
- Highlighted phrases draw in like a marker when their act comes into view.
- Polaroids sit straight in the reading column (equal widths, never over the text or the rail; images shown whole, not cropped) and drop in when their act is reached; a slight tilt only on hover (0.13).
- Any photo opens full screen (0.13): zoom (wheel, pinch, double-click, + / -), pan by drag, previous / next (buttons, ← →, swipe), caption shown, Esc closes; keyboard and phone width work, reduced motion respected.
- **Go deeper** (0.17): a button on every non-quiet episode rewrites it as a longer read (about 10 minutes instead of 6) in the same voice; "Short version" goes back. A quiet day has no such button and stays short.
- Narrator voice switch: Roast (default), Coach, Noir, and the owner's own storytellers (0.7, docs/SOULS.md); rewrites title, dek and hook.
- Everything is readable with motion off (`prefers-reduced-motion`).
- Navigation between episodes; "On this day" link when a past year exists.

### 3.2 Quiet days
If the screen saw less than 1 hour, the episode is built around the voice note and whatever signals exist: *"The screen only saw the edges of today."* If there is no voice note either, a short episode invites one.

### 3.3 Looking back
- **On this day:** episodes from the same date in past years.
- **Week and month summaries:** a short arc across episodes ("The week you beat ClickHouse").
- **Seasons:** each year is a season; the finale names the best day, biggest comeback, recurring cast and proudest moments.
- **Proud moments shelf:** the user can star any act or episode.
- **Export:** a season or date range to a printable PDF book or a Markdown/JSON archive.

### 3.4 Episode modes (M7)
The MVP shipped Story mode only; M7 adds the other modes (rules: [MODES.md](MODES.md)). A **mode** decides what the day is about; a **voice** (Roast, Coach, Noir) decides the tone.

| Mode | What the day becomes |
|---|---|
| Story (default, MVP) | The narrative episode described in §3.1 |
| Data | Daily report: metrics, charts, comparison with 7- and 30-day baselines, anomalies, one-line commentary |
| Portfolio | Accomplishments log: what you built and solved, skills used; weekly/monthly roll-up to résumé bullets and a LinkedIn draft. Nothing enters the portfolio until the user confirms it |
| Learner | Topics learned, sources, learning vs doing, today-I-learned cards, next-day review questions, learning streak, skill map |
| Balance (optional) | Breaks, late nights, focus vs fragmentation, gentle suggestions |

Only the default mode is generated each morning; other modes are generated on first open and cached. Modes appear as tabs on each day. Voice notes feed every mode.

### 3.5 Tray app
Tray menu: Open today's episode · Record a note · Pause tracking (15 min / 1 h / until resumed) · Screenshots on/off · Run episode now · Settings. The tray icon shows a distinct state while paused and while screenshots are enabled.

## 4. Narrator engine

The engine turns facts into a story. It never invents facts.

1. **Beat detection (SQL, deterministic).** From silver/gold tables, find candidate beats:
   - Setup: first focus arc of the day.
   - Conflict / spiral: rabbit-hole browse chain, or longest stretch with high switching and low progress.
   - Interlude: longest idle gap during waking hours.
   - Turn: start of the longest focus arc.
   - Breakthrough: a new file/document name in titles, or the end of the peak focus arc.
   - Post-credits: activity after 23:00.
   Each beat carries its time, duration, apps, scrubbed titles and receipts.
2. **Cast tracking.** Apps, domains and recurring file/project names become characters with roles and appearance counts kept across episodes.
3. **Memory.** The last 7 episodes, their voice-note insights (mood, promises, corrections) and open goals are loaded.
4. **Profile.** Name, role, city, weekly goal, inside jokes, words to avoid. Set in Settings.
5. **Writing.** The LLM receives the beats, cast, memory and profile (all scrubbed) and returns structured JSON: title, dek, hook, previously_on, acts[], next_time, learned[]. The title is chosen last.
6. **Validation.** Every time, duration and count in the text must exist in the metrics. Failed check → one retry → fallback to a template episode. The hook must reference a real timestamped moment.
7. **Voices.** Roast, Coach, Noir are system prompts; after a voice note with negative mood, Roast is softened automatically.

## 5. Capture features

### 5.1 Screen activity (always on, MVP)
- Rust collector inside the Tauri app; polls every 5 s; writes a segment only when exe, title or state changes.
- Resolves UWP apps hosted by `ApplicationFrameHost.exe`; falls back to `QueryFullProcessImageNameW` on access denied.
- States: active, idle (no input for 300 s), passive (meeting/video app or title), locked, paused.
- Sleep/wake guard: a gap over 15 s or a suspend event closes the open segment at the last poll.
- Title denylist redacts at capture; exe denylist drops rows.

### 5.2 Chrome history (MVP)
- Find profiles via `Local State`; copy `History` and `History-journal` to a temp folder; read the copy read-only.
- `visit_time` (µs since 1601-01-01 UTC) → UTC timestamp; local time only in presentation.
- Active tab attribution: match the Chrome window title to `page_title` within ±2 min.
- Domain denylist applied at ingest.

### 5.3 Screenshots (optional, off by default)
- Captures only the active window, downscaled, about 80 KB each.
- Event-triggered, not timed: new file/document title, rabbit-hole start, middle and end of long focus, late-night start, sparse check-ins during long sessions. Cap about 200 per day.
- Never captures: password managers, banking, messaging apps, incognito/InPrivate, lock screen, UAC, denylisted apps/titles/domains.
- Local OCR (Windows.Media.Ocr) finds tokens, keys, emails and phone numbers and blurs them; uncertain shots are dropped.
- Polaroid filter (light blur and grain) on by default.
- Best-moment picking: map candidates to story beats by time → drop duplicates (perceptual hash) and blank screens → score distinctiveness → narrator picks and captions; with a local vision model it may inspect the image.
- Screenshots never leave the device and are never sent to a cloud model. Unchosen candidates are deleted after the episode is built; 3–6 chosen photos are kept. Each photo has Remove photo.
- Fallback: generated snapshot cards (app icons, Chrome's local favicons, stats) whenever no safe screenshot exists.

#### 5.3.1 The owner's own pictures (0.13, PC app)
- Add photo (file picker), drag and drop onto the episode, or Ctrl+V. Pictures and GIFs only (no video); at most 12 per episode; each has Remove.
- Copied into `media/<date>/mine/` (with `mine.json`): downscaled (long edge 2048 px; GIFs stay animated, frames at most 960 px) and re-encoded from pixels, so EXIF (incl. GPS), XMP and comments are gone. Never uploaded.
- Placement: by taken time (EXIF DateTimeOriginal, else the file time) next to the act whose beat covers it, else the nearest act; the owner can drag a picture (or use Move) to another act, and that choice is kept.
- Xbox Game Bar: the day's screenshots in the Captures folder (the Windows "Captures" known folder, else the registry, else `Videos\Captures`; videos ignored) appear as "Add to episode?" suggestions; nothing is added without a click. The folder is looked at again when the window gets focus.
- Captions are optional and the owner's own. When the episode is (re)written, each scrubbed caption and its time go to the storyteller in `beats[].owner_photos`, to be woven into that act. Image bytes, file names and paths never reach any model.

### 5.4 Voice notes (core, opt-in microphone)
- Recorded only on demand from the episode or tray; maximum 10 minutes; no wake word, no background listening.
- Silence trimmed; compressed Opus/WebM mono, about 1.5 MB per 10 minutes.
- Transcribed locally with Whisper (faster-whisper or whisper.cpp) at low priority; English and Indonesian.
- Transcript scrubbed, then analyzed locally for mood, promises ("tomorrow I'll…") and corrections ("the 95 minutes was lunch with the team").
- Shown as Director's commentary; insights feed the next episode.
- Text notes are an equal alternative.
- Audio deleted after 30 days by default (configurable); transcripts kept. Even with cloud mode on, only scrubbed insights could be sent, never audio.

### 5.5 Future sources (design now, build later)
Every event carries `device_id` and `source`. Each source is a plug-in writing the same bronze event contract.

| Source | What it can give | Notes |
|---|---|---|
| Second PC | Same as MVP collector | Same app |
| Android | App usage (UsageStatsManager), photos, location, steps | Companion app: v0.5 preview syncs app usage and notes over the LAN and reads episodes ([ANDROID_COMPANION.md](ANDROID_COMPANION.md)); photos, location, steps not collected |
| iPhone | Photos, location, health, calendar, voice notes | Screen Time data is not available to third-party apps |
| Calendar | Meetings, events | Read-only |
| Music | What you listened to | Built in 0.15: soundtrack of the episode ([§5.6](#56-music-the-episodes-soundtrack-015)) |

Devices sync peer-to-peer (LAN or Syncthing-style), never through a PipeStory cloud.

### 5.6 Music: the episode's soundtrack (0.15)
Every option is the user's choice in **Settings › Music** (`[music]` in `pipestory.toml`).

| Setting | Choices (default first) |
|---|---|
| Music on this PC (`pc`) | **on** / off |
| Music on your phone (`phone`) | **off** / on (then the phone app's Settings › Music, which asks for notification access) |
| What counts (`counts`) | **Music only (best guess)** / Everything that plays (videos, podcasts) |
| Channels you decide (`always_channels`, `never_channels`) | channel or artist names that always / never count as music |
| How it shows (`show`) | **Soundtrack list + the storyteller mentions it** / list only / off |

- **PC source** (collector, `collector/src/media.rs` + `nowplaying.rs`): Windows' "now playing" (`GlobalSystemMediaTransportControlsSessionManager`, the sessions of the volume flyout): title, artist, album, the player's AppUserModelID turned into a friendly name (Chrome, Edge, Spotify, Apple Music, VLC…), playback status and start/stop times. Event-driven (sessions, media-properties and playback-info changed); a 30 s heartbeat only checks the pause switch, the settings file, the day boundary and sleep. Only playing time is a play; denylisted apps (`denylist_apps`, matched on the player's exe name) and titles (`denylist_title_patterns`, on title, artist and album) are never recorded; Pause ends a play. One line per play in `spool/media/<story_date>.jsonl` (bronze contract, `source = "media"`, `device_id`).
- **Phone source** (companion 0.11, off by default): Android's media sessions through a notification listener the user allows from an in-app explainer; notifications themselves are never read. Same fields; sent over the paired TLS sync (`POST /v1/media`, [ANDROID_COMPANION.md](ANDROID_COMPANION.md) §3). A PC with phone music off stores nothing; an older PC answers 404 and the phone drops the songs; an older phone never calls it.
- **Music only (best guess)**: music apps (Spotify, YouTube Music, Apple Music, SoundCloud, Deezer, TIDAL, Amazon Music, JOOX, Resso, Media Player, foobar2000…) always count; media players (VLC) count audio; for YouTube and other browser media the title and channel decide: "Artist - Song", "… - Topic", VEVO, "Official Audio/Video/MV", "lyrics"/"lirik", "lo-fi", "OST", known music channels; podcast/tutorial/review/news/episode words count against. The user's lists win.
- **Pipeline** (`pipeline/pipestory/music.py`): `bronze_media_plays` → `silver_music_tracks` (titles tidied, scrubbed, classified; repeats within 5 min merged, also across PC and phone; listens under 30 s dropped; each listen tied to the story beat it played in) → the `music` block of `gold_daily_metrics` (tracks, top tracks, top artists, listening time).
- **Storyteller**: only with "list + storyteller" does INPUT get a `soundtrack` (title, artist, app, times, beat) and the system prompt the music rules (`narrator/prompts/music.md`); with "list only" or "off" the storyteller hears nothing about music. Songs are facts: the validator rejects a song that is not in the soundtrack ("Title" by Artist, *the song "X"*), and a song's numbers and times are allowed like any other INPUT value.
- **Stats** may add one line naming the artist played most (10 min or more) in the period, unless the soundtrack is off.

## 6. Architecture

| Part | Technology | Role |
|---|---|---|
| Shell | Tauri v2 | Tray, windows, toast notifications, autostart, scheduling of the morning run |
| Collector | Rust (`windows` crate), in the Tauri process | Foreground/idle/lock/power capture, screenshots, JSONL spool |
| Pipeline | Python sidecar (PyInstaller), started only for batch work | DuckDB SQL bronze→silver→gold, Chrome ingest, scrubber, OCR orchestration, Whisper, LLM calls, validation |
| UI | TypeScript (React or Svelte) in the Tauri webview | Episode journal, settings, archive, recorder |
| Warehouse | DuckDB file, single writer (the pipeline) | All modeled data |
| Spool | Daily JSONL files | Collector output; avoids DuckDB writer lock |
| LLM | Ollama (default, local) or OpenAI-compatible/Gemini (opt-in `allow_cloud`) | Story writing |
| Output | Episode in the app + `stories/YYYY-MM-DD-epNN.md` (Obsidian-ready frontmatter) + toast | Delivery |

Triggering: the app starts at logon and runs the D-1 catch-up at 08:30 or on first logon/unlock/wake after it. A Windows Task Scheduler entry is a backup if the app is not running. The run is idempotent per `story_date`; `--force` reruns and `--date` backfills.

Full data flow, ER model, table grains and timing diagrams: [DATA_MODEL.md](DATA_MODEL.md).

## 7. Privacy and security

- All data under `%LOCALAPPDATA%\PipeStory`. No network calls unless `allow_cloud = true`.
- Two enforcement points: denylists at capture/ingest (data never stored), scrubber before anything reaches gold or an LLM.
- Scrubber: drop URL query strings and fragments; mask ID-like path segments; redact JWTs, bearer tokens, `AKIA…`/`AWS_*` values, `KEY=value` pairs, emails, phone numbers, IPs and configured internal hostnames.
- The LLM only ever sees gold-level, scrubbed data. With cloud enabled, the first run shows the exact payload for approval.
- Screenshots and audio never leave the device.
- Music (0.15, §5.6): only song title, artist, album, the player app and play times are kept (never audio). Titles and artists are scrubbed like window titles and reach a storyteller only with "list + storyteller"; nothing else about music leaves the PC. The phone source is off by default and reads media sessions only, never notification content.
- Pause switch and per-photo / per-note delete.
- Retention: bronze 30 days (including `bronze_media_plays`); unchosen screenshots deleted after build; audio 30 days; silver, gold, episodes, transcripts kept.

## 8. Functional requirements

| ID | Requirement | Acceptance criteria | Pri |
|---|---|---|---|
| FR-01 | Screen collector | Correct exe/title incl. UWP and elevated apps; idle/passive/locked/paused separated; ±5 s accuracy; <0.5% CPU, <50 MB RAM | P0 |
| FR-02 | Sleep/wake guard | A 7-hour sleep adds <15 s to any segment (suspend/resume test) | P0 |
| FR-03 | Chrome ingest | All profiles read while Chrome runs; never touches live DB; UTC correct | P0 |
| FR-04 | Medallion pipeline | Bronze→silver→gold for D with 04:00 boundary; coverage ≥95%; idempotent per `story_date` | P0 |
| FR-05 | Scrubber | 0 leaks on seeded set; query strings dropped by default | P0 |
| FR-06 | Narrator engine | Beats, cast, memory, profile → structured episode JSON; title, hook, previously-on, acts, next-time | P0 |
| FR-07 | Fact validation | Every number/time in text exists in metrics; retry once; template fallback | P0 |
| FR-08 | Journal UI | Episode layout of §3.1 with timeline, polaroids, motion, voice switch, reduced-motion support | P0 |
| FR-09 | Voice notes | Record ≤10 min on demand; local transcription; mood/promises/corrections extracted; shown and used next day | P0 |
| FR-10 | Local-first LLM | Works fully offline with Ollama; cloud needs `allow_cloud` and first-run payload approval | P0 |
| FR-11 | Tray app + trigger | Tray menu of §3.5; autostart; morning catch-up on 08:30/logon/unlock/wake; Task Scheduler backup | P1 |
| FR-12 | Screenshots (opt-in) | Off by default; triggers, exclusions, OCR blur, best-moment pick, retention per §5.3 | P1 |
| FR-13 | Markdown export | `stories/YYYY-MM-DD-epNN.md` with frontmatter per episode | P1 |
| FR-14 | Quiet-day episodes | Day with <1 h screen still produces an episode | P1 |
| FR-15 | Looking back | On this day, week/month summaries, proud-moments shelf | P2 |
| FR-16 | Seasons and export | Yearly season finale; PDF book and archive export | P2 |
| FR-17 | Device-ready model | All events carry `device_id`, `source`; source plug-in contract documented | P0 (model) / P2 (new sources) |
| FR-19 | Music soundtrack (0.15) | PC now-playing on by default, phone off by default; music-only classifier with overrides; silver merge (pauses, repeats, ≥30 s); soundtrack block; storyteller mentions only with the setting; songs validated as facts (§5.6) | P2 |
| FR-18 | Episode modes | Data, Portfolio, Learner (and optional Balance) per §3.4; generated on demand and cached; portfolio entries need user confirmation | P2 |

## 9. Non-functional requirements
- Collector: <0.5% CPU average, <50 MB RAM, spool <1 MB/day (excluding screenshots).
- Pipeline: <2 min excluding LLM and transcription; transcription <1 min CPU per 5 min audio (base/small model, int8).
- Recovery: collector crash loses ≤60 s (flush interval); failed batch retries on next trigger and toasts the failure.
- Storage: <50 MB/month without screenshots; <100 MB/month with screenshots and audio at default retention.
- Accessibility: keyboard navigable, visible focus, reduced motion, readable in light and dark themes.

## 10. Config (`pipestory.toml`)

```toml
timezone = "system"
day_start = "04:00"
poll_seconds = 5
idle_threshold_seconds = 300
passive_apps = ["Zoom.exe", "ms-teams.exe"]
passive_title_patterns = ["YouTube", "Netflix"]
denylist_apps = []
denylist_domains = []
denylist_title_patterns = []
work_allowlist_domains = ["github.com", "stackoverflow.com", "docs.*"]
stories_dir = "C:/Users/<you>/Obsidian/PipeStory"
retention_bronze_days = 30

[profile]
name = ""
role = "data engineer"
city = "Jakarta"
weekly_goal = ""
inside_jokes = []
avoid_topics = []

[llm]
provider = "ollama"
model = "llama3.1:8b"
allow_cloud = false

[narrator]
default_voice = "roast"   # roast | coach | noir

[language]                # 0.7, docs/I18N.md
app = "auto"              # auto (Windows) | en | id
stories = "same"          # same (as the app) | en | id

[screenshots]
enabled = false
max_per_day = 200
polaroid_filter = true
local_vision_model = ""

[music]                   # 0.15, §5.6
pc = true
phone = false
counts = "music"          # music | everything
show = "story"            # story (list + storyteller) | list | off
always_channels = []
never_channels = []

[voice]
enabled = true
max_minutes = 10
whisper_model = "small"
keep_audio_days = 30
```

## 11. Milestones

| Milestone | Scope |
|---|---|
| M1 Foundations | Rust collector + spool, Chrome ingest, DuckDB medallion pipeline, scrubber, coverage checks, CLI run with `--date`/`--force` |
| M2 First episodes | Narrator engine + validation, Markdown export, basic episode view in Tauri, toast |
| M3 Journal experience | Full journal UI (timeline, polaroid cards, motion, voices), tray app, autostart, morning trigger |
| M4 Your voice | Voice and text notes, local transcription, insights feeding next episode, quiet-day episodes |
| M5 Photos | Opt-in screenshots with OCR blur and best-moment picking |
| M6 Looking back | On this day, summaries, proud moments, seasons, export |
| 0.7 Languages and souls | English and Indonesian everywhere (docs/I18N.md); the owner's own storytellers (docs/SOULS.md) |
| M7 Modes | Data, Portfolio, Learner, Balance modes |
| Later | Phone and other device sources, peer-to-peer sync |

## 12. Testing
- Unit: timestamp conversion, scrubber (seeded secrets/PII), segment builder, beat detection, validator.
- Fixtures: sample Chrome History DB, sample spool, sample voice note, golden metrics and episode JSON for a known day.
- Manual on Windows 11: suspend/resume, lock/unlock, UWP apps, elevated terminal, two Chrome profiles, screenshot exclusions, microphone permission.

## 13. Open questions
- Edge support in MVP (cheap, same format)?
- Encrypt the DuckDB file and media at rest, or rely on the Windows user profile?
- Default local model sizes on the target laptop (LLM, Whisper, optional vision).
