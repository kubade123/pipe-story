# Testing PipeStory 0.7 on your Windows 11 laptop (and phone)

0.7 speaks **Bahasa Indonesia** and lets you write **your own storyteller**. Everything from
[TESTING-M6.md](TESTING-M6.md) still applies. Phone: install the Android companion **0.6.0**
over 0.5.2 (same signing key; your pairing is kept).

## 1. Install

Download **PipeStory-setup.exe** from the GitHub pre-release **v0.7.0-preview** and install over
0.6.x; your data is kept.

## 2. Language

- If Windows is set to Indonesian the app already starts in Indonesian ("Otomatis").
- **Settings → Language**: *Language of the app* (Automatic = Windows, English, Bahasa Indonesia)
  and *Language of the stories* (same as the app by default). Save: the app, the tray menu and the
  notifications switch at once; new episodes are written in the story language.
- To get today's episode in Indonesian: **Health → Build today's episode** (or rewrite the newest
  episode there).
- Phone: **Settings → Bahasa** on the phone (Automatic follows Android). Episodes stay in the
  language your PC wrote them in.

What to look at: does the Indonesian sound like you talk, or like a translation? Is Roast funny
without being rude? Any English left in a menu, message or notification?

## 3. Your own storyteller

- **Settings → Storytellers → New storyteller**: a name, a short description, the personality,
  what it always and never does, topics to avoid, a few example lines, emoji on/off, its language.
- **Rewrite yesterday with this storyteller** shows a preview first (nothing is saved). With a cloud
  storyteller the usual approval applies.
- **Save storyteller**: the file is `%LOCALAPPDATA%\PipeStory\souls\<name>.md`; you can edit it in
  Notepad. **Export** puts a copy in `exports\souls\` to share; **Import** reads one.
- **Duplicate** on Roast, Coach or Noir starts from a built-in voice.
- On any episode the voice buttons now include your storytellers; the byline says "Told by …".
  On the phone the list and the episode show it too.

Your storyteller sets the tone only: every number is still checked against your day, private
things are still removed, and a storyteller that asks for anything else gets the template episode.

## 4. Phone reachability on a Public network

If your Wi-Fi is set to **Public**, Settings → Phone companion → Phone reachability now says the
firewall is fine for home networks and points to **Open network settings** (set the network to
Private) instead of "No Windows Firewall rule".

## What to send back

- Screenshots of an Indonesian episode (Roast and your own storyteller) and anything that reads
  oddly in Indonesian (the exact phrase).
- Your storyteller file if it surprised you (it contains only what you typed).
