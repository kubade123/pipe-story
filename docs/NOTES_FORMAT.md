# PipeStory notes: file and row format (v1)

How a voice or text note gets into PipeStory, from the desktop app **and from other devices** (the Android companion's PC-side sync service). The pipeline is the only DuckDB writer: producers only drop files; `pipestory notes process` (run by the app after a recording, and by every `pipestory run`) ingests them.

## 1. Where

```
%LOCALAPPDATA%\PipeStory\media\YYYY-MM-DD\
    note-20261128T013045Z-a1b2c3d4.json     <- the note (required, written LAST)
    note-20261128T013045Z-a1b2c3d4.webm     <- the audio (voice notes only)
```

- `YYYY-MM-DD` = the note's `story_date` (the episode it belongs to, see §3).
- File stem: `note-<recorded_utc as YYYYMMDDTHHMMSSZ>-<8+ lowercase hex>`; the JSON and the audio share it. Producers pick the hex part at random; it must be unique on that device.
- **Atomic delivery:** write the audio first, then the JSON to `<stem>.json.tmp` and rename it to `<stem>.json`. The pipeline ignores audio without a JSON and any `*.tmp`.
- Never modify a delivered JSON; to delete a note, delete both files (the next run removes its rows).

## 2. The JSON

```json
{
  "v": 1,
  "note_id": "android-3f9c2a1e7b-20261128T013045Z-a1b2c3d4",
  "device_id": "android-3f9c2a1e7b",
  "source": "android",
  "kind": "voice",
  "recorded_utc": "2026-11-28T01:30:45Z",
  "story_date": "2026-11-27",
  "duration_sec": 42,
  "audio": "note-20261128T013045Z-a1b2c3d4.m4a",
  "text": null,
  "language": null
}
```

| key | required | meaning |
|---|---|---|
| `v` | yes | format version, `1` |
| `note_id` | yes | globally unique: `<device_id>-<file stem without "note-">`. Primary key of `bronze_voice_notes` |
| `device_id` | yes | same id the device uses everywhere (`dim_device`); desktop: the content of `device_id` in the data folder |
| `source` | yes | `windows` (desktop app) or `android` |
| `kind` | yes | `voice` or `text` |
| `recorded_utc` | yes | RFC 3339 UTC with `Z` |
| `story_date` | yes | `YYYY-MM-DD`: the episode the note belongs to (§3) |
| `duration_sec` | voice | whole seconds, ≤ 600 |
| `audio` | voice | file name (no path) in the same folder |
| `text` | text | the typed note, UTF-8, ≤ 5000 characters |
| `language` | no | `en`, `id` or null (= detect) |

Unknown keys are ignored (kept in bronze as `extra`).

## 3. Which day a note belongs to

The producer decides; the pipeline never re-dates a note.

- Recorded **from an episode** (desktop episode page, or the phone showing episode D): `story_date = D`. It is that episode's Director's commentary and feeds episode D+1.
- Recorded **from the tray / home screen** with no episode open: the current story day (local time minus the day start, default 04:00): a note at 01:30 on the 28th belongs to the 27th.

## 4. Audio

| format | extension | notes |
|---|---|---|
| Opus in WebM | `.webm` | what the desktop app records (MediaRecorder, mono) |
| Opus in Ogg | `.ogg`, `.opus` | |
| AAC in MP4 | `.m4a` | Android `MediaRecorder` default (AAC_ADTS/MPEG_4) |
| PCM WAV | `.wav` | 16-bit, mono, any rate |

Mono, ≤ 10 minutes, ≤ 25 MB. Before transcription the desktop app converts it to 16 kHz WAV (`<stem>.16k.wav`, deleted after transcription). Audio is **never** uploaded, never sent to any model off the PC, and deleted after `[voice] keep_audio_days` (default 30); transcripts are kept.

## 5. What the pipeline does with it

1. `bronze_voice_notes` (one row per JSON): note_id, device_id, source, kind, recorded_utc, story_date, duration_sec, audio_path, text, language, source_file, ingested_at.
2. Transcription (voice): local whisper.cpp, low priority; the transcript is written to `<stem>.transcript.json` beside the note (`{"text", "language", "model", "engine"}`), so the DuckDB file can always be rebuilt from the media folder. Since 0.17 the file also carries `"words": [{"w", "start", "end"}]` (seconds, from whisper.cpp token timestamps; `fake` engine: even timing), which the app uses for the synced player: paragraphs (break after a sentence end at a pause ≥ 0.8 s, or any pause ≥ 2 s), the word being spoken highlighted, click a word or paragraph time to seek. Older transcripts get their words on demand (`pipestory notes process --retime <note_id>` re-transcribes the audio; the stored text and insights are not touched). Words are raw (unscrubbed) and stay in this file: they are never put in `silver_voice_insights` or sent to any model, which keep using the scrubbed plain text.
3. `silver_voice_insights`: transcript **scrubbed** (same scrubber as titles), mood, promises, corrections. Only the scrubbed text ever reaches a model.
4. The episode of `story_date` shows it as Director's commentary; the next episodes get the mood, promises and corrections as memory.

## 6. Example: a text note from the phone

```json
{"v":1,"note_id":"android-3f9c2a1e7b-20261127T120501Z-0be1c2d3","device_id":"android-3f9c2a1e7b","source":"android","kind":"text","recorded_utc":"2026-11-27T12:05:01Z","story_date":"2026-11-27","text":"Lunch with the team took longer than planned, worth it.","language":"en"}
```
