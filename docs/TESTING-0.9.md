# Testing PipeStory 0.9 on your Windows 11 laptop (and phone)

0.9 is the **new look**: a reading-first app built from the approved mockup
([mockups/app-redesign.html](mockups/app-redesign.html)). Nothing about what is recorded,
written or sent has changed. Everything from [TESTING-0.7.md](TESTING-0.7.md) and
[TESTING-M7.md](TESTING-M7.md) still applies. Phone: install the Android companion **0.8.0** over 0.6.x (same signing
key; your pairing is kept).

## 1. Install

Download **PipeStory-setup.exe** from the GitHub pre-release **v0.9.0-preview** and install over
0.7.x; your data is kept. The fonts (Inter, Source Serif 4, Caveat) come with the app: no
internet is used for them.

## 2. Home, the reader and the sidebar

- **Home** is a feed of your episodes, newest first: who told it, the episode number and date,
  the title, the subtitle, a thumbnail (the day's screenshot or snapshot card), the time on
  screen, the number of notes. **Starred** and **Saved** filter it. Click a row to read it.
- The **right rail** (wide windows): *Write today's note*, your proud moments, this week's screen
  time, *On this day*.
- The **reader**: the cast as tags, the title, the subtitle, "Told by …" with the reading time,
  the storyteller buttons, then *Proud* (star), *Notes* and *Record a note*. The day's tabs
  (Story · Data · Portfolio · Learner · Balance, M7) sit above it; **Stats** in the sidebar opens
  the newest day's Data tab. The story is in a
  serif font; the acts keep their time and a small dot on the left. On wide windows a narrow
  column shows the season, this week's episodes and the cast of the day.
- The **sidebar**: Home, Library (starred + saved), Looking back, Stats (opens the newest
  episode's numbers), Notes (every note of the last 60 days), then the **Cast**: your recurring
  apps, files and sites, with a dot when they are in the newest episode; click one to see every
  episode it is in. Settings and Health are at the bottom, with the phone's last sync.
- The **top bar**: ☰ hides the sidebar (on a narrow window it opens it as a drawer), search
  (titles, storytellers, cast), **Record a note**, the bell (a new episode, a day written by the
  template), your menu (Profile, Storytellers, Settings, Health, Theme).

What to look at: is it calmer to read? Do you find yesterday's episode, a proud moment and a note
quickly? Anything that looks cut off, overlapping or too small, in English or Indonesian?

## 3. Settings

- Eight tabs: **Profile · Storytellers · Privacy · Capture · Phone · AI · App · Advanced**, and a
  search box that finds any setting in any tab.
- **No Save button needed**: each change is checked and saved by itself ("Saved."). A value that
  is not valid is **not** saved: the field turns red and says why, the old value keeps working,
  and the list at the top names it with its tab (e.g. *Capture › Time zone*). Click the name to
  jump there; a red count on a tab shows where problems are. **Save now** saves at once and jumps
  to the first problem.
- Rows with **›** open a side panel (lists of apps and sites to ignore, inside jokes, screenshot
  exclusions); **Done** closes it. Your own storytellers open in a side panel too.
- *Storytellers › Ways to read a day* holds the M7 settings (Balance tab, learning sites).
- *Storytellers › Write like me* (side panel) and *Roast in Indonesian talks like* (aku/kamu or gue/lo) come
  from 0.8.1; the same features, in the new Settings.
- **Required** fields are labelled; example text in empty fields starts with "e.g." / "mis.".
- New in Settings: *Capture › Meetings and videos* (apps and windows that count as watching) and
  *App › Tell me when it's ready* (the morning notification). Both were only in pipestory.toml.
- Health stays its own page (*Advanced › Health check*, the sidebar, or your menu).

## 4. Phone (0.8.0)

- Bottom tabs: **Home · Library · Note · Sync · Settings**. Home is the same feed as on the PC;
  Library lists the episodes you starred on the PC.
- ☰ opens a drawer with the same places, your cast and the PC's last sync.
- The snapshot cards in the episodes now keep their text inside the frame on a narrow phone.

## 5. What the tests cover

- `tools/web-e2e` (CI job *web UI e2e*, artifact **ui-screenshots-web**): every screen of the PC
  app and the phone app in a browser with demo data, English (light) and Bahasa Indonesia (dark),
  1440 px and 412 px wide, with content checks from the translation files, no console errors and
  no sideways scrolling.
- `tools/ui-e2e` (CI job *windows UI smoke*, artifact **ui-screenshots**): the installed app on
  Windows, now through the sidebar and the Settings tabs, autosave and the jump to a field.
- `tools/android-e2e` (CI job *android emulator e2e*): the release APK, including the drawer and
  the Library.
