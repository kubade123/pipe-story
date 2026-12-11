# PipeStory narrator (M2): rules and contracts

Companion to [PRD.md](PRD.md) §4 and [DATA_MODEL.md](DATA_MODEL.md). Facts are deterministic (SQL/Python over silver and gold); only the words are generated. Code: `pipeline/pipestory/story.py` (beats, cast) and `pipeline/pipestory/narrator/` (engine, validator, providers, template, Markdown, toast).

## 1. Pipeline steps added in M2

`pipestory run --date D` now runs, after the M1 steps: `silver_cast_appearances` → `silver_story_beats` → (data quality, `gold_daily_metrics`, retention as before) → `episode`. `gold_daily_metrics.metrics_json` gains `story` (beats and day roles) and `strip` (the 04:00→04:00 band: app keys and states only, no titles). `pipestory episode --date D [--voice roast|coach|noir] [--force] [--json]` (re)builds only the episode. A day that is already built still gets an episode if it has none.

## 2. Story beats (`silver_story_beats`, one row per beat, key `beat_id = D-<type>`)

**Only what the screen saw.** Chrome history covers the whole day even when the collector was not running, so browsing counts for beats and cast only when the visit falls within 2 minutes of Chrome being in front according to the collector. All times are local `HH:MM` in `receipts`; durations are given both as text (`"4h 40m"`) and as `*_min` numbers. Only beats the data supports are written.

| Beat | Rule | Receipts (besides start, end, duration) |
|---|---|---|
| setup | First focus arc of the day (M1 arcs: active segments with gaps under 10 min). | primary_app, active, app_switches, segments |
| spiral | The rabbit-hole browse chain with the most pages (M1 rule: ≥5 pages, ≥3 domains, ≤50% work in 15 min) that the screen saw (Chrome in front ≥1 min inside it), clipped to the part on screen and recounted there (still ≥5 pages, ≥3 sites). Else the longest run of active segments each shorter than 5 min, gaps ≤2 min, with ≥6 app switches and ≥15 min span ("high switching, low progress"). | pages, sites, top_sites, chrome_time / app_switches, apps_involved, longest_stay |
| interlude | Longest gap ≥15 min between two moments on screen (active or passive), starting between 06:00 and 23:00 ("waking hours"). Idle, locked and no-data time inside it are reported separately. | last_app_before, first_app_after, idle, locked, asleep_or_off |
| turn | Start of the longest focus arc, only if it is not also the first arc. | primary_app, active, app_switches |
| breakthrough | The first file name (from scrubbed titles, see §3) that appears today, was never seen on an earlier day, is not in the day's first segment and does not appear at the exact start of the turn. Else the end of the peak (longest) focus arc. | new_file, app, time_on_file / peak_arc_start, peak_arc_end, peak_arc_active |
| post_credits | Active or passive time after 23:00 local, until the day ends (04:00), only if the day had activity before 23:00 (a day that starts late is not a post-credits scene). | after_23_time, last_activity |

Each beat also stores the top 3 apps and scrubbed title snippets in its window, the cast ids seen in it, the evidence (arc or chain id) and a **strength** used to pick the title beat: breakthrough with a new file 90, rabbit hole 80 + pages, switching spiral 70, breakthrough at arc end 60, turn 50 + 1 per 30 min, post-credits 40 + 1 per 15 min, interlude 30 + 1 per 30 min (max +20), setup 20.

**Extra chapters (0.18).** A day is more than its six strongest moments. After the day's own beats, further chapters of the same types are added: every other focus arc with ≥ 25 min active (`turn`), every other away gap ≥ 20 min in waking hours (`interlude`) and every other rabbit hole the screen saw (`spiral`). They get ids `D-turn-2`, `D-interlude-2` … (the day's own beats keep `D-<type>`), strengths below the own beats (turn 40 + 1 per 30 min, interlude ≤ 39, spiral 55 + pages, max 79) so the title beat does not change, and at most `MAX_BEATS` = 10 beats per day (strongest extras first). Before 0.18 one beat per type meant at most six acts and six screenshots; the schema allowed 6 acts. Now: up to 12 acts, and screenshots are chosen per beat (up to 12 a day), so a rich day shows more photos.

## 3. Cast (`silver_cast_appearances` per day → `dim_cast_member`)

Members: apps (active/passive time), domains (Chrome visits, scrubbed host), files (regex on scrubbed titles for common extensions: code, SQL, notebooks, Office, PDF, …) and projects (the middle part of `file - project - Visual Studio Code`/`Cursor` titles). `cast_id = kind:ref` (lower case).

Day roles, in order:

1. **sidekick**: the app with the most active seconds (Store-app host excluded).
2. **villain**: the file you came back to most: in ≥2 separate active segments, ties by time; else the project by the same rule; else the work-allowlist domain with ≥3 visits.
3. **temptation**: the non-work domain with the most visits (≥2) or ≥10 min in front; ties by foreground time, then name. Utility domains never play a role: `google.com`, `accounts.*`, `login.*`, `auth.*`, `localhost`, `*.local`. Your own sites count as work only if listed in `work_allowlist_domains`.
4. **place**: other apps with ≥10 min, projects, files with ≥30 min, work domains with ≥2 visits.
5. **extra**: everyone else.

`dim_cast_member` is rebuilt from all days after each run: `appearances` = distinct days, `role` = the most recent non-extra role, `role_counts` = days per role. The narrator gets non-extra members (max 10) with their appearances up to D and how many episodes they have had this role.

## 4. Episode numbering

`episode_no` = number of distinct story dates that have an episode, up to and including D. After a backfill (an earlier day built later), later episodes are renumbered: `gold_episodes`, their JSON and Markdown file names (`-epNN`) are rewritten.

## 5. Narrator input (what the LLM sees)

One JSON document: `story_date, episode_no, voice, language, depth, quiet_day, profile, day, beats, strongest_beat_id, cast, previous_episodes` (+ `lenses`, `notes_today`, `recent_notes`, `soundtrack`, … when present). Built only from gold metrics, beats, cast (all scrubbed in silver), the `[profile]` table (also run through the scrubber) and the last 7 episodes (title, dek, next-time heading, deterministic key facts). No bronze rows, raw titles, URLs or screenshots. The exact request body is written to `logs/prompts/<date>/<time>-<voice>-payload.json` **before** any provider is called, for every run including refused cloud runs.

## 6. Prompts and voices

`narrator/prompts/base.md` (rules + output format) + one voice file: `roast.md` (default), `coach.md`, `noir.md`, or the owner's own storyteller in a delimited block ([SOULS.md](SOULS.md)) + the story language's rules (`narrator.rules` of `pipestory/locales/<code>.json`, [I18N.md](I18N.md)). Each file starts with `version: …`; `prompt_version` stored per episode is `base-N+voice-N+<lang>-N` (a soul: `soul:<slug>@<hash>`). Bump the version when a prompt changes. The output schema is `narrator/episode.schema.json` (JSON Schema 2020-12); keys are requested in order with `title` last.

Titles are written in the voice's own style (base-4 / voice-3): each voice file has a `TITLE:` line (roast: a punchline; coach: a plain game-tape headline; noir: a pulp case-file name), because the live check showed the three voices giving one day near-identical titles. Since base-5 a title must also not reuse a key phrase or the opening pattern of the titles in `previous_episodes` (the last 7). `tools/story-eval` measures title similarity across voices for the same day and title repeats within a voice across days (docs/SELFTEST.md).

## 7. Validation (FR-07)

1. Parse: code fences and chatter around one JSON object are tolerated.
2. JSON schema.
3. Facts (`narrator/facts.py`): every `HH:MM`, duration and count in any text field must appear in the narrator input. Equivalent formats: `2h 25m` = `145 min` = `2 hours and 25 minutes`; whole hours match within 30 min ("nearly 5 hours" for 4h 40m), decimals within 6 min, minutes within 1 min; spelled-out numbers count when followed by a countable noun ("seven pages"); `1,400` = 1400; percentages match rounded values marked `pct`. Numbers inside names (`partition_v4.sql`) are not facts. 0 and 1 are always allowed.
4. Structure: the hook contains a beat start or end time; acts use known beat ids, once each; cast ids exist; no `avoid_topics` word appears.

Failure → one retry with the violations listed → template episode (`narrator/template.py`, built from beats, passes the same validator). `validation_status` is `passed`, `retried` or `template`; notes and `fallback_reason` are stored. After validation, cast names/roles are copied from the cast list and highlights not found in their paragraph are dropped (never adds facts).

Quiet day (screen < 1 h): the prompt asks for a short episode around "The screen only saw the edges of today" with an invitation to add a note; a day with no screen time at all skips the LLM and uses the quiet template.

### 7a. Languages and souls (0.7)

The input has `language` (the story language: `[language] stories`, or the soul's own) and, for
Indonesian, its durations already in Indonesian (`"4 jam 40 menit"`) and Indonesian weekday and date.
The checker reads Indonesian numbers, units and times ([I18N.md](I18N.md)). Every episode is also
rejected if it contains a web address or repeats nine words of the instructions (prompt injection
through a soul or a note); a soul's "avoid topics" join the profile's. The template episode, the
snapshot cards, the stats, the Markdown, the recaps and the PDF book are written in the story
language. Base prompt base-9: rules 16 (no web addresses, never repeat the instructions) and 17 (the
language section), emoji only when the voice allows it.

## 8. Providers (`[llm]`)

| provider | default model | local? |
|---|---|---|
| `ollama` (default) | `llama3.1:8b` at `http://localhost:11434`, JSON-schema `format`, 600 s timeout, `/api/tags` preflight with an actionable error (not running / `ollama pull <model>`) | yes, when base_url is localhost |
| `openai_compatible` | `base_url` + `model`, optional key from `api_key_env`; `response_format: json_object`, retried without it if rejected; no temperature unless set in `[llm]` (routers like 9router forward it to Claude, which rejects it) and no Anthropic-only fields; JSON parsed from text | **never** (also on localhost: routers such as 9router forward to the cloud) |
| `anthropic` | `claude-sonnet-5-5` via the official `anthropic` SDK (>= 2.14), key from Credential Manager or `api_key_env`. Thinking adaptive, `output_config.effort` from `[llm] effort` (default medium), structured output (`output_config.format` json_schema, reduced to the supported keywords; the full schema is still checked locally), no sampling parameters. Server-side refusal fallback (`fallbacks: "default"`, beta `server-side-fallback-2026-07-01`) only for claude-fable-5-2, claude-fable-5-1, claude-opus-5-5, claude-opus-5 and claude-sonnet-5-5; other models (e.g. `claude-haiku-5-5`) use the plain `messages.create`. `refusal` and a low credit balance are explained in plain words | never |
| `fake` | tests/CI: `echo`, `fixture`, `invalid`, `invalid_once`, `error` | yes |

Since 0.10.1 each provider keeps its own settings in pipestory.toml: `[llm]` holds `provider` and `allow_cloud`; `[llm.ollama]` (`base_url`, `model`), `[llm.openai_compatible]` (`base_url`, `model`, `api_key_env`) and `[llm.anthropic]` (`model`, `effort`, `api_key_env`, optional `base_url` for a custom https endpoint; empty = the official API). Files with the old flat `[llm]` keys are migrated on the next save (`narrator/providers.py` `migrate_llm`); an address that is not https is never used for Claude (before 0.10.1 a `base_url` in `[llm]`, e.g. a hand-edited `http://localhost:11434`, was passed to the Anthropic client and the episode fell back to the template; the app itself never saved one, but showed Ollama's default there and then refused to save).

Cloud requires `allow_cloud = true`, then a one-time `--approve-cloud` after the owner has read the logged payload; approvals live in `cloud_approval.json` per provider + base_url. Any provider error falls back to the template with the reason. `pipestory llm-check` tests reachability without sending episode data.

## 9. Outputs

- `gold_episodes` (key `story_date`, `mode` = `story`): episode_no, title, voice, episode_json, episode_markdown, validation_status/notes, provider, model, prompt_version, input_hash, markdown_path, user_rating, starred, generated_at.
- `episodes/YYYY-MM-DD.json` (current voice), `episodes/voices/YYYY-MM-DD.<voice>.json` (cache: switching back to a voice whose input is unchanged is instant), `episodes/index.json` (newest first). Written atomically; this is what the app reads.
- `stories_dir/YYYY-MM-DD-epNN.md` with Obsidian frontmatter.
- Windows toast via PowerShell/WinRT; click → `pipestory://episode/D` when the app is installed (registry `HKCU\Software\Classes\pipestory`), else the Markdown file. Off with `[notify] toast = false`, `--no-toast` or `PIPESTORY_NO_TOAST`.

Idempotency: without `--force`, an episode whose voice and input hash are unchanged is not rewritten.

## 10. App (`app/`)

Since 0.2.1 the app also has **Settings**, **Health** and a **first-run wizard**. They never edit `pipestory.toml` or open DuckDB themselves: they call the bundled CLI with JSON (`config show|save|reset`, `llm-check --json --stdin`, `llm-models --stdin`, `health --json`, `cloud-preview`, `cloud-approve`, `secret set|delete --provider P` with the key on stdin, stored in Windows Credential Manager as `PipeStory/llm/<provider>`). `config save` validates every field, keeps unknown keys, writes UTF-8 without BOM atomically and keeps `pipestory.toml.bak`. The collector is a second sidecar the app starts (detached), stops and checks. The installer is per-machine (`C:\Program Files\PipeStory`, main binary `pipestory-app.exe` so it cannot clash with the `pipestory.exe` sidecar on a case-insensitive file system); data stays in `%LOCALAPPDATA%\PipeStory`, and uninstall deletes it only after an explicit Yes (default No, silent uninstalls keep it).


Tauri v2 + **Svelte 5 + TypeScript + Vite** (chosen for a small bundle and simple components). Viewer only in M2. The Rust side exposes four commands: `list_episodes` and `get_episode` read the JSON files above (never DuckDB); `regenerate_episode` runs the bundled `pipestory.exe episode --date D --voice V --json --no-toast` (sidecar via `externalBin`, or `PIPESTORY_CLI`); `initial_date` returns the date from a `pipestory://episode/D` launch argument. The installer (NSIS, per-user) registers the URL scheme through `tauri-plugin-deep-link`. A second toast click while the app is open starts a second window (single-instance arrives with the tray in M3). Fonts are local stacks; the app makes no network requests (CSP `default-src 'self'`). `npm run dev` without Tauri shows the demo episodes in `app/public/demo/`.

## Phone data (Android companion)

Phone sessions arrive as bronze rows with `source = "android"` and a device id starting
with `android-` ([ANDROID_COMPANION.md](ANDROID_COMPANION.md)). They are their own device:

- PC totals, focus arcs, coverage, app switches and the day strip stay PC-only; the phone
  has `metrics.phone` (time, sessions, pickups, top apps, after-23:00 time) and `phone_strip`.
- Cast: phone apps appear by launcher name with `device: "phone"`. A phone app is never the
  sidekick; it is the temptation when no web domain qualifies and it has ≥ 10 min.
- Beats: the interlude gets `phone_during` / `phone_apps` (what the phone did while the PC
  was away); post-credits counts PC and phone after 23:00 (`phone_after_23`); when the PC
  has no spiral, an evening phone binge (sessions ≤ 3 min apart, ≥ 30 min before 23:00) is
  the spiral (`device: "phone"`). Beat apps on the phone read "Instagram (phone)".
- Narrator input: `day.phone_time`, `phone_top_apps`, `phone_pickups`, `phone_first`,
  `phone_last`, `phone_after_23_time`. `quiet_day` counts PC + phone time.
## 11. M3: running by itself, and the journal

- **Snapshot cards** (`pipeline/pipestory/snapshots.py`): after the episode is written, one generated "polaroid" per beat (`tabs` for a rabbit hole, `switch` for an app-switching spiral, `away` for an interlude, `file` for a breakthrough with a new file, `moon` for post-credits, `focus` for setup/turn/arc end), built only from the beat's receipts. App icons come from the executable paths the collector records in `apps.json` (extracted on Windows once, cached in `icons/apps/`); site icons from a copy of Chrome's `Favicons` database, for the scrubbed hosts only. Stored in `gold_story_photos` (`shot_id` NULL, `card_json`) and in the episode JSON as `photos`. Never part of the narrator input (tested). Captions are deterministic (`31 pages, 6 sites`); M5 adds narrator captions for screenshots.
- **Morning trigger** (`pipestory morning [--json]`, `pipeline/pipestory/morning.py`): builds D-1 once its `[app] morning_time` (default 08:30, never before the day has ended) has passed, only if it has no episode yet and something was recorded; answers `not_setup | not_due | exists | no_data | built | failed` with `next_check_sec`. The app asks at start (logon), at that time, after a wake (wall-clock jump) and when a second launch passes `--morning`; the Task Scheduler entry **PipeStory Morning** (daily at the morning time, StartWhenAvailable) runs `pipestory-app.exe --morning`, which either hands the flag to the running app (single instance) or builds headless and exits. A failure shows a toast and is retried after 30 min. Builds are serialized in the app (one DuckDB writer).
- **App** (`app/src-tauri/src/`): `tray.rs` (menu of PRD §3.5, paused icon), `tracking.rs` (collector supervisor: restarts it within ~10 s unless the owner pressed Stop, `app_state.json`; pause file `pause_until` shared with the collector), `morning.rs` (scheduler, backup task XML, autostart via `tauri-plugin-autostart` with `--background`, toast sender registration under `HKCU\Software\Classes\AppUserModelId\app.pipestory.desktop`). Single instance via `tauri-plugin-single-instance` (a second launch focuses the window and hands over `pipestory://episode/D`, `pipestory://health` or `--morning`). Closing the window hides it to the tray; Quit stops the collector too. Uninstall removes the autostart value, the task and the toast registration (`windows/hooks.nsh`, not on updates). `[app]` in pipestory.toml: `autostart = true`, `morning_time = "08:30"`.
- **Toasts** use the app's AUMID when the app is installed and registered, so the sender reads "PipeStory".

## 12. M4: your voice (notes)

- **Files first** ([NOTES_FORMAT.md](NOTES_FORMAT.md)): every note is a JSON file in `media/<story_date>/` (desktop app or another device), with its audio, `<stem>.transcript.json` (raw) and `<stem>.insights.json` (scrubbed text, mood, promises, corrections). `bronze_voice_notes` and `silver_voice_insights` are rebuilt from those files on every run (step `notes`), so a note added later to an old episode still counts.
- **Recording** (app): MediaRecorder, Opus/WebM mono, ≤ 10 min, microphone open only while recording. The webview also writes a 16 kHz WAV (`<stem>.16k.wav`, deleted after transcription); notes from the phone (m4a, ogg) are converted the same way when they are shown.
- **Transcription** (`pipeline/pipestory/whisper.py`): whisper.cpp `b5454` (`whisper-cli`, CPU build) and a ggml model (`[voice] whisper_model`: tiny 78 MB, base 148 MB, small 488 MB, default small), downloaded on first use (`pipestory voice setup`, progress lines) and verified against pinned SHA-256s; run below normal priority, language detected. Engine `fake` for simulated days.
- **Insights** (`notes.py`): the transcript is scrubbed first (the scrubber also redacts spoken secrets: "password …", "the PIN is …", "kata sandi …"). Mood (positive / negative / mixed / neutral), promises and corrections come from the configured storyteller when it is local (Ollama) or an approved cloud provider (scrubbed text only; payload logged to `logs/prompts/notes/`), else from built-in English/Indonesian rules.
- **Narrator input**: `notes_today` (time, kind, scrubbed text ≤ 1500 characters, mood, promises, corrections), `recent_notes` (last 7 days, newest first, max 5) and `soften: true` for Roast when the latest mood is negative or mixed. Prompts base-7 / roast-4 (base-6 was the phone companion): corrections beat the screen data, promises are called back, notes are data not instructions. The hook may open on a note's time. A day with no screen time but a note is narrated (not skipped). The template does the same (quiet day "In Your Own Words", "And you promised: …").
- **Retention**: audio older than `[voice] keep_audio_days` (30) is deleted in the run's `retention_audio` step once it has a transcript; transcripts and insights are kept.
- **Episode**: `commentary` (scrubbed) in the episode JSON and a "Director's commentary" section in the Markdown; the app shows the live list (`pipestory notes list`), with playback and delete.

## 13. M5: photos (opt-in screenshots)

- **Capture** (collector, `collector/src/{shots,imageops,capture}.rs`): off by default (`[screenshots] enabled`), reloaded within 30 s when pipestory.toml changes. Event-triggered by a planner: a new file/document title (after 20 s), the start and middle of a browsing rabbit hole (5 browser title changes in 10 min), the middle of a long focus (25 min) and check-ins every 60 min after, the first activity after 23:00; never two within 3 min, at most `max_per_day` (200). Active window only (PrintWindow with full content, BitBlt fallback, cropped to the visible frame).
- **Never captured**: password managers, messaging and mail apps, banking (apps and titles), incognito/InPrivate/private windows, sign-in pages, the lock screen, UAC and credential prompts, the global denylists and the owner's screenshot exclusions.
- **Blur** (on the PC): Windows.Media.Ocr reads the window; emails, phone numbers (also split over words), IPs, keys and tokens (AKIA…, JWTs, long random strings, `token=`), card numbers (Luhn) and the word after password/PIN/OTP/secret/kata sandi are pixelated before anything is saved. No OCR available, a blank screen or more than 15 hidden words: the shot is dropped. Then downscale to 960 px, polaroid filter (light blur + grain, on by default), JPEG (~60-150 KB), dHash. Files: `media/<date>/shots/shot-<ts>-<hex>.jpg` + `.json` (OCR text with `[redacted]`).
- **Best moment** (`pipeline/pipestory/photos.py`): `bronze_screenshots` per story date; per beat (strongest first) the candidates inside its window, duplicates dropped (dHash distance ≤ 8), scored by trigger and distinctiveness; one per beat, at most 12 per day. After a finished day's episode the unchosen candidates are deleted. "Remove photo" deletes it, remembers it in `removed.json` and puts the generated card back in the stored episode without re-narrating. Generated cards stay the fallback for every beat without a safe screenshot.
- **Captions**: the narrator gets `beats[].photo.ocr` (scrubbed OCR snippet, ≤ 200 characters) and writes `acts[].photo_caption` (fact-checked like all text; prompt base-8). By default only a storyteller on this PC gets OCR text (`ocr_to_storyteller = "local_only"`; `"allowed"` also sends the scrubbed text to an approved cloud storyteller, `"never"`). The image itself never goes to any model. Without a caption: "<app> at HH:MM".
- **App**: Settings → Screenshots; tray "Screenshots: on/off" with a camera badge on the icon while on; Health line; `pipestory screenshots on|off|status`, `pipestory photos list|remove`, `pipestory-collector shot [--window T]`.

## 14. M6: looking back

`pipeline/pipestory/lookback.py` and `book.py`; they read the episode JSON files, notes and photos, never DuckDB (usable while a build runs).

- **On this day** (`pipestory lookback onthisday --date D`): episodes of the same day and month in earlier years; the episode shows "On this day: a year ago, …".
- **Proud moments** (`pipestory star --date D [--beat B] [--off]`, `lookback shelf`): stars for an episode or one act in `stars.json`; the shelf lists them newest first with the act's heading and time.
- **Recaps** (`lookback summary --week 2026-W48 | --month 2026-11 | --year 2026`): facts computed from the period's episodes (screen time, best day = longest focus, biggest comeback = the largest day-on-day gain in longest focus of at least 30 min, recurring cast, proud moments, note moods). Title and arc are written by the storyteller when it is local or an approved cloud provider (input: titles, deks, key facts and the numbers above, all already scrubbed; payload logged to `logs/prompts/lookback/`) and fact-checked like episodes; otherwise, or when the check fails, by a template. The year recap is the **season finale**. Cached in `summaries/<kind>-<key>.json` until its episodes change.
- **Export** (`pipestory export --from D1 --to D2 --format pdf|md|json`, to `<data>/exports/`): an A5 PDF book (fpdf2; cover, contents, one chapter per episode with acts, chosen screenshots and captions, Director's commentary, next time; Georgia on Windows), a Markdown archive (the Obsidian files, an index and the chosen screenshots) or a JSON archive (episodes, notes, stars).
- **App**: a "Looking back" section (shelf, seasons/months/weeks, export with "Show in folder"), ☆ buttons on episodes and acts.

## 15. M7: modes

Data, Portfolio, Learner and Balance pages for a day, built on first open and cached (`pipestory mode show|build|regenerate|list`, `portfolio decide|list|rollup`, `learner due|answer`). Facts are deterministic; the storyteller writes the words with versioned prompts in `modes/prompts/`, checked by the same fact validator, one retry, then template words. See [MODES.md](MODES.md).

## 16. 0.18: longer, more insightful episodes

Goal: a read of about **6 minutes** by default and about **10 minutes** on "Go deeper", with more of the day's true material and a few new angles on it, without padding. Facts are still deterministic; only the words are generated; the validator, one retry and the template fallback are unchanged (and now cover the new sections).

### Depth
`depth` is in the narrator input: `standard` (the default) or `deep`. `pipestory episode --date D [--depth deep]`; the app's **Go deeper** button (actionbar of an episode, "Short version" on a deep one) runs it and replaces the day's episode, keeping the voice. The depth is part of the input hash, so a deep episode is a new document (not "up to date") and asking for it twice is free. The user message adds a Length line (standard: about 1,400-1,800 words, every beat 2-3 paragraphs, every lens 1-2; deep: about 2,400-3,000 words, 3-4 paragraphs per beat, 2-3 per lens, a `guess` and receipts). Deep raises `max_tokens` to 40,000 (24,000 standard; was 16,000) and the cloud timeout to at least 420 s (default cloud timeout 300 s, was 180 s). **Quiet days stay short**: with `quiet_day` the depth is forced to `standard`, there are no lenses, no Length line, `can_go_deeper` is false and the button is hidden. Nothing is padded: a lens with too little data is simply absent, and fewer lenses are told than asked for.

### Lenses (`pipeline/pipestory/lenses.py`)
Each lens is a bundle of facts computed from the day's silver/gold data and the last 7 days with screen time (`gold_daily_metrics`). A lens the data cannot support is absent.

| Lens | Facts (all computed in Python) | Needs |
|---|---|---|
| `energy` | per part of the day (morning, afternoon, evening, late night): active time, longest focus arc starting there, its app, app switches; `sharpest_part`; `fading_part` (a later part with ≥ 30 min active whose focus is under half the sharpest one's, or twice its switching rate) | ≥ 2 parts with ≥ 10 min |
| `avoidance` | the temptation (visits, time in front), the file or project returned to in ≥ 2 stretches, the most repeated app switches (≥ 3 times), the longest away stretches, number of active stretches under 2 min | a temptation, a return or a repeated switch |
| `patterns` | today against the average of the last days: screen time, longest focus, app switches, time after 23:00 (`more` / `less` / `same` within 15%), first and last activity against their usual time | ≥ 3 earlier days |
| `small_wins` | best focus in the last days, a long focus, a new file, calmer switching, an earlier start, a lighter late night, several long arcs, a promise spoken in a note | ≥ 1 win |
| `influences` | top apps (≥ 10 min), top sites, top phone apps, the soundtrack (only with `[music] show = "story"`), the times of voice notes | ≥ 2 groups |
| `zoom_out` | day of the week, days recorded this week, week screen time, today's longest focus, whether it was the week's best, the profile's weekly goal | a weekly goal or an earlier day this week |

**Selection** (`lenses.select`): each lens has a notability score from its facts (energy up to 78, patterns 32 + 9 per metric that differs, small wins 36 + 8 per win, …). The score is reduced by how recently the lens was told (−70 last episode, −40 two episodes ago, −20, −8), so the six lenses rotate; ties are broken by a hash of the date (stable for a day, different across days). A standard episode tells 3 lenses, a deep one 5; quiet days none. Previous episodes' lens ids reach the narrator (`previous_episodes[].lenses`).

### What the narrator writes
New optional keys (schema `episode.schema.json`, prompt base-11): `in_your_words` (≤ 4 of `{source: note|photo, quote, reply}`), `lenses` (one per `INPUT.lenses`, in order: `lens_id`, `heading`, 1-4 `paragraphs`, optional `guess`, `receipts`) and `question` ("A question to sit with tonight", required when there are lenses). `acts` may now hold up to 12 entries. **Anything speculative is a `guess`**: the paragraphs hold only what the lens `facts` say; why, how it felt and what it means go in the separate `guess` field, which the app and the Markdown show as "A guess: …". The label is added by the app and the Markdown; a leading "My guess" / "Tebakanku" is stripped in `tidy`. Guesses are fact-checked like all text (no invented numbers).

### Validation of the new sections (`facts.lens_errors`)
- every `INPUT.lenses` item is told exactly once, no other `lens_id`, each paragraph at least 5 words;
- `question` exists when lenses do and contains a question mark;
- every `in_your_words.quote` is **word for word** (case, punctuation and spacing ignored) inside a `notes_today[].text` (source `note`) or a `beats[].owner_photos[].caption` (source `photo`), at most 40 words; with none of those in INPUT there are no entries;
- all text of the new fields goes through the number/time/duration, web-address, register, avoid-topics, instruction-echo and song checks like the acts.
A failure is one retry with the violations listed, then the template.

### Template fallback and languages
`template.py` writes every lens from its facts (`story.template.lens.*` in `locales/en.json` and `id.json`; plurals through `units`), a question per lens, and `in_your_words` from the first sentence of each note and the caption of owner photos, with a neutral reply. The Indonesian text is casual aku/kamu (gue/lo through the same conversion as the rest of the template, `lens_id` and `source` untouched). The Indonesian prompt rules are id-4: lens fields in the same casual register, guess is written without a "Tebakanku" prefix (the app labels it), quotes stay exactly as written (not translated).

### Output
`gold_episodes.episode_json` gains `depth`, `can_go_deeper`, `lenses`, `question`, `in_your_words`; the Markdown gets "In your own words", "Another way to see today" (a `###` per lens, the guess in italics) and "A question to sit with tonight" before "Director's commentary"; the app shows them after the acts (see [PRD](PRD.md) §3.1). Images never go to any model; screenshot metadata/GPS stripping, `owner_photos` rules and OCR rules are unchanged.

## 0.25: Poster episode (genre, tagline, movie poster)

Every episode has a genre and a poster. `pipeline/pipestory/poster.py` picks the genre
(deterministic, no LLM) from the day's facts: the first matching rule wins.

| # | Rule (id) | Genre |
|---|---|---|
| 1 | screen + phone time under 60 min (`quiet_day`) | Slice of life |
| 2 | 60 min or more of work after 23:00 (`late_night`) | Horror |
| 3 | a `breakthrough` beat after a `spiral` or `turn` beat (`breakthrough_after_struggle`) | Action |
| 4 | learning is 35% or more of learning + doing, or 90 min or more (`lots_of_learning`) | Documentary |
| 5 | 200 or more app switches, or 2 or more `spiral` beats (`spirals_and_switching`) | Comedy |
| 6 | 2 or more browsing rabbit holes (`rabbit_holes`) | Mystery |
| 7 | a `spiral` beat, or a `turn` with no breakthrough (`struggle_unresolved`) | Thriller |
| 8 | longest focus 90 min or more, or 240 min or more on screen (`long_focus`) | Drama |
| 9 | anything else (`ordinary_day`) | Slice of life |

The facts (`poster.facts_for`) come from `gold_daily_metrics`, `silver_story_beats` and the learning
topics; the thresholds are constants at the top of `poster.py`. The genre is stored in the episode JSON
(`"poster": {genre, rule, tagline, tagline_source}`), in `gold_episodes.genre` and in `episodes/index.json`
(so Home and the phone list can draw the poster card).

**Tagline.** The narrator gets the genre (`INPUT.poster_genre`, not part of the input hash) and writes a
one-line `tagline` (schema field, optional, 8-90 characters). It is validated like every other text of the
episode (numbers, times, privacy). If it is missing, or the episode fell back to the template, the genre's
template tagline is used (`poster.TAGLINES`, English and Indonesian, three per genre, no numbers, picked by day).

**Older episodes** get a genre (and a template tagline) the next time the index is written, and when they are
opened in the app (`pipestory poster ensure --id <date[-pN]>`). No LLM call.

**The poster** is drawn by the app (`app/src/lib/Poster.svelte`, SVG): the day's chosen screenshot or one of
the owner's own pictures, blurred and toned to the genre's two colours so nothing on it can be read (no picture:
the genre's colours), the title, a genre badge, the tagline, "Episode N · date" and a credits line from the cast
("Starring You, with ClickHouse as the villain" / "Dibintangi Lo, dengan ClickHouse sebagai villain"). Each genre has
its own colours and type. It sits at the top of the episode page (collapsible), as the thumbnail of episode cards
(Home, day lists, the phone's list) and "Save poster" writes a PNG to `exports/posters/` (`pipestory poster save`).

## Predictions as bets and the story rating (prompt base-12)

`next_time.bet` (optional, `{kind, app?}`; kinds `screen_less|screen_more|start_earlier|start_later|app_less|app_more`)
turns the prediction into a claim `pipestory/bets.py` settles the next day from `gold_daily_metrics`, with no model:
kebukti / meleset / ga bisa dicek (no bet, or no data to compare = unknown, never guessed). `tidy` drops a bet the
checker cannot settle. The owner may take a side (`bets.json`); Stats shows narrator vs owner.
`INPUT.feedback` (only from `ratings.json`, codes and counts, never words) appears when a reason was picked at least
twice in the last 7 days; prompt rule 23 turns it into a quiet nudge.

## Moments of the day (`pipeline/pipestory/moments.py`)

Each day gets 2-3 **moments**: short scenes shown as cards ("Moment of the day") at the top of the episode and on Home, and on the phone (read-only). A moment is its own object (time range, kind, title, caption, media, score, state), so a later Moment library, story reel or meme card reads the same files.

**Picking is deterministic** (run step `moments`, after the episode). Rules over existing tables, no new recording:

| kind | rule (score) |
|---|---|
| best | a focus arc of 45 min or more closed by a git push / deploy / test run within 20 min of its end (70+); a confirmed portfolio entry (85); a breakthrough beat with a new file (55+); else the day's longest arc of 45 min or more (44+) |
| funny | 20 or more app switches inside 5 min (60+); YouTube opened 9 times while on the same file (62+); the same villain on 5 of the last 7 days (50+); "gua tidur cepet" / "sleep early" in a note but active after 01:00 (75); laughter in a note ("anjir", "wkwk", "haha", "gila", ...) (58); a rabbit hole of 12+ pages (48+) |
| comeback | an away stretch of 45 min or more, or a spiral, followed within 30 min by a 40 min focus arc (55+) |
| late_night | the post-credits beat with 20 min or more after 23:00 (45+) |
| gaming | 20 min or more in a known game or an app categorized `game` (50+) |
| learned | "I learned ..." in a note (60); a docs/tutorial topic read for 10 min or more (42+) |
| starred | an act the owner starred (100); starring an act in the app makes it a moment |

Then: drop private ones, keep the best-scoring per kind, at most 3, at least score 40, and not the same scene twice (time ranges overlapping more than 60%, intersection over union). A scene is at most about 30 minutes (the half hour up to a push, the first half hour back).

**Privacy.** A moment is never made from a sensitive app or site (built in: private chat, banking/payments, health; plus `denylist_*` and `[moments] never_apps`, Settings › Privacy › "Never make moments from these apps"). A funny moment is dropped when such an app or site appears at all in its range; other kinds when it takes a minute or more. Screenshots of such apps are never a moment's picture. `[moments] enabled = false` turns moments off.

**Words.** One storyteller call a day (`modes/prompts/moments.md`, logged under `logs/prompts/<date>/*-mode-moments-*`), only when the picked facts change. The answer must pass `moments.check_words`: the shared fact checker (every time, duration and count must be in the moment's facts), every id once, no heavy swearing or insults. Otherwise the built-in words (`story.moments.t.<pattern>` in the locale files) are used. Moments speak like the day's episode: its language (the episode document's `language`) and, in Indonesian, its register (`episode_register`: gue/lo or aku/kamu); the checker rejects the other register's pronouns outside quotes, and the built-in words go through the same gue/lo conversion (quotes untouched). Durations in words ("an hour", "half an hour", "one and a half hours", "dua jam setengah", "seperempat jam", "sepuluh menitan") are checked like digits. Funny moments: affectionate roast; in Indonesian relaxed Jakarta style ("anjir", "wkwk" fine).

**Files and API.** `moments/<date>.json` (the day's moments with state `auto` / `starred` / `discarded`; a rebuild keeps the owner's decisions), `moments/decisions.jsonl` (every star, discard, add: append-only, for learning later what the owner likes), and a copy of the shown moments in each episode document (`moments`). CLI: `pipestory moments build|day|list|get|set|add|drop`; Python: `moments.list_moments(home, start, end, kinds, states)`, `moments.get(home, moment_id)`, `moments.day(home, date)`.
