# Testing PipeStory M2 on your Windows 11 laptop

M2 turns a day into an **episode**: a titled, narrated story with a hook, a cast, acts on a timeline and a "next time". You read it in the new PipeStory app, and it is also saved as a Markdown file you can open in Obsidian. A Windows notification tells you when it is ready.

What you check here: the story is **true** (every time and number matches your day), it **reads well**, it works **offline** with a local AI model, and nothing private gets into it.

Time needed: 20 minutes to set up (mostly the model download), 30 minutes or more of normal use, 10 minutes to read and check.

## 1. Install the local storyteller (Ollama), once

PipeStory writes the story with an AI model that runs **on your laptop**. Nothing is sent anywhere.

1. Go to <https://ollama.com>, click **Download**, choose **Windows**, run the installer. Ollama starts by itself (a llama icon appears near the clock).
2. Open **PowerShell** (Start menu, type `powershell`, Enter) and run:

   ```powershell
   ollama pull llama3.1:8b
   ```

   This downloads about **5 GB** once. The model needs about **8 GB of free memory** while it writes; close heavy apps if the laptop has 16 GB or less.
3. Check: `ollama list` shows `llama3.1:8b`.

No Ollama? PipeStory still works: it writes a simpler **template episode** and tells you why. You can also use a cloud model instead (section 8).

## 2. Download and unzip

1. Open the GitHub pre-release **v0.2.0-m2-preview**: <https://github.com/kubade123/pipe-story/releases/tag/v0.2.0-m2-preview> (sign in; the repository is private).
2. Download `pipestory-m2-windows.zip`. Right-click it → **Properties** → tick **Unblock** → **OK** (skip if there is no Unblock box).
3. Right-click → **Extract All…** → for example `Documents\PipeStory-M2`.

The folder holds: `pipestory-collector.exe`, `pipestory.exe`, `PipeStory-setup.exe` (the app), `m2-check.ps1` and this guide.

Programs are not code-signed yet. **"Windows protected your PC"**: click **More info** → **Run anyway**. **Smart App Control** blocks unsigned programs with no override: do not turn it off, tell us instead.

## 3. Run the check

1. Open the extracted folder, click the address bar, type `powershell`, press **Enter**.
2. Run:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\m2-check.ps1
   ```

3. The script:
   - creates your settings file `%LOCALAPPDATA%\PipeStory\pipestory.toml` if you have none;
   - checks the storyteller. If Ollama is not running or the model is missing, it prints the exact command to fix it (for example `ollama pull llama3.1:8b`);
   - starts the collector and asks you to use the PC normally for 30 minutes or more. For a good story include: real work in an editor or Office (open a file you have not used before), a few websites in a row in Chrome, and a break of 15 minutes or more;
   - when you press **Enter**: builds the day, writes the episode (a local model needs 1-3 minutes), offers to **install the app** (click through the installer: per-user install, no admin needed), and opens the episode in the app;
   - offers to rewrite the episode in the other two voices (**Coach**, **Noir**) so you can compare.

Full day (recommended once the quick check works): in the evening run `.\m2-check.ps1 -Start`, use the PC normally, then the next day **after 04:00** run `.\m2-check.ps1 -Day yesterday`. Stop the collector with `.\m2-check.ps1 -Stop`. Only check the LLM setup: `.\m2-check.ps1 -LlmOnly`.

## 4. Reading the episode

The app shows the newest episode first; earlier ones are in the bar at the top. Each episode has:

- **Episode number and date**, **title**, a one-line **dek**;
- the **hook**: opens on one real moment with its time, then rewinds;
- **Previously on** (episode 1 says it is the pilot);
- **Starring**: you, the villain (the file or problem you kept coming back to), the temptation (the site that kept pulling you away), the sidekick (your most used app), with how many episodes each has appeared in;
- a **day strip** from 04:00 to 04:00 with headline numbers;
- **acts on a timeline**: setup, spiral, interlude, turn, breakthrough, post-credits; only those your day really had. Highlighted phrases and small "receipt" chips with the numbers;
- **Next time** with a prediction, and **What I've learned about you**;
- a footer with coverage, "0 secrets sent", and where the Markdown file is.

The **Roast / Coach / Noir** buttons rewrite the episode in another voice (1-3 minutes the first time, instant afterwards). The theme button cycles Auto / Light / Dark. With Windows "Animation effects" off (Settings → Accessibility → Visual effects), everything shows without motion.

The notification ("Episode N: title") appears when an episode is written by `pipestory run`. Clicking it opens the episode in the app; if the app is not installed it opens the Markdown file.

## 5. Your profile (optional, makes it personal)

Open `%LOCALAPPDATA%\PipeStory\pipestory.toml` in Notepad:

```toml
[profile]
name = "Budi"
role = "data engineer"
city = "Jakarta"
weekly_goal = "ship the partition fix"
inside_jokes = ["nothing named FINAL is ever final"]
avoid_topics = ["salary", "my manager"]   # never mentioned in an episode

[narrator]
default_voice = "roast"   # roast | coach | noir
```

**Your own websites and dashboards are work, not distraction.** PipeStory only knows `github.com`, `stackoverflow.com` and `docs.*` as work. If you run your own products (for example an admin panel or your app's site), add them at the **top** of the file, before any `[section]`, or they may be cast as "the temptation" and count towards rabbit holes:

```toml
work_allowlist_domains = ["github.com", "stackoverflow.com", "docs.*", "myproduct.com", "*.mycompany.id", "dashboard.example-payments.com"]
```

Save, then rebuild the day so beats and cast use it: `.\pipestory.exe run --date today --force`. (Profile-only changes just need `.\pipestory.exe episode --date today --force`.)

Note: Chrome history covers the whole day even when the collector was not running. Episodes only use browsing that happened while the collector saw Chrome on screen, so keep the collector running (`-Start`) for a full-day story.

Markdown files go to `%LOCALAPPDATA%\PipeStory\stories\` by default. To write them straight into your Obsidian vault, add at the **top** of the file (before any `[section]`): `stories_dir = "C:/Users/<you>/Documents/Obsidian/PipeStory"`.

## 6. Checklist

| # | Check | Requirement |
|---|---|---|
| 1 | An episode is written for the day, with a title, dek, hook, previously-on, cast, acts, next time and learned. | FR-06 |
| 2 | The hook opens on a moment with a time that really happened (check against the day strip or your memory). | FR-06 |
| 3 | The acts match your day: the spiral is when you really drifted, the interlude when you were really away, the turn when real focus started, post-credits only if you used the PC after 23:00. | FR-06 |
| 4 | The cast makes sense: villain = the file/problem you kept returning to, temptation = your distraction site, sidekick = your main app. On the second day, appearance counts go up. | FR-06 |
| 5 | **Every** time, duration and number in the text is true. Note any that is not (the footer says "narrator passed", "retried" or "template"). | FR-07 |
| 6 | With Ollama stopped (right-click the llama icon → Quit), `.\pipestory.exe episode --date today --force` still writes a readable template episode and says why. | FR-07, FR-10 |
| 7 | With Wi-Fi **off**, the episode is still written with Ollama (fully offline). | FR-10 |
| 8 | With a cloud LLM configured but `allow_cloud = false`, nothing is sent and the episode falls back to the template. With `allow_cloud = true`, the first run stops and shows where the exact payload is; only `--approve-cloud` sends it. | FR-10 |
| 9 | `stories\YYYY-MM-DD-epNN.md` exists, opens in Obsidian or Notepad, with frontmatter (date, episode, title, voice, screen time, top apps, tags). | FR-13 |
| 10 | A quiet day (less than 1 hour on screen, for example a weekend day with `-Day yesterday`) still gets a short episode: "The screen only saw the edges of today." | FR-14 |
| 11 | Voice switch works in the app and changes the title, dek and hook. | FR-06 |
| 12 | Nowhere in the episode or the prompt log do you see a password, token, email address, phone number, IP address or a URL with `?…`. | FR-05, FR-10 |
| 13 | The notification appears and clicking it opens the episode. | M2 toast |

## 7. Where your data and prompt logs live

All in `%LOCALAPPDATA%\PipeStory`:

| Path | What it is |
|---|---|
| `pipestory.toml` | Your settings (profile, LLM, voice). |
| `episodes\YYYY-MM-DD.json`, `episodes\index.json` | Episodes for the app. `episodes\voices\` keeps each voice version. |
| `stories\YYYY-MM-DD-epNN.md` | The Markdown episodes. |
| `logs\prompts\YYYY-MM-DD\*-payload.json` | **Exactly** what was (or would have been) sent to the LLM for each run, and `*-attemptN.json` with its answer and any fact errors. Read these to see what a cloud model would receive. |
| `cloud_approval.json` | Only if you approved a cloud LLM: which one and when. Delete it to be asked again. |
| `spool\`, `pipestory.duckdb`, `reports\` | As in M1. `spool` holds raw window titles: private. |

The prompt only ever contains scrubbed, summarised data: app names, scrubbed window-title snippets, site names, times and totals. Never raw URLs with parameters, emails, tokens or screenshots.

To delete everything: `.\m2-check.ps1 -Stop`, uninstall **PipeStory** in Settings → Apps, delete `%LOCALAPPDATA%\PipeStory`.

## 8. Optional: use a cloud model

Local Ollama is the default and recommended. A cloud model writes better prose but **sends the scrubbed episode data off your laptop**, so PipeStory requires two things: `allow_cloud = true`, and a one-time approval after you have read the payload.

1. Put the API key in an environment variable (Start → "Edit environment variables for your account" → New), for example `ANTHROPIC_API_KEY`. Keys never go in `pipestory.toml`.
2. Replace the `[llm]` section of `pipestory.toml`:

   Claude (Anthropic API):
   ```toml
   [llm]
   provider = "anthropic"
   model = "claude-sonnet-5-5"
   api_key_env = "ANTHROPIC_API_KEY"
   allow_cloud = true
   ```

   OpenAI, Gemini, OpenRouter or Groq (OpenAI-compatible):
   ```toml
   [llm]
   provider = "openai_compatible"
   base_url = "https://generativelanguage.googleapis.com/v1beta/openai"   # Gemini; OpenAI: https://api.openai.com/v1
   model = "gemini-2.5-flash"
   api_key_env = "GEMINI_API_KEY"
   allow_cloud = true
   ```
3. Run `.\pipestory.exe episode --date today --force`. It stops with "first cloud run needs your approval" and the path of the payload file. Read it.
4. If you are happy with what would be sent: `.\pipestory.exe episode --date today --force --approve-cloud`. This is remembered (`cloud_approval.json`), so `m2-check.ps1` and later runs just work. With m2-check you can also pass `-ApproveCloud`.

### Use 9router (Claude via your router)

[9router](https://github.com/decolua/9router) runs on your laptop and forwards requests to the model you set up in it (for example Claude with your Anthropic key). Because it forwards your data to the cloud, PipeStory still treats it as **cloud**: `allow_cloud = true` and the one-time approval are required even though the address is `localhost`.

1. Start 9router and open its dashboard: <http://localhost:20128/dashboard>. If the page does not load, 9router is not running.
2. In the dashboard, copy the **model id** you want (as shown there).
3. In `pipestory.toml`:

   ```toml
   [llm]
   provider = "openai_compatible"
   base_url = "http://localhost:20128/v1"
   model = "<copy from 9router dashboard>"
   # api_key_env = "NINEROUTER_KEY"   # only if your 9router requires its own key
   allow_cloud = true
   ```
4. Check: `.\m2-check.ps1 -LlmOnly` should say the address is reachable (and that it lists your model).
5. Continue with steps 3-4 above (read the payload, then `--approve-cloud` once).

## 9. What to send back

1. Which checklist items failed, and what you expected.
2. The Markdown episode `stories\YYYY-MM-DD-epNN.md` of a day that felt wrong (skim it first and remove anything you do not want to share).
3. The footer line of the episode (narrator, validation status, template reason if any).
4. For a wrong number or time: the matching `logs\prompts\YYYY-MM-DD\*-attempt*.json` (it lists the facts the checker rejected). Skim it first: it contains scrubbed window-title snippets.
5. The output of `.\pipestory.exe ops --date today` and `.\pipestory.exe llm-check`.
6. Your rating: did the episode feel like your day? (yes / partly / no)

Please **do not** send the `spool` files or `pipestory.duckdb` unless you decide to: they contain unscrubbed window titles.
