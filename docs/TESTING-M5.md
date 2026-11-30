# Testing PipeStory M5 on your Windows 11 laptop

M5 adds **photos**: if you turn it on, PipeStory takes a screenshot of the window in front at story moments, blurs anything that looks private on your laptop, and puts the best one of each act into the episode as a polaroid. Everything from [TESTING-M4.md](TESTING-M4.md) still applies.

## 1. Install

Download **PipeStory-setup.exe** from the GitHub pre-release **v0.5.0-m5-preview** and install over the previous version.

## 2. Turn screenshots on

Screenshots are **off** until you turn them on: Settings → **Screenshots (optional)** → tick "Take screenshots…" → Save, or right-click the tray icon → **Screenshots: off (turn on)**. While they are on the tray icon has a small red camera badge.

What happens then:
- Only the **window in front**, only at moments: a new file or document, the start and middle of a browsing rabbit hole, the middle of a long focus and an occasional check-in, your first activity after 23:00. Never two within 3 minutes.
- **Never**: password managers, banking (apps and pages such as KlikBCA, Livin', BRImo, PayPal), WhatsApp/Telegram/Signal/Slack/Teams/Outlook, incognito/InPrivate windows, sign-in pages, the lock screen and Windows security prompts, and anything you list under "Never screenshot these apps / windows whose title contains".
- Text that looks private (emails, phone numbers, keys, tokens, passwords, PINs, card numbers, IP addresses) is **blurred on your laptop with Windows' own text recognition** before anything is saved. A shot that is mostly private, blank, or that Windows cannot read is not kept.
- With the polaroid look on (default) every photo gets a light blur and grain.
- Screenshots never leave your laptop and are never sent to any AI. If your storyteller runs on your laptop (Ollama), the (scrubbed) text read from a photo helps it write the handwritten caption; a cloud storyteller does not get it unless you choose so in Settings.

## 3. In the episode

The next episode shows, for each act that has a good photo, the screenshot as a polaroid with a caption; the other acts keep their drawn snapshot cards. Hover a photo and press **Remove photo** (twice) to delete it: the drawn card comes back and that photo never returns. After a day's episode is built, PipeStory keeps 3-6 photos and deletes the other candidates.

Files: `%LOCALAPPDATA%\PipeStory\media\<date>\shots\`.

## 4. Please check

- Turn screenshots on in the morning and use the PC normally; next morning, does the episode have photos? Do they show moments that match their acts?
- Open something with your email address or phone number visible (e.g. a text file) for a few minutes while working: in the photo, is it blurred?
- Open your banking site, WhatsApp, a password manager and an InPrivate window: none of them may appear in any photo (check the `shots` folder too).
- Does Remove photo work, and does the tray toggle switch screenshots on and off (badge on the icon)?
- Developer check: with a window open, `"C:\Program Files\PipeStory\pipestory-collector.exe" shot` takes one screenshot right away (when screenshots are on) and prints what it did.
