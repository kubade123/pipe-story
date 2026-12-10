# PipeStory

A self-writing life journal for Windows 11. PipeStory quietly gathers what happened during your day, turns it overnight into a titled, narrated episode, and invites you to add your own voice. Local and private by default.

- Product requirements: [docs/PRD.md](docs/PRD.md)
- Data model and diagrams: [docs/DATA_MODEL.md](docs/DATA_MODEL.md)
- Journal UI mockup: [docs/mockups/journal.html](docs/mockups/journal.html)

Status: milestone M6 (Looking back: on this day, week/month recaps, proud moments, seasons, PDF book and archives). Owner test guides: [docs/TESTING-M6.md](docs/TESTING-M6.md) (current), [docs/TESTING-M5.md](docs/TESTING-M5.md), [docs/TESTING-M4.md](docs/TESTING-M4.md), [docs/TESTING-M3.md](docs/TESTING-M3.md), [docs/TESTING-M2.md](docs/TESTING-M2.md), [docs/TESTING-M1.md](docs/TESTING-M1.md). Self-testing: [docs/SELFTEST.md](docs/SELFTEST.md). Releases, auto-update and the version script: [docs/RELEASING.md](docs/RELEASING.md). Narrator rules: [docs/NARRATOR.md](docs/NARRATOR.md).

## Repository layout

| Path | What |
|---|---|
| `collector/` | Rust crate, binary `pipestory-collector`: polls the foreground window every 5 s and writes change-only segments to `%LOCALAPPDATA%\PipeStory\spool\YYYY-MM-DD.jsonl`. Windows API code lives in `src/win.rs`; everything else is platform-independent and unit-tested. |
| `pipeline/` | Python package `pipestory` (DuckDB): spool + Chrome ingest, bronze → silver → gold, scrubber, data-quality checks, HTML report, story beats and cast (`story.py`), narrator engine with LLM providers, fact validator, Markdown and toast (`narrator/`). CLI: `pipestory run|episode|episodes|morning|notes|voice|llm-check|report|ops|simulate`. Notes: `notes.py`, `whisper.py` ([docs/NOTES_FORMAT.md](docs/NOTES_FORMAT.md)). Generated snapshot cards: `snapshots.py`. |
| `app/` | Tauri v2 + Svelte 5 app: journal, Settings, Health, first-run wizard; tray, collector supervisor, pause, morning trigger, single instance, autostart (`src-tauri/src/{tray,tracking,morning}.rs`). |
| `scripts/m1-check.ps1`, `scripts/m2-check.ps1` | Interactive owner checks on Windows. |
| `.github/workflows/ci.yml` | Linux + Windows CI; builds the app installer and `pipestory-m2-windows.zip`. |

## Development

```sh
cd collector && cargo test                     # segment state machine, gap guard, day boundary, JSONL
cd pipeline && pip install -e '.[dev]' && pytest
PIPESTORY_HOME=/tmp/ps pipestory run --date 2026-11-27   # data folder override (tests, Linux)
pipestory episode --date 2026-11-27 --voice noir --json  # episode only
cd app && npm ci && npm run check && npm test && npm run dev   # viewer with demo data in a browser
```

The Tauri shell (`app/src-tauri`) builds on Windows (CI); the pipeline is a PyInstaller one-folder build (`pwsh tools/ci/pyinstaller.ps1` -> `dist/pipestory/pipestory.exe` + `dist/pipestory/pipeline/`), staged for `npx tauri build` with `pwsh tools/ci/stage_sidecars.ps1 -Pipeline dist\pipestory -Collector <pipestory-collector.exe>` (the exe as the sidecar, its `pipeline` folder as a bundled resource next to it). One folder, not one file: a one-file exe unpacks itself on every start (~2 s per Stats answer on Windows).
