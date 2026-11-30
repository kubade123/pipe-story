# Testing PipeStory M2 on your Windows 11 laptop

M2 turns a day into an **episode**: a titled, narrated story with a hook, a cast, acts on a timeline and a "next time". You read it in the PipeStory app; it is also saved as a Markdown file you can open in Obsidian, and a Windows notification tells you when it is ready.

You do not need PowerShell or to edit any file: you install one program, a short setup asks four questions, and a **Health** page shows what works and builds episodes for you.

What you check: the story is **true** (every time and number matches your day), it **reads well**, it works **offline** with a local AI model, and nothing private gets into it.

## 1. Optional, but recommended: the local storyteller (Ollama)

PipeStory writes the story with an AI model. The private choice runs **on your laptop**:

1. Go to <https://ollama.com>, click **Download**, choose **Windows** and install. Ollama starts by itself (a llama icon near the clock).
2. You will download the model later from PipeStory's setup ("Load list" shows what you have). If you prefer to do it now: open the Start menu, type `cmd`, press Enter and run `ollama pull llama3.1:8b` (about **5 GB**, once; it needs about **8 GB of free memory** while writing).

No Ollama? Choose **Claude**, **9router** or **No LLM** in the setup instead (section 6).

## 2. Download and install

1. Open the GitHub pre-release **v0.2.3-m2-preview**: <https://github.com/kubade123/pipe-story/releases/tag/v0.2.3-m2-preview> (sign in; the repository is private) and download `pipestory-m2-windows.zip`.
2. Right-click the zip → **Properties** → tick **Unblock** → **OK** (skip if there is no Unblock box). Right-click → **Extract All…**.
3. Double-click **PipeStory-setup.exe**. Windows asks once for permission (**Yes**): the program goes to `C:\Program Files\PipeStory`. Your journal and settings always stay in your own folder, `%LOCALAPPDATA%\PipeStory`.
   - **"Windows protected your PC"**: click **More info** → **Run anyway** (the program is not code-signed yet).
   - **Smart App Control** blocks unsigned programs with no override: do not turn it off; tell us instead.
4. Start **PipeStory** from the Start menu.

If you used the M1 or M2 preview before: just install over it. Your data folder is kept.

## 3. First-run setup (4 steps)

1. **Storyteller**: choose who writes your episodes.
   - **Ollama (on this PC)**: address `http://localhost:11434`; press **Load list** and pick `llama3.1:8b` (or another model you pulled).
   - **9router / OpenAI-compatible**, **Claude**, **No LLM**: see section 6.
   - Press **Test connection**: a green ✓ means ready. A red ✗ says what to do (for example "Run: ollama pull llama3.1:8b").
2. **About you**: name, role, city, this week's goal, inside jokes, topics never to mention. All optional; it makes the story personal.
3. **Privacy**: apps, window titles and websites to ignore completely, and **websites that are work** (add your own products and dashboards here, otherwise they may be cast as "the temptation").
4. **Start recording**: starts the background recorder. It keeps running when you close the window. (It does not start by itself after a restart yet: open PipeStory → **Health** → **Start**. Autostart comes in M3.)

Everything is saved in `%LOCALAPPDATA%\PipeStory\pipestory.toml`. You can change it any time under **Settings**.

## 4. Use it

1. Use the PC normally for at least 30 minutes; a full day is better. For a good story include real work in an editor or Office (open a file you have not used before), a few websites in a row in Chrome, and a break of 15 minutes or more.
2. Open **Health**. Every line is green, orange or red with a plain fix:
   - **Collector**: running? (**Start** / **Stop**)
   - **Today's activity**: is today being recorded?
   - **Chrome history**: are your Chrome profiles readable?
   - **Storyteller (LLM)**: reachable, model available?
   - **Last episode build**: did the last build finish?
3. Press **Build today's episode** (or **Build yesterday's episode** the next morning; a day runs from 04:00 to 04:00). The progress appears below the button; a local model needs 1-3 minutes. When it is done the episode opens.
4. **Rewrite the newest episode as** Roast / Coach / Noir compares the voices; the buttons on the episode itself do the same.

## 5. Reading the episode

The app shows the newest episode first; earlier ones are in the bar at the top. Each episode has: episode number and date, title, a one-line dek, the **hook** (one real moment with its time, then a rewind), **Previously on** (episode 1 says it is the pilot), **Starring** (you, the villain, the temptation, the sidekick, with how many episodes each has appeared in), a **day strip** from 04:00 to 04:00, **acts on a timeline** (setup, spiral, interlude, turn, breakthrough, post-credits, only those your day had) with highlighted phrases and receipt chips, **Next time**, **What I've learned about you**, and a footer with coverage, "0 secrets sent" and the Markdown file.

The theme button cycles Auto / Light / Dark. With Windows "Animation effects" off, everything shows without motion.

## 6. Other storytellers (Settings → Storyteller)

Ollama is local. The others send the day's **scrubbed summary** (app names, site names, times, totals; never screenshots, raw URLs or passwords) to an online service, so PipeStory asks twice: tick **Allow sending the day's summary to this service**, then **Show what would be sent** and **I approve** once you have read it.

- **Claude (Anthropic API)**: paste your API key and press **Save key**. It is stored in Windows Credential Manager, never in the settings file. Pick the model:
  - **Claude Haiku 5.5** (`claude-haiku-5-5`, preselected): cheapest, good for testing. $0.10 per million input tokens and $0.50 per million output tokens, about **$0.003 per episode**.
  - **Claude Sonnet 5.5** (`claude-sonnet-5-5`): recommended for the best stories. $2 / $10 per million tokens, about **$0.05 per episode**.
  - **Claude Opus 5.5** (`claude-opus-5-5`): most capable. $4 / $20, about $0.10 per episode.

  An episode sends about 4,000-5,000 tokens and gets about 2,000-4,000 back; if the fact check makes Claude rewrite it, it costs the same again. **Effort** (default Medium) trades speed and cost for care. If the episode footer says "credit balance is too low", add credit under Plans & Billing in the Anthropic Console.
- **9router (Claude via your router)**: start 9router and check its dashboard opens at <http://localhost:20128/dashboard>. Choose **9router / OpenAI-compatible**, address `http://localhost:20128/v1`, press **Load list** and pick the model id shown in the 9router dashboard. A key is only needed if your 9router asks for one. Even though 9router runs on your laptop it forwards to the cloud, so the approval is still required.
- **OpenAI, Gemini, OpenRouter, Groq**: choose **9router / OpenAI-compatible** with that service's address (for example `https://api.openai.com/v1`) and key.
- **No LLM**: nothing is sent anywhere; episodes use the plain built-in template.

Press **Test connection**, then **Save settings**.

## 7. Checklist

| # | Check | Requirement |
|---|---|---|
| 1 | Setup and Settings never show a technical error; a wrong value is explained next to its field. | M2 |
| 2 | An episode is written for the day, with a title, dek, hook, previously-on, cast, acts, next time and learned. | FR-06 |
| 3 | The hook opens on a moment with a time that really happened. | FR-06 |
| 4 | The acts match your day: spiral when you drifted, interlude when you were away, turn when real focus started, post-credits only if you used the PC after 23:00. | FR-06 |
| 5 | The cast makes sense; on the second day appearance counts go up. | FR-06 |
| 6 | **Every** time, duration and number in the text is true. Note any that is not (footer: narrator passed / retried / template). | FR-07 |
| 7 | With Ollama stopped (right-click the llama icon → Quit), **Build today's episode** still writes a readable template episode and says why; Health shows the storyteller in red with a fix. | FR-07, FR-10 |
| 8 | With Wi-Fi **off**, the episode is still written with Ollama. | FR-10 |
| 9 | With Claude or 9router selected but "Allow sending" off, nothing is sent and the episode is the template. With it on, nothing is sent until you approved the preview. | FR-10 |
| 10 | `stories\YYYY-MM-DD-epNN.md` (Settings → Folders → **Open data folder**) opens in Obsidian or Notepad with frontmatter (date, episode, title, voice, screen time, top apps, tags). | FR-13 |
| 11 | A quiet day (less than 1 hour on screen) still gets a short episode: "The screen only saw the edges of today." | FR-14 |
| 12 | The voice buttons change the title, dek and hook. | FR-06 |
| 13 | Nowhere in the episode or the preview do you see a password, token, email address, phone number, IP address or a URL with `?…`. | FR-05, FR-10 |
| 14 | The notification appears after a build and clicking it opens the episode. | M2 toast |
| 15 | Uninstall (Settings → Apps → PipeStory) asks whether to also delete your journal data, with **No** as the default; choosing No keeps `%LOCALAPPDATA%\PipeStory`. | M2 install |

## 8. Where things are

| Path | What it is |
|---|---|
| `C:\Program Files\PipeStory` | The program: the app, the recorder (`pipestory-collector.exe`) and the story builder (`pipestory.exe`). Nothing is written here while it runs. |
| `%LOCALAPPDATA%\PipeStory\pipestory.toml` | Your settings (written by the app, UTF-8). A `.bak` copy of the previous version sits next to it. |
| `episodes\`, `stories\` | Episodes for the app, and the Markdown files. |
| `logs\prompts\YYYY-MM-DD\` | Exactly what was (or would have been) sent to the storyteller for each build. |
| `logs\pipeline.log`, `logs\collector.log` | Technical details when something goes wrong. |
| `spool\`, `pipestory.duckdb`, `reports\` | Raw activity (private), the database, M1 reports. |

API keys you save in the app are in Windows **Credential Manager** (Control Panel → Credential Manager → Windows Credentials → `PipeStory/llm/...`).

## 9. What to send back

1. Which checklist items failed, and what you expected.
2. A screenshot of the **Health** page.
3. The Markdown episode of a day that felt wrong (skim it first and remove anything you do not want to share), and its footer line.
4. If anything showed an error: `logs\pipeline.log` (Settings → **Open data folder**).
5. Your rating: did the episode feel like your day? (yes / partly / no)

Please **do not** send the `spool` files or `pipestory.duckdb` unless you decide to: they contain unscrubbed window titles.

## 10. For developers (optional)

The zip's `developer-tools` folder has `pipestory.exe`, `pipestory-collector.exe` and `m2-check.ps1` (`powershell -ExecutionPolicy Bypass -File .\m2-check.ps1 -LlmOnly`, `-Day yesterday`, `-Unattended`). The installed app does not need them. Useful CLI commands: `pipestory config check`, `pipestory llm-check`, `pipestory health --json`, `pipestory run --date today --force`.
