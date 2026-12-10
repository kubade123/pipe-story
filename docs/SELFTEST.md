# Self-testing PipeStory

Three layers check every build before it reaches the owner:

| layer | where | cost | command |
|---|---|---|---|
| unit + simulated days | Linux (VPS, CI) | free | `tools/selftest.sh` |
| live story evaluation | the VPS only, on request | ≈ $0.15, capped at $0.25 (`--max-usd`) | `tools/selftest.sh --live` |
| Windows UI smoke (short) | GitHub Actions `windows-latest` | free | job `windows UI smoke`, FULL tier: pull requests ready for review or labelled `full-ci`, main ([CI.md](CI.md)) |

CI never calls a real LLM: the pipeline tests and the UI test use the `fake` provider.

## One command: `tools/selftest.sh`

```
tools/selftest.sh            # 1 pytest  2 every scenario x voice through the pipeline (fake LLM)
tools/selftest.sh --live     # ... 3 the live story evaluation with Claude Haiku 5.5
tools/selftest.sh --live --max-usd 0.10 --scenarios quiet-day,privacy-trap   # options go to story-eval
```

`--live` fails (non-zero, `RESULT: FAIL`, the reason in the summary) when no live call can be
made: the `anthropic` package is missing, no key in `ANTHROPIC_API_KEY` or a readable key file,
or every call failed (0 live calls). It never passes on template episodes alone.

It creates `.venv` on first use (uv, else `python3 -m venv`), prints a short summary
(pytest result, pass rates, cost, privacy leaks, title similarity) and the report path, and
exits non-zero if anything failed. Logs: `selftest-report/logs/`. Reports:
`selftest-report/YYYYMMDD-HHMM-<label>/report.html` + `summary.json`. The folder is in
`.gitignore`.

## 1. Simulated days: `pipestory simulate`

```
PIPESTORY_HOME=/tmp/sim pipestory simulate --scenario rabbit-hole-morning --date 2026-11-27 --seed 3
PIPESTORY_HOME=/tmp/sim PIPESTORY_CHROME_USER_DATA=/tmp/sim/sim-chrome/"User Data" pipestory run --date 2026-11-27
# or both at once, with a check of the beats:
PIPESTORY_HOME=/tmp/sim pipestory simulate --scenario rabbit-hole-morning --build
pipestory simulate --scenario list
```

Writes `spool/<date>.jsonl` (the collector's format), a Chrome `User Data` folder with a
real `History` database (`sim-chrome/User Data`), `simulate/<date>.json` (manifest: the
beats the day must and must not produce, extra checks, seeded secrets) and, if missing, a
`pipestory.toml` with zone `+07:00`, day start 04:00 and the fake LLM. Deterministic for a
given scenario, date and seed; the seed changes files, sites and small timing jitter, not
the shape of the day.

| scenario | what it is | must produce |
|---|---|---|
| `normal-workday` | code, lunch break, long afternoon arc, a new file | setup, interlude, turn, breakthrough (the new file); no spiral, no post-credits |
| `rabbit-hole-morning` | ~30 non-work pages in 75 min of Chrome | spiral from a browsing rabbit hole (≥ 20 pages) |
| `quiet-day` | under an hour on screen | `quiet_day`, setup; no spiral/turn/post-credits |
| `late-night` | work from 21:30 to ~02:30 (before 04:00) | post-credits past midnight, ≥ 2 h after 23:00 |
| `meeting-heavy` | Teams and Zoom calls (passive) | ≥ 4 h passive, a meeting app on top |
| `fragmented` | three stretches of 1-3 minute app hops | spiral from app switching |
| `uwp-and-admin` | Store apps (Calculator, Photos, Spotify), an unresolved ApplicationFrameHost, elevated terminal, mmc, cmd | all those apps counted; coverage below 100 % |
| `noted-quiet-day` | the quiet day plus an evening voice note (low mood, a promise, a correction; fake transcription) | `quiet_day`, setup; a note with insights, mood negative, a promise |
| `screenshot-day` | the normal workday with screenshot candidates: two in beats, a near-duplicate, one outside every beat, OCR text with an email (M5) | the normal-workday beats; ≥ 2 candidates; one shot per beat, the duplicate and the stray deleted |
| `privacy-trap` | titles and URLs full of a JWT, AWS key and secret, bearer token, password, emails, phone numbers, IPv4/IPv6, `?api_key=`/`?token=` secrets, an internal host; phone apps whose launcher labels carry an IP, email, internal host and phone number, and a denylisted phone package | no seeded secret in any prompt or output |
| `phone-evening-scroll` | a PC workday that ends mid-afternoon, phone at lunch, then ~4.5 h of Instagram/YouTube/TikTok on the phone until after midnight (Android companion inbox) | setup, interlude with the phone's lunch, spiral from the phone binge, post-credits with phone time after 23:00; a phone app as temptation; PC screen time not doubled |

`pipeline/tests/test_simulate.py` builds every scenario with three seeds and checks the beats,
the determinism, the spool format and the privacy trap (prompt payload log, episode JSON and
Markdown, beats, cast, gold metrics).

`privacy-trap` also has a voice note and a text note full of secrets (M4): the scrubbed note reaches the
narrator (`notes_today`), its secrets do not. It found a real gap while M4 was built: a spoken
"password Hunter2…" in prose was not redacted; the scrubber now handles password / PIN / OTP / kata sandi phrases.

The privacy trap found one real leak while this was built: the rabbit-hole beat listed raw
Chrome hosts, so an IP address reached the narrator prompt. Hosts there are now scrubbed
like everywhere else.

## 2. Live story evaluation: `tools/story-eval`

**M7 modes.** After the episodes, every mode page (Data, Portfolio, Learner, Balance) of every
simulated day is built in each voice home: pass rate per mode (first try, retried, template,
"no words needed" when a page has nothing for the storyteller), calls and cost per mode, and on
the labelled `shipping-day` the portfolio precision/recall and learner topic precision. The
privacy scan includes mode payloads, pages, review cards and portfolio decisions.

Runs on the VPS only. For each **track** (a story language and a storyteller; default
`en:roast, en:coach, en:noir, id:roast, id:mbak-senja`, the last a custom soul from
`tools/eval_souls/`) it builds the scenarios as consecutive
days in one home (so every episode sees that track's earlier episodes, as in real use), simulates each day,
builds it with the real pipeline and writes the episode with provider `anthropic`, model
`claude-haiku-5-5`, effort `medium` (structured JSON output, adaptive thinking).

```
tools/story-eval                       # defaults: all scenarios, 7 tracks, --max-calls 400, --max-usd 0.25
tools/story-eval --rejudge selftest-report/<run>   # judge an earlier run's Indonesian episodes again (a fair "before")
tools/story-eval --tracks id:roast,id:mbak-senja --scenarios quiet-day   # Indonesian only
tools/story-eval --modes data,learner --mode-tracks en:roast   # M7: which modes on which track homes (--modes none: episodes only)
tools/story-eval --provider fake       # same report, no network (what selftest.sh step 2 runs)
tools/story-eval --prompts-ref origin/main --label baseline   # the prompts of another commit
tools/story-eval --compare selftest-report/<run>-baseline/summary.json
```

**Key.** `ANTHROPIC_API_KEY` from the environment, else the `ANTHROPIC_API_KEY=` line of
`--key-file` (default `~/.config/pipestory/anthropic.env`, mode 600), loaded into the
story-eval process only. It is never printed, logged or written; prompt logs contain request
bodies, never headers. At the end story-eval scans everything it wrote for the key and
stops with an error if it is found.

**Cost guard.** Prices of Haiku 5.5: $0.10 / $0.50 per million input / output tokens
(thinking tokens are output). Before every call the guard adds the worst case of that call
(estimated input + the full `max_tokens` of output) to what was spent; if that could pass
`--max-usd`, or the call would be number `--max-calls` + 1, the call is not made and the
remaining runs are marked `guard-stopped` / `skipped`. Spending is from the API's reported
usage of every call, including retries.

**Report** (`report.html`, self-contained; `summary.json` has the same data):

- per run: `validation_status` (passed / retried / template), the fact-checker violations,
  calls, tokens, cost, title, dek, hook and the full episode;
- pass rates per voice and per scenario (pass = passed or retried), first-try rates, the beat
  check of each simulated day;
- template fallbacks with their reasons and violations;
- privacy: every seeded secret of `privacy-trap` (and its variants: phone digits, email local
  part, JWT segments) searched in every prompt payload, LLM answer, episode and Markdown file
  of every scenario. Must be 0;
- title diversity: for each day, the mean pairwise similarity of the three voices' titles
  (word Jaccard on content words, and a character ratio; 1.0 = identical) and the number of
  identical pairs; title repeats: pairs of one voice's titles on different days that share half
  their content words or a two-word phrase. With `--compare`, a before/after table. `selftest.sh --live` compares
  with the newest `selftest-report/*-baseline` run automatically.

- language (0.7): every episode's language is detected from its function words and must be the
  track's; the share of the other language's words is reported. Live, one extra call per
  non-English track asks the model to score up to 8 of its episodes on a rubric (natural, register,
  voice, flow, clarity, 1-5 each) against 10 human-written reference paragraphs
  (`tools/eval_id/reference.json`), with each episode's real beats so it judges the writing, not the
  facts; overall = mean; target >= 4. `--no-judge` to skip. Pass rate,
  title similarity across the storytellers of one language and the cost are reported per track.

Exit code 1 on a privacy leak, a simulated day without its beats, or an episode in the wrong language.

## 3. Windows UI end to end (CI)

Job `windows-ui` in `.github/workflows/ci.yml`, after the `windows` job, in the FULL tier
([CI.md](CI.md): pull requests that are ready for review or labelled `full-ci`, main, manual runs):

1. downloads `pipestory-m2-windows.zip`, installs `PipeStory-setup.exe /S` (per machine, to
   Program Files) with an empty `%LOCALAPPDATA%\PipeStory`;
2. `msedgedriver` of the same version as the WebView2 runtime (`msedgedriver.microsoft.com`;
   the runner's own driver as fallback) drives the installed `pipestory-app.exe` through
   Selenium (`tools/ui-e2e/ui_test.py --attach-port 9223`): the test starts the app with
   `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=9223` and attaches the
   driver with `debuggerAddress`. (wry always passes its own WebView2 browser arguments,
   which makes WebView2 ignore that variable, so tauri-driver could not attach: its
   msedgedriver failed with "DevToolsActivePort file doesn't exist". The app now builds its
   main window in `setup` and appends the variable to wry's defaults when it is set; the
   tauri-driver mode is still in the script, without `--attach-port`.)
   - first-run wizard, all 4 steps (storyteller "No LLM", name, privacy, start recording);
   - Settings: invalid time zone, stories folder, website and a 205-character name → the four
     inline errors; then valid values → "Saved."; `pipestory.toml` must be UTF-8 without BOM
     and contain the values;
   - 0.7: a hidden field (the environment variable name inside the closed "Use an environment
     variable instead" section of 9router) is made invalid: the save summary names it ("Fix 1 field:
     Environment variable name"), its link opens the section and focuses the field (aria-invalid,
     red border, ⚠ message); back to "No LLM", saved (`settings-hidden-field-error`);
   - `[llm]` is switched to the `fake` provider in `pipestory.toml` (the UI does not offer it);
   - Health: collector not running, settings and storyteller ok, all checks rendered; start the
     collector, record 30 s, stop it, check again (today's activity recorded);
   - a simulated workday (`pipestory.exe simulate`) is added to today's spool so the episode
     has acts; Build today's episode → episode view with title, hook and acts; switch the voice
     to Coach;
   - M3: after the wizard the autostart value (`--background`), the **PipeStory Morning** task and the toast
     registration exist; the collector is killed and the supervisor restarts it ("Restarted 1 time");
     Pause 15 min writes `pause_until` and shows "Paused until", Resume removes it; the journal has
     polaroid cards (visible after their act is reached), all act dots lit and the rail and progress bar
     moved after reading to the end, highlights drawn in, dark theme; Settings → App: unticking autostart
     removes the Run value, morning time 04:00 rewrites the task; a simulated yesterday + a second
     `pipestory-app.exe --morning` → the running app builds yesterday (still one process); a second launch
     with `pipestory://episode/<yesterday>` opens it; previous/next buttons; WM_CLOSE hides the window
     (process stays), a plain second launch shows it again;
   - M4: Settings → Voice notes → tiny; a text note with a promise on yesterday's episode (mood and
     "Promised:" shown, files in `media/`); a voice note on today's episode recorded through a fake
     microphone that plays `pipeline/tests/fixtures/audio/jfk.wav` (WebView2 `--use-file-for-fake-audio-capture`):
     the speech model offer with its size, download progress, the transcript (must contain "country"),
     playback, no 16 kHz WAV left behind; Build today's episode → "Previously on" calls back the promise;
   - M5: Settings → Screenshots on (off by default); `pipestory-collector shot --window` on a Notepad window
     titled "my password list" is refused (protected title); on a Notepad window with an email the real
     Windows OCR finds and blurs it (`ocr_redactions` ≥ 1, `[redacted]` in the OCR text; the saved JPEG is
     in the artifact as `screenshot-as-saved.jpg`); the shot, moved into today's setup beat, becomes that
     act's polaroid; Remove photo deletes the file and the card comes back. `collector/tests/windows_ocr.rs`
     runs Windows OCR on GDI-drawn text in the windows job;
   - M6: a simulated day exactly one year ago is built; today's episode shows "On this day" and opens it;
     the episode and its first act are starred; Looking back shows both on the shelf, the season finale
     (year) and a month recap; PDF (`%PDF-`, copied to the artifact as `book.pdf`), Markdown and JSON
     exports are written;
   - Settings: the Open data folder button and the data folder path;
   - Settings → Phone companion: off by default; on shows a QR code and a one-time pairing
     code, and the in-app sync service answers TLS on the LAN address with the certificate the
     code pins; off stops it (`sync/state.json`, `logs/sync.log`);
   - 0.7 storytellers: Settings → Storytellers lists the built-ins, Duplicate fills the editor with
     "Roast (copy)", a new soul shows its inline errors (no name, a description too long), the
     preview writes an episode with the fake storyteller without saving, Save writes
     `souls/mbak-senja.md`, Export writes a copy; the episode's voice switcher offers the soul and
     rewrites today's episode with it ("Told by Mbak Senja", `soul` in the episode JSON);
   - 0.7 Indonesian: Settings → Language → Bahasa Indonesia (app and stories): every main screen is
     checked for Indonesian text and saved as a PNG (`id-settings`, `id-settings-storytellers`,
     `id-phone-companion`, `id-health`, `id-episode` (a new Indonesian episode built from Health:
     `language: id`, weekday, labels, "Pukul", stats `j`/`m`), `id-episode-commentary`,
     `id-looking-back`, `id-wizard-1`/`-2` (the first-run wizard with the language chosen on step 1;
     the settings file is put back));
3. silent uninstall: the program is gone, `pipestory.toml`, the DuckDB file and the episodes
   are kept.
3. silent uninstall: the program, the autostart value, the morning task and the toast registration
   are gone; `pipestory.toml`, the DuckDB file and the episodes are kept.

Not testable in CI: clicking the tray menu itself (Windows offers no automation for the
notification area from a service session) and the toast's look. Both go through the same code as
the tested paths (pause/resume commands, `navigate` events, `pipestory://` links); the owner checks
them by hand (docs/TESTING-M3.md).

Each step saves a PNG; artifact **`ui-screenshots`** (with `console-errors.json`,
`steps.json`, the tauri-driver output and the app's logs). Console errors are collected by
the app itself (`app/src/lib/errors.ts`: `console.error`, uncaught errors and unhandled
rejections into `window.__pipestoryErrors`); any entry fails the job.

To run it on a Windows PC: install the app, download the msedgedriver matching
`Get-ItemProperty 'HKLM:\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}'`
(`pv`), `pip install selenium`, then
`python tools\ui-e2e\ui_test.py --attach-port 9223 --edgedriver C:\path\msedgedriver.exe`.
It uses your real `%LOCALAPPDATA%\PipeStory`, so only on a test machine.

## 4. Android companion (CI)

Workflow `.github/workflows/android.yml` ([TESTING-ANDROID.md](TESTING-ANDROID.md#for-developers); `sync` and `apk` in the FAST tier, the emulator jobs in the FULL tier, [CI.md](CI.md)):

| job | what |
|---|---|
| `sync` | `mobile/pc-sync`: cargo fmt, clippy, tests of the sync module over real TLS with a pinning client (pairing, one-time secret, wrong secrets, rate limit, inbox files, batch dedupe, notes, episodes, unpair, public-bind refusal); phone UI svelte-check + vitest |
| `apk` | debug APK (x86_64 + arm64) and the release APK (arm64, armv7, x86_64) signed with the key from Actions secrets; `apksigner verify`, a check that no forbidden permission (location, contacts, SMS, call log, photos, all-packages) is in the manifest, SHA-256 |
| `emulator` | API 34 emulator: `pipestory-sync` on the runner, the debug APK paired with its code, Usage Access granted, a simulated phone evening + real Settings-app usage + a text note synced, the day built with the fake LLM (`phone-evening-scroll --no-phone` on the PC side), the episode opened on the phone; then (0.7) the PC rewrites the day in Indonesian with a custom soul and the phone is switched to Indonesian: settings, the list ("Diceritakan oleh Mbak Senja"), the reader, note and sync screens are checked in Indonesian; unpaired from the PC (the Indonesian pair screen). Artifact **`android-screenshots`**: a PNG per screen, `steps.json` (what was asserted on each), `logcat.txt`, `sync.log` |

The phone pipeline itself is covered by `pipeline/tests/test_android.py` and the `phone-evening-scroll`
scenario (simulated days, story-eval).
