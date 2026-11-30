# Testing PipeStory M3 on your Windows 11 laptop

M3 makes PipeStory **run by itself**: it starts with Windows in the tray, keeps the recorder running, and every morning writes yesterday's episode and tells you with a notification. The episode itself now reads like the journal mockup: the timeline fills as you read, each act's dot lights up, highlights are drawn in, and every act gets a **polaroid** (a snapshot card drawn from your day: app icons, Chrome's site icons, the numbers that prove it).

Setup, storytellers and Health work as in M2: [TESTING-M2.md](TESTING-M2.md) sections 1, 3, 6 and later still apply.

## 1. Install

1. Download **PipeStory-setup.exe** from the GitHub pre-release **v0.3.0-m3-preview** (sign in; the repository is private). The same release has `pipestory-m3-windows.zip` with this guide and developer tools.
2. Right-click the file → **Properties** → **Unblock** (if shown) → **OK**, then double-click it. "Windows protected your PC" → **More info** → **Run anyway** (not code-signed yet).
3. Installing over M2 keeps your data folder (`%LOCALAPPDATA%\PipeStory`). Start **PipeStory** from the Start menu once.

## 2. The tray

PipeStory now lives in the tray (the **P** icon near the clock; click **^** if it is hidden). Closing the window keeps it there; a left click on the icon opens the window again. Right-click for the menu:

| Item | What it does |
|---|---|
| Open today's episode | the newest episode |
| Record a note | greyed out: voice and text notes arrive in M4 |
| Pause tracking → 15 minutes / 1 hour / Until I resume | the icon gets a yellow **pause** badge and the tooltip says until when; the time is recorded as "paused" with no app names or titles |
| Resume tracking | ends a pause early |
| Run episode now | builds today's episode so far (like Health → Build today's episode), then opens it |
| Settings | opens Settings |
| Quit PipeStory (stops tracking) | closes the app and the recorder |

Check: pause for 15 minutes, hover the icon (tooltip "Paused until HH:MM"), resume. Health → **Tracking** shows the same state and has the same buttons.

## 3. Starting with Windows and the recorder

- After the setup (or in **Settings → App**, "Start PipeStory with Windows"), PipeStory starts at logon **in the tray, without a window**. Restart the PC and check the tray icon is there and Health → Collector says **Running**.
- The recorder runs under the app: if it stops unexpectedly, PipeStory starts it again within about 10 seconds (Health shows "Restarted N times"). **Stop** in Health stays stopped, also after a restart of the PC, until you press **Start**.

## 4. The morning episode

- Default **08:30** (Settings → App → "Build yesterday's episode at"). If the PC is off or asleep at that time, it happens at the first logon, unlock or wake after it.
- It builds **yesterday** (the day from 04:00 to 04:00) once; it never builds twice and never writes an empty episode for a day the PC was off.
- A notification "Episode N: title" appears, sent by **PipeStory** (not "Windows PowerShell"). Clicking it opens that episode, in the already open app if it runs.
- Health → **Morning episode** → "Check the morning build now" says what will happen: "will be built at 08:30", "is ready", or "Nothing was recorded on …".
- Backup: a Windows scheduled task **PipeStory Morning** (Task Scheduler → Task Scheduler Library) runs at the same time and only does something when the app is not running.
- If a build fails, a notification says so and PipeStory tries again 30 minutes later.

Try it: leave the PC on overnight (or set the time to a few minutes from now in Settings → App, Save), and wait for the notification.

## 5. The journal

Open an episode and scroll slowly:

- the thin bar under the top bar fills as you read; the blue line on the left fills; each act's dot turns blue as you reach it; highlighted phrases are drawn like a marker;
- each act has a **polaroid** that drops in with a slight tilt (hover straightens it): your apps with their real icons, the websites of a rabbit hole with their icons from Chrome, "brb" for a break, the new file of a breakthrough, the moon for a late night;
- at the end, **← previous / next →** episode buttons;
- the theme button cycles Auto / Light / Dark; with Windows "Animation effects" off (Settings → Accessibility → Visual effects) everything is shown at once, without motion.

Polaroids are drawn on your PC from icons already on it; they are never sent anywhere (the storyteller gets only the same scrubbed facts as before). Real screenshots (opt-in) come in M5.

## 6. Uninstall

Settings → Apps → PipeStory → Uninstall removes the program, the autostart entry, the **PipeStory Morning** task and the notification registration. It asks whether to delete your journal data (default **No**).

## What to send back

- Did the morning notification arrive (time, sender name), and did clicking it open the episode?
- Did the tray icon show the pause badge, and did Pause/Resume work?
- After a restart: tray icon there, Collector running?
- Screenshots of an episode with polaroids (light and dark), and anything that looked wrong.
