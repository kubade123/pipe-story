# CI: two tiers

Two workflows, `.github/workflows/ci.yml` (Linux, web UI, Windows) and
`.github/workflows/android.yml` (phone app). Each starts with a `plan` job that picks the
tier and the jobs, and ends with two gates.

| tier | when | ci.yml | android.yml (only when `mobile/`, `app/`, `tools/android-e2e/` or the workflow changed) |
|---|---|---|---|
| **FAST** | every push to a pull request | `linux` (cargo fmt/clippy/test of the collector, i18n check, pytest, svelte-check, vitest, vite build), `web UI e2e` (every screen, EN + ID, desktop + phone; not for docs-only changes) | `sync` (sync service cargo test, phone UI svelte-check + vitest), `apk` (debug + signed release APKs, permission and 16 KB checks) |
| **FULL** | pull requests that are **ready for review** (not drafts) or carry the label **`full-ci`**; the merge queue; pushes to `main` and `release/**`; manual runs (*Run workflow*, tier `full`) | FAST plus `windows` (collector, pipestory.exe, NSIS installer, app cargo test + clippy), then in parallel `windows pytest` (with real speech-to-text), `windows (smoke, installer, PowerShell 5.1)`, `windows UI smoke` (the installed app: wizard, health, one episode, single instance, tray) and `windows update e2e` (old version -> this installer from a local signed feed); the last two are skipped for changes that cannot affect them, e.g. `mobile/` only | FAST plus the emulator e2e (API 34), the update e2e (old APK -> new, tampered APKs refused; its old APK is built only in this tier) and the release cold starts: API 26 + API 36 16 KB pages on pull requests and the merge queue, all six (26, 30, 34, 35, 36, 36 16 KB) on `main`, `release/**` and manual runs |

Pull requests from drafts get the FAST signal in about 5 minutes. Mark the pull request
ready for review (or add `full-ci`) to run FULL; every later push to it runs FULL again,
and a new push cancels the older run. Pull requests are the only event with path filters:
pushes to `main`, the merge queue and manual runs run every job.

Releases (`release.yml`, tags `v*`) are not tiered: they build, sign and publish as before.

The live LLM evaluation is not in CI (it runs on the VPS on request, `tools/selftest.sh --live`).

## Gates and the required checks

| name | kind | what it says |
|---|---|---|
| `ci-fast` | check (job) | every FAST job of ci.yml that the plan chose passed |
| `android-fast` | check (job) | every FAST job of android.yml that the plan chose passed |
| `ci/full` | commit status | `pending` while FULL runs **and on FAST-only runs** ("FULL not run: draft"), then `success` / `failure` |
| `android/full` | commit status | the same for android.yml |

Branch protection for `main` should require exactly these four. The FULL verdicts are
commit statuses, not job checks, on purpose: a job that is skipped counts as passed for a
required check, so a draft's FAST-only run would otherwise satisfy FULL. A FAST-only run
leaves `ci/full` pending, which blocks the merge until FULL ran on that commit. A path
filter that leaves a job out is fine (the gate knows which jobs the plan expected); an
expected job that is skipped, failed or cancelled turns the gate red.

Pull requests from forks: their token cannot write statuses, so `ci/full` and
`android/full` never appear; a maintainer runs the workflows by hand on a branch.

## Caches and flaky downloads

The repository has 10 GB of Actions cache. Big caches are saved only by `main` (pull
requests restore them): Rust (`Swatinem/rust-cache`, `save-if` main), the emulator system
images pull requests use (API 26 google_apis, API 34 default, API 36 google_apis_ps16k;
`.github/actions/android-emulator-deps`). Small ones are saved anywhere: npm and pip
downloads, the Playwright browser, `pipestory.exe` + its `pipeline` folder (PyInstaller one-folder build,
keyed on the pipeline, `tools/ci/pyinstaller.ps1` and ci.yml), whisper.cpp + the tiny model (keyed on `pipeline/pipestory/whisper.py`).

Downloads that used to fail a run are retried with backoff: the emulator, platform and
system images (`sdkmanager`, before `android-emulator-runner` starts), the NDK, the
Playwright browser, msedgedriver, and whisper.cpp + the tiny model
(`tools/ci/fetch_whisper.py`: the cache, then this repository's **`ci-mirror`**
pre-release, then upstream; every file checked against the SHA-256 pinned in
`whisper.py`). The `ci-mirror` release holds MIT-licensed copies (whisper.cpp, the
OpenAI Whisper tiny model in ggml format) with their licence files; PipeStory itself still
downloads from upstream. When `WHISPER_RELEASE` changes, upload the new files there
(names in `tools/ci/fetch_whisper.py`); until then CI falls back to upstream.
