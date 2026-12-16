# PipeStory — Data Model v2

Companion to [PRD.md](PRD.md). All timestamps are stored in UTC. `story_date` is the only local-time column: the local day D under the configured 04:00 day boundary. Every event row carries `device_id` and `source` so new devices plug in without schema changes.

## 1. End-to-end data flow

The collector is the only process running during day D and never touches DuckDB. The pipeline (Python sidecar) is the single DuckDB writer.

```mermaid
flowchart LR
  subgraph SRC["Sources"]
    W["Foreground window, idle, lock, power<br/>(Windows 11)"]
    C["Chrome History DBs<br/>(per profile)"]
    S["Active-window screenshots<br/>(opt-in)"]
    V["Voice / text notes<br/>(on demand)"]
    F["Future: phone, 2nd PC,<br/>calendar, health, music"]
  end
  subgraph L0["Capture (Tauri app, Rust)"]
    COL["Collector<br/>poll 5s, emit on change"]
    PRIV["Capture-time privacy<br/>denylists, pause"]
    SP[("spool/YYYY-MM-DD.jsonl")]
    MEDIA[("media/YYYY-MM-DD/<br/>shots + audio")]
  end
  subgraph BATCH["Morning pipeline (Python sidecar, single DuckDB writer)"]
    direction LR
    subgraph BR["Bronze"]
      BW[("bronze_window_segments")]
      BC[("bronze_chrome_visits")]
      BS[("bronze_screenshots")]
      BV[("bronze_voice_notes")]
    end
    subgraph SV["Silver"]
      TL[("silver_activity_timeline")]
      TA[("silver_tab_attribution")]
      FA[("silver_focus_arcs")]
      CH[("silver_browse_chains")]
      VI[("silver_voice_insights")]
      SB[("silver_story_beats")]
    end
    subgraph GD["Gold"]
      FU[("fct_app_usage_daily")]
      FH[("fct_activity_hourly")]
      GM[("gold_daily_metrics")]
      GP[("gold_story_photos")]
      GE[("gold_episodes")]
    end
  end
  subgraph OUT["Narrate and deliver"]
    SCR["Scrubber"]
    NAR["Narrator engine<br/>beats + cast + memory + profile"]
    LLM["LLM<br/>Ollama default"]
    VAL["Fact validator"]
    UI["Journal UI (Tauri)"]
    MD["stories/YYYY-MM-DD-epNN.md"]
    TO["Toast"]
  end
  W --> COL
  S --> COL
  COL --> PRIV
  PRIV --> SP
  PRIV --> MEDIA
  V --> MEDIA
  F -.->|"same event contract"| SP
  SP --> BW
  C -->|"copy History + journal"| BC
  MEDIA -->|"OCR blur, phash"| BS
  MEDIA -->|"Whisper, local"| BV
  BW --> TL
  TL --> TA
  BC --> TA
  TL --> FA
  TA --> CH
  BV --> VI
  FA --> SB
  CH --> SB
  TL --> SB
  TL --> FH
  TL --> FU
  BS --> GP
  SB --> GP
  FU --> GM
  FH --> GM
  SB --> GM
  VI --> GM
  GM --> SCR --> NAR --> LLM --> VAL --> GE
  GP --> GE
  GE --> UI
  GE --> MD
  GE --> TO
  UI -->|"voice note for day D"| V
```

## 2. What each layer owns

| Layer | Contents | Rebuild | Retention |
|---|---|---|---|
| Spool / media | Raw JSONL events, screenshot candidates, audio files | Source of truth for bronze | Spool 30 days; unchosen shots deleted after build; audio 30 days |
| Bronze | Exactly what was captured, with lineage (`source_file`, `ingested_at`) | Delete-insert per `story_date` | 30 days (screenshots/voice rows follow their media) |
| Silver | Cleaned timeline, tab attribution, arcs, chains, beats, voice insights | Fully rebuildable from bronze | Kept |
| Gold | Facts at fixed grain, daily metrics, chosen photos, episodes | Rebuildable from silver (episodes regenerate with `--force`) | Kept forever |
| Dims | Devices, apps, domains, cast members | Loaded from config and history | Kept |
| Ops | Pipeline runs and data-quality checks | Append-only | 1 year |

## 3. Entity-relationship model

```mermaid
erDiagram
  dim_device {
    varchar device_id PK
    varchar kind "windows|android|ios|..."
    varchar name
  }
  dim_app {
    varchar app_key PK "exe or package name"
    varchar display_name
    varchar category
    boolean is_passive
  }
  dim_domain {
    varchar domain PK
    varchar category
    boolean is_work
  }
  dim_cast_member {
    varchar cast_id PK
    varchar kind "app|domain|project|file"
    varchar ref_key
    varchar role "villain|temptation|sidekick|..."
    int appearances
    date first_seen
    date last_seen
  }
  bronze_window_segments {
    bigint segment_id PK
    varchar device_id FK
    varchar source
    timestamp start_utc
    timestamp end_utc
    varchar app_key
    varchar window_title
    varchar state
    date story_date
  }
  bronze_chrome_visits {
    bigint visit_id PK
    varchar device_id FK
    varchar profile
    timestamp visit_utc
    varchar url
    varchar domain
    varchar page_title
    double visit_duration_sec
    date story_date
  }
  bronze_screenshots {
    bigint shot_id PK
    varchar device_id FK
    timestamp captured_utc
    varchar app_key
    varchar trigger
    varchar path
    varchar phash
    int ocr_redactions
    date story_date
  }
  bronze_voice_notes {
    varchar note_id PK "device_id + file stem"
    varchar device_id FK
    varchar source "windows|android"
    timestamp recorded_utc
    date story_date
    int duration_sec
    varchar audio_path
    varchar kind "voice|text"
    text text "text notes"
  }
  silver_activity_timeline {
    bigint segment_id PK
    date story_date
    varchar device_id FK
    timestamp start_utc
    timestamp end_utc
    varchar app_key FK
    varchar title_scrubbed
    varchar state
    int duration_sec
  }
  silver_tab_attribution {
    bigint segment_id PK
    bigint visit_id FK
    varchar domain FK
    varchar match_type
  }
  silver_focus_arcs {
    varchar arc_id PK
    date story_date
    timestamp start_utc
    timestamp end_utc
    varchar primary_app FK
    int switch_count
    int active_sec
  }
  silver_browse_chains {
    varchar chain_id PK
    date story_date
    timestamp start_utc
    timestamp end_utc
    int page_count
    int distinct_domains
    boolean is_rabbit_hole
  }
  silver_voice_insights {
    varchar note_id PK
    date story_date
    text transcript_scrubbed
    varchar language
    varchar mood
    json promises
    json corrections
  }
  silver_story_beats {
    varchar beat_id PK
    date story_date
    varchar beat_type "setup|spiral|interlude|turn|breakthrough|post_credits"
    timestamp start_utc
    timestamp end_utc
    json receipts
    json cast_ids
  }
  fct_app_usage_daily {
    date story_date PK
    varchar device_id PK
    varchar app_key PK
    int active_sec
    int passive_sec
    int late_night_sec
  }
  fct_activity_hourly {
    date story_date PK
    varchar device_id PK
    int local_hour PK
    int active_sec
    int switch_count
  }
  gold_daily_metrics {
    date story_date PK
    json metrics_json
    double coverage_pct
    timestamp built_at
  }
  gold_story_photos {
    date story_date PK
    varchar beat_id PK
    bigint shot_id FK "null = generated card"
    varchar caption
    varchar image_path
  }
  gold_episodes {
    date story_date PK
    int episode_no
    varchar title
    varchar voice
    json episode_json
    text episode_markdown
    varchar validation_status
    varchar model
    varchar prompt_version
    int user_rating
    boolean starred
    timestamp generated_at
  }
  ops_pipeline_runs {
    varchar run_id PK
    varchar step PK
    date story_date
    varchar status
    int rows_in
    int rows_out
    timestamp started_at
    timestamp ended_at
  }

  dim_device ||--o{ bronze_window_segments : "captured on"
  dim_device ||--o{ bronze_chrome_visits : "captured on"
  dim_device ||--o{ bronze_screenshots : "captured on"
  dim_device ||--o{ bronze_voice_notes : "recorded on"
  bronze_window_segments ||--|| silver_activity_timeline : "cleaned into"
  dim_app ||--o{ silver_activity_timeline : "categorizes"
  silver_activity_timeline ||--o| silver_tab_attribution : "chrome segments"
  bronze_chrome_visits ||--o{ silver_tab_attribution : "matched visit"
  dim_domain ||--o{ silver_tab_attribution : "categorizes"
  silver_activity_timeline }o--|| silver_focus_arcs : "grouped into"
  silver_tab_attribution }o--o| silver_browse_chains : "grouped into"
  bronze_voice_notes ||--|| silver_voice_insights : "transcribed into"
  silver_focus_arcs }o--o{ silver_story_beats : "evidence for"
  silver_browse_chains }o--o{ silver_story_beats : "evidence for"
  dim_cast_member }o--o{ silver_story_beats : "appears in"
  silver_story_beats ||--o| gold_story_photos : "illustrated by"
  bronze_screenshots ||--o| gold_story_photos : "chosen shot"
  silver_story_beats }o--|| gold_daily_metrics : "summarized"
  silver_voice_insights }o--|| gold_daily_metrics : "memory for next day"
  fct_app_usage_daily }o--|| gold_daily_metrics : "rolled up"
  fct_activity_hourly }o--|| gold_daily_metrics : "rolled up"
  gold_daily_metrics ||--o| gold_episodes : "narrated as"
  gold_story_photos }o--|| gold_episodes : "pictured in"
  ops_pipeline_runs }o--|| gold_daily_metrics : "audits"
```

## 4. Table grain and keys

| Table | Layer | One row is | Key | Built from |
|---|---|---|---|---|
| bronze_window_segments | Bronze | A span where app, title and state stayed the same | segment_id | Spool JSONL for D |
| bronze_chrome_visits | Bronze | One Chrome visit in one profile | profile + Chrome visit id | Copied History DB, filtered to D |
| bronze_screenshots | Bronze | One screenshot candidate (after OCR blur) | shot_id | `media/<D>/shots/shot-*.json` written by the collector (M5) |
| bronze_voice_notes | Bronze | One voice or text note (any device) | note_id | `media/<date>/note-*.json`, rebuilt on every run ([NOTES_FORMAT.md](NOTES_FORMAT.md)) |
| bronze_media_plays | Bronze | One play: a song or video while it was playing (0.15 music) | story_date + play_id | `spool/media/<D>.jsonl` (PC collector, `source = "media"`) and `inbox/android/<dev>/media-*.jsonl` (phone, `source = "android_media"`), denylists applied |
| bronze_health | Bronze | One Health Connect sleep session or one hour of steps from the phone, latest value per id; anything touching a phone pause dropped. Empty unless `[health] phone = true` | story_date + health_id | `inbox/android/<dev>/health-*.jsonl` |
| bronze_calendar_events | Bronze | One Google Calendar event touching the story day (declined, cancelled never stored; no names or emails). Empty unless `[calendar] on = true` ([CALENDAR.md](CALENDAR.md)) | story_date + event_id | `calendar/events.json` |
| silver_activity_timeline | Silver | A cleaned segment: no overlaps, sleep gaps cut, title scrubbed | segment_id | bronze_window_segments, dim_app |
| silver_tab_attribution | Silver | A Chrome segment matched to the visit in front | segment_id | Timeline + visits (title match, else nearest ±2 min) |
| silver_focus_arcs | Silver | A run of related work with gaps under 10 min | arc_id | silver_activity_timeline |
| silver_browse_chains | Silver | A visit sequence with no gap over 15 min | chain_id | silver_tab_attribution, dim_domain |
| silver_voice_insights | Silver | A scrubbed transcript with mood, promises, corrections | note_id | bronze_voice_notes (local Whisper + LLM) |
| silver_story_beats | Silver | One candidate story beat for D | beat_id | Arcs, chains, timeline (deterministic SQL) |
| silver_music_tracks | Silver | One listen: plays of a track under 5 min apart merged (PC and phone), ≥ 30 s, scrubbed, classified music or not, tied to a beat | listen_id | bronze_media_plays, silver_story_beats ([PRD §5.6](PRD.md#56-music-the-episodes-soundtrack-015)) |
| silver_health | Silver | One night or nap (`value` = seconds asleep; overlaps from two sources counted once, wake-ups under 1 h bridged) or one hour of steps (`value` = the largest count of any phone) | story_date + kind + start_utc | bronze_health |
| silver_calendar_events | Silver | Events clipped to the story day, titles and places scrubbed, kind meeting/block/away | story_date + start_utc | bronze_calendar_events |
| fct_app_usage_daily | Gold | One app on one device on one day | story_date + device_id + app_key | silver_activity_timeline |
| fct_activity_hourly | Gold | One local hour on one device on one day | story_date + device_id + local_hour | silver_activity_timeline |
| gold_daily_metrics | Gold | All numbers, beats and memory for D in one JSON document | story_date | Gold facts, beats, last 7 days of insights |
| gold_story_photos | Gold | The picture for one beat (screenshot or generated card) | story_date + beat_id | Screenshots + beats |
| gold_episodes | Gold | The episode for D | story_date | gold_daily_metrics via scrubber, narrator, LLM, validator |
| dim_cast_member | Dim | A recurring character across episodes | cast_id | Beats history |
| ops_pipeline_runs | Ops | One step of one run | run_id + step | Each pipeline step |

## 5. Daily timing

```mermaid
sequenceDiagram
  autonumber
  participant U as You
  participant APP as PipeStory app (Rust)
  participant SP as Spool + media
  participant PY as Pipeline (Python)
  participant DB as DuckDB
  participant LLM as Ollama
  Note over U,SP: Day D, 04:00 to 04:00
  U->>APP: work, browse, go idle, lock, sleep
  APP->>SP: segment on every change, optional screenshots
  Note over U,PY: D+1, 08:30 or first logon/unlock/wake
  APP->>PY: run --date D
  PY->>DB: episode exists for D?
  alt already built
    PY-->>APP: done (idempotent)
  else not built
    PY->>DB: bronze, silver, gold, data-quality checks
    PY->>DB: pick beats, photos, load last 7 episodes + voice insights
    PY->>LLM: scrubbed beats, cast, memory, profile
    LLM-->>PY: episode JSON
    PY->>PY: validate facts (retry once, else template)
    PY->>DB: write gold_episodes
    APP-->>U: toast, open Episode N
  end
  U->>APP: record voice note on Episode N
  APP->>SP: save audio
  PY->>DB: transcribe locally, store insights for Episode N+1
```

## 6. Modelling rules

1. **UTC in storage, local time only in output.** `story_date` is derived once in bronze with the configured day start.
2. **Every rebuild replaces a whole partition.** Each step deletes and rewrites `story_date = D`, so backfills and reruns never duplicate rows.
3. **Segments, not polls.** Duration is `end_utc - start_utc`; a gap over 15 s closes a segment.
4. **Device-ready from day one.** Every event row has `device_id` and `source`; new sources write the same bronze contract.
5. **Privacy at two points.** Denylists at capture or ingest (never stored), scrubber in silver before anything reaches gold or an LLM.
6. **The LLM sees gold only.** No bronze rows, screenshots or audio in prompts. Every number in an episode must exist in `metrics_json`.
7. **Facts are deterministic, words are generated.** Beats, cast roles and photo choices are computed in SQL; the LLM only narrates them.
8. **Modes (M7).** `gold_episodes` is keyed by `story_date + mode` (older databases are migrated on open), with `silver_work_items`, `silver_learning_topics`, `dim_skill` and `gold_portfolio_entries`. Story is built every morning; other modes on first open ([MODES.md](MODES.md)).
9. **Several episodes a day (0.17).** `gold_episodes` is keyed by `story_date + mode + part`. Part 1 is the day's first episode and keeps the plain-date id and files (`episodes/2026-12-02.json`); part N >= 2 has the id `2026-12-02-p2` (`episodes/2026-12-02-p2.json`, `voices/2026-12-02-p2.<voice>.json`). `window_start_utc` / `window_end_utc` are the span a part tells (NULL = the whole day, how every episode before 0.17 was built, so old rows migrate as part 1). `episode_no` is the rank of (day, part). The Home button "Build new episode" (`pipestory new-episode`) refreshes today and tells what happened since the last episode's end (or the day start); under 10 minutes of new screen/phone time it makes no episode and says so. The morning build of a day that has on-demand episodes tells the rest of the day as the next part (or closes the day when there is too little). A part only sees the beats that start inside its window, so a beat belongs to one episode. `episodes/index.json` has one entry per episode (`id`, `part`, `parts`, `window`); the phone syncs each by `id`. Stars, saved, notes, stats and mode pages stay per day.
9b. **Poster episode (0.25).** `gold_episodes.genre` (and `episode_json.poster`) hold the episode's genre, picked by `poster.pick_genre` from the day's facts ([NARRATOR.md, "0.25: Poster episode"](NARRATOR.md)); older rows get it on the next index write.
9. **Music is a soundtrack, not screen time (0.15).** Plays never enter the timeline or totals; `gold_daily_metrics.music` holds the day's listens (what counts follows `[music] counts`), top tracks and artists. The narrator sees them only with `[music] show = "story"`.
9c. **Moments (moments.py).** A day's 2-3 moments live in `moments/<date>.json` (not DuckDB: the app and the phone read files), one object each: `moment_id` (`<date>-<kind>-<HHMM>`), `kind`, `start`/`end` (local) and `start_utc`/`end_utc`, `title`, `caption`, `facts` (what the rules found), `signals`, `score`, `media` (`photo` entries shaped like episode photos, `voice` = note id + seconds, `song`), `state` (`auto` / `starred` / `discarded`), `episode_ids`. Picked by rules from silver/gold after the episode (run step `moments`); decisions in `moments/decisions.jsonl`; a copy of the shown ones in each episode document. Rules: [NARRATOR.md, "Moments of the day"](NARRATOR.md).
9d. **Sleep and steps (health.py).** `gold_daily_metrics.health` = `bedtime`, `wake`, `sleep_sec` (the longest sleep of 3 h or more ending inside the story day, i.e. the night woken from that morning), `steps` (day total) and `burst` (the best hour, if 1,500 or more). The narrator gets it as `INPUT.health` with its own rules (`prompts/health.md`); the fact checker keeps it out of the title and tagline, so posters and reels never show it.
10. **Categories come from config.** `dim_app`, `dim_domain` and denylists load from `pipestory.toml`.

## Where the data folder is, and how long things are kept (Settings › Storage)

- **Folder**: `PIPESTORY_HOME` if set (then Settings cannot move it); else the `home` in `%LOCALAPPDATA%\PipeStory\location.json`; else `%LOCALAPPDATA%\PipeStory`. The app, the pipeline (`config.data_home`), the collector and `pipestory-sync` read the same file, so no environment variable is needed.
- **Move data folder** (`pipestory storage move --to DIR`, run by the app): refuses a folder inside the current one, one that contains it, a non-empty one, a read-only one, or one without enough free space (size of the data + 64 MB). The app stops the collector and the phone sync, the pipeline copies every file, checks the file count and each file's size, then writes `location.json` (with `previous` = the old folder); the app restarts the services. A failed copy deletes the half-copied new folder and changes nothing. The old folder stays until **Delete old folder** (`storage delete-old`; the default folder keeps `location.json`).
- **Retention** (`pipestory.toml`): `retention_bronze_days` (30, raw spool/bronze rows, run step `retention`), `[voice] keep_audio_days` (30, audio only; transcripts stay, `retention_audio`), `[screenshots] keep_unchosen_days` (0 = delete when the episode is built, `photos.prune_unchosen`; N = keep N days) and `keep_chosen_days` (0 = forever; N = delete the pictures an episode used after N days). The last two are swept by the `retention_shots` step (`storage.sweep_screenshots`). `pipestory storage info` reports the space each kind uses.
