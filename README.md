# PipeStory

A self-writing life journal for Windows 11. PipeStory quietly gathers what happened during your day, turns it overnight into a titled, narrated episode, and invites you to add your own voice. Local and private by default.

- Product requirements: [docs/PRD.md](docs/PRD.md)
- Data model and diagrams: [docs/DATA_MODEL.md](docs/DATA_MODEL.md)
- Journal UI mockup: [docs/mockups/journal.html](docs/mockups/journal.html)

Status: milestone M1 (Foundations) in progress. Owner test guide: [docs/TESTING-M1.md](docs/TESTING-M1.md).

## Repository layout (M1)

| Path | What |
|---|---|
| `collector/` | Rust crate, binary `pipestory-collector`: polls the foreground window every 5 s and writes change-only segments to `%LOCALAPPDATA%\PipeStory\spool\YYYY-MM-DD.jsonl`. Windows API code lives in `src/win.rs`; everything else is platform-independent and unit-tested. |
| `pipeline/` | Python package `pipestory` (DuckDB): spool + Chrome ingest, bronze → silver → gold, scrubber, data-quality checks, HTML report. CLI: `pipestory run|report|ops --date YYYY-MM-DD|today|yesterday`. |
| `scripts/m1-check.ps1` | Interactive owner check on Windows. |
| `.github/workflows/ci.yml` | Linux + Windows CI; builds `pipestory-m1-windows.zip`. |

## Development

```sh
cd collector && cargo test                     # segment state machine, gap guard, day boundary, JSONL
cd pipeline && pip install -e '.[dev]' && pytest
PIPESTORY_HOME=/tmp/ps pipestory run --date 2026-11-27   # data folder override (tests, Linux)
```
