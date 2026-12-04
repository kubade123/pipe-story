# CI: fast iteration, two tiers

Two workflows, `.github/workflows/ci.yml` (Linux, web UI, Windows) and
`.github/workflows/android.yml` (phone app). Each starts with a `plan` job that picks the
tier and the jobs, and ends with two gates.

| tier | when | ci.yml | android.yml (only when `mobile/`, `app/`, `tools/android-e2e/` or the workflow changed) |
|---|---|---|---|
| **FAST** | every push to a pull request | `linux` (cargo fmt/clippy/test of the collector, i18n check, pytest, svelte-check, vitest, vite build), nothing else | `sync` (sync service cargo test, phone UI svelte-check + vitest) |
| **FULL** (opt-in) | the label **`full-ci`** on a pull request; the nightly run (03:17 UTC+7); pushes to `release/**`; manual runs (*Run workflow*, tier `full`). **Never** on ready-for-review, never on a push to `main` | FAST plus `web UI e2e` (every screen, EN + ID, desktop + phone; not for docs-only changes), `windows` (collector, pipestory.exe, NSIS installer, app cargo test + clippy), then in parallel `windows pytest` (with real speech-to-text), `windows (smoke, installer, PowerShell 5.1)`, `windows UI smoke` (the installed app: wizard, health, one episode, single instance, tray) and `windows update e2e` (old version -> this installer from a local signed feed); the last two are skipped for changes that cannot affect them, e.g. `mobile/` only | FAST plus `apk` (debug + signed release APKs, permission and 16 KB checks), the emulator e2e (API 34), the update e2e (old APK -> new, tampered APKs refused; its old APK is built only in this tier) and the release cold starts: API 26 + API 36 16 KB pages on labelled pull requests and nightly, all six (26, 30, 34, 35, 36, 36 16 KB) on `release/**` and manual runs |

Every pull request, draft or ready, gets only the FAST signal (about 1.5 minutes: the Linux unit tests; no web e2e, no APK, no Windows). Add
`full-ci` to run FULL on that pull request (each later push runs it again). Marking a
pull request ready for review starts nothing and waits for nothing. Pull requests are the
only event with path filters: pushes, the nightly run and manual runs run every job.

Releases (`release.yml`, tags `v*`) are not tiered: they build, sign and publish as before.
The Windows installer and the APKs are built automatically only there, plus the nightly FULL
run (a check that they still build); a tag push no longer also starts ci/android.

## One-command release

```sh
gh workflow run release-now.yml -f bump=minor            # or: -f bump=patch  [-f channel=stable]
```

First merge the release notes of both tags (`docs/releases/v<desktop>-preview.{en,id}.md`
and `v<android>-android-preview.{en,id}.md`; the workflow stops early if they are missing).
`release-now.yml` (run on `main`) then bumps desktop and Android with `tools/bump_version.py`,
commits `Release desktop X / Android Y` to `main`, pushes the tags and starts `release.yml` on
each tag. A tag pushed with the default `GITHUB_TOKEN` does **not** trigger `release.yml`, so
the workflow dispatches it (`gh workflow run release.yml --ref <tag>`); with the secret
`RELEASE_TOKEN` the tag push triggers it itself and no dispatch is made.

Pushing the bump to `main` needs a token that may bypass the required checks: `main` requires
`ci-fast` and `android-fast` and the default `GITHUB_TOKEN` cannot pass them. Set the repository
secret **`RELEASE_TOKEN`** (owner's fine-grained token: Contents + Actions write on this
repository; `enforce_admins` is off, so an admin token may push). Without it the push is
rejected and nothing is tagged.

The live LLM evaluation is not in CI (it runs on the VPS on request, `tools/selftest.sh --live`).

## Gates and the required checks

| name | kind | what it says |
|---|---|---|
| `ci-fast` | check (job) | the `linux` job of ci.yml passed (every FAST job the plan chose) |
| `android-fast` | check (job) | the `sync` job of android.yml passed, when the phone app or `app/` changed (else it passes at once) |
| `ci/full` | commit status | `success` / `failure` of a FULL run only; FAST runs post nothing |
| `android/full` | commit status | the same for android.yml |

Branch protection for `main` requires exactly `ci-fast` and `android-fast`. The `*/full`
statuses are informational: check them on the nightly run and before a release.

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
