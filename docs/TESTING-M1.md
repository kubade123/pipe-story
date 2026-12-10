# Testing PipeStory M1 on your Windows 11 laptop

M1 is the foundation: a background collector that records which app is in front, and a pipeline that turns one day into tables and a report. There is no app window, tray icon or story yet (those come in M2 and M3). What you check here is that the raw material for your stories is **correct, complete and private**.

Time needed: 10 minutes to set up, then at least 30 minutes of normal use (a full day is better), then 10 minutes to check the report.

Everything stays on your laptop, in `%LOCALAPPDATA%\PipeStory`. Nothing is uploaded. The programs make no network connections.

## 1. Download

1. Open the GitHub release **v0.1.0-m1-preview** of the `pipe-story` repository: <https://github.com/kubade123/pipe-story/releases/tag/v0.1.0-m1-preview> (you need to be signed in to GitHub, the repository is private).
2. Under **Assets**, download `pipestory-m1-windows.zip`.

## 2. Unblock and unzip

The programs are not code-signed yet, so Windows treats them as untrusted downloads.

1. In File Explorer, right-click `pipestory-m1-windows.zip` → **Properties**.
2. At the bottom of the **General** tab, tick **Unblock** → **OK**. (If there is no Unblock box, skip this step.)
3. Right-click the zip → **Extract All…** → choose a folder you will find again, for example `Documents\PipeStory-M1` → **Extract**.

The folder now holds four files: `pipestory-collector.exe`, `pipestory.exe`, `m1-check.ps1` and this guide `TESTING-M1.md`.

### If Windows blocks the program

- **"Windows protected your PC"** (SmartScreen): click **More info** → **Run anyway**. Unblocking the zip in step 2 usually prevents this.
- **"Smart App Control blocked an app"**: Smart App Control blocks every unsigned program and has no "run anyway" button. Turning it off cannot be undone without reinstalling Windows, so **do not turn it off for this test**. Tell us instead; signing the programs is the fix.
- **Antivirus warning**: the pipeline is a Python program packed into one exe, which some scanners flag. Tell us which product complained.

## 3. Run the check

1. Open the extracted folder in File Explorer.
2. Click the address bar, type `powershell`, press **Enter**. A PowerShell window opens in that folder.
3. Paste this and press **Enter**:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\m1-check.ps1
   ```

   (`-ExecutionPolicy Bypass` lets this one script run without changing any Windows setting.)

4. The script starts the collector (it has no window) and asks you to use the PC normally. Please include:
   - several apps: Chrome, an editor or Office app, a terminal, and a Store app such as **Calculator** or **Photos**;
   - some browsing in Chrome, ideally in **two Chrome profiles**;
   - a **lock and unlock**: `Windows key + L`, wait a minute, sign in again;
   - a **sleep and wake**: Start → Power → **Sleep**, wait at least 2 minutes, wake it;
   - walking away for **more than 5 minutes** once;
   - optional: a terminal opened with **Run as administrator**, a YouTube video, a Teams or Zoom call.
5. When you are done (30 minutes or more), go back to the PowerShell window and press **Enter**. The script stops the collector, builds today, prints the pipeline steps and opens the report in your browser.

### Full-day test (recommended after the first check works)

1. In the evening or morning, run:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\m1-check.ps1 -Start
   ```
   The collector keeps running in the background, through sleep and lock, until you stop it. (It does not restart by itself after a reboot or sign-out in M1; just run `-Start` again.)
2. The next day, **after 04:00**, run:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\m1-check.ps1 -Day yesterday
   ```
   This builds the full previous day (04:00 → 04:00) and opens its report.
3. Stop the collector when you are finished testing:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\m1-check.ps1 -Stop
   ```

## 4. What a correct report looks like

The report is one HTML file with these sections:

- **Headline cards**: screen time, active, passive, idle, locked, first → last activity, app switches, focus arcs, longest focus, Chrome pages, rabbit holes, coverage.
- **Day strip**: a band from 04:00 to 04:00. Full-height colored blocks are apps you used actively; shorter blocks are passive (video, meetings); a low grey band is idle; a thin dark band is locked; gaps are time the PC was asleep or off. Hover a block to see the time, app and (scrubbed) window title.
- **Activity by hour**, **App leaderboard**, **Focus arcs** (stretches of work with breaks under 10 minutes), **Browse chains** (Chrome visits with no gap over 15 minutes; rabbit holes are flagged ⚑).
- **Coverage and data quality**: coverage should be 95% or more, and each check shows pass, fail or skip.
- **Privacy scrubber**: how many emails, tokens, phone numbers and so on were masked. Only counts, never the values.
- **Pipeline steps**: each step with ok / warn / failed.

## 5. Checklist

Tick each item and note anything that does not match what you remember doing.

| # | Check | Requirement |
|---|---|---|
| 1 | The leaderboard shows the apps you really used, with believable times (within a minute or two of what you remember). | FR-01 |
| 2 | Store apps show their own name (for example `CalculatorApp.exe`), not `ApplicationFrameHost`. | FR-01 |
| 3 | A terminal opened with **Run as administrator** shows its real name (for example `WindowsTerminal.exe`), not blank. | FR-01 |
| 4 | Walking away for more than 5 minutes shows as **idle**, starting about when you left (not 5 minutes later). | FR-01 |
| 5 | Your lock appears as a thin **locked** band for about as long as you were away. | FR-01 |
| 6 | A YouTube video, Teams or Zoom shows as **passive** (shorter block). | FR-01 |
| 7 | The **sleep** appears as a **gap** in the day strip; the block just before it ends within about 15 seconds of when you put the PC to sleep (hover it to see the time). | FR-02 |
| 8 | Browse chains list the sites you visited, from **all** your Chrome profiles, at the right local times; it worked while Chrome was open. | FR-03 |
| 9 | Times are your local time, and the day strip runs 04:00 → 04:00 (anything you did after midnight sits at the right end). | FR-04 |
| 10 | Coverage is **95% or higher**. The data-quality table shows its checks; a "fail" is fine to report, the report still opens. | FR-04 |
| 11 | Running the script twice for the same day gives the same numbers. | FR-04 |
| 12 | Nowhere in the report do you see a password, token, email address, phone number, IP address, or a URL with `?…` parameters. Hover a few day-strip blocks to check titles too. | FR-05 |
| 13 | The privacy scrubber section shows counts only. | FR-05 |

## 6. Where your data lives, and how to delete it

Everything is in `%LOCALAPPDATA%\PipeStory` (paste that into the File Explorer address bar):

| Path | What it is |
|---|---|
| `spool\YYYY-MM-DD.jsonl` | Raw collector output: one line per app/title/state change, with window titles. **Private.** |
| `pipestory.duckdb` | The modelled tables (bronze, silver, gold, ops). |
| `reports\YYYY-MM-DD.html` | The reports. |
| `logs\collector.log` | Collector start/stop and errors (no window titles). |
| `pipestory.toml` | Optional settings (not created automatically; defaults are used). |
| `device_id` | A random id for this PC. |

Optional settings: create `pipestory.toml` in that folder, for example to hide apps, titles or sites completely:

```toml
denylist_apps = ["KeePassXC.exe", "1Password.exe"]
denylist_title_patterns = ["bank", "payslip"]
denylist_domains = ["mybank.co.id"]
```

**To delete everything**: stop the collector (`.\m1-check.ps1 -Stop`), then delete the folder `%LOCALAPPDATA%\PipeStory` and the folder you unzipped. Nothing else was installed or changed: no services, no scheduled tasks, no registry entries.

## 7. What to send back if something looks wrong

Please send:

1. Which checklist items failed, and what you expected instead.
2. The **report** `reports\YYYY-MM-DD.html` for that day. It contains app names, scrubbed window titles and domain names; skim it first and remove anything you do not want to share.
3. The text the script printed under `ops_pipeline_runs` (or run `.\pipestory.exe ops --date today` and copy the output). It contains step names and counts only.
4. `logs\collector.log` if the collector did not start or stop.

Please **do not** send the `spool` files or `pipestory.duckdb` unless you decide to: they contain unscrubbed window titles.
