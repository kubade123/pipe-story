# Testing PipeStory M4 on your Windows 11 laptop

M4 adds **your voice**: after reading an episode you can record a voice note (or type one). PipeStory turns it into text **on your laptop**, finds your mood, what you promised and what the record got wrong, shows it as **Director's commentary**, and uses it in the next episodes ("Yesterday you promised …"). A day with almost no screen time gets an episode built around your note.

Everything from [TESTING-M3.md](TESTING-M3.md) still applies (tray, morning episode, journal).

## 1. Install

Download **PipeStory-setup.exe** from the GitHub pre-release **v0.4.0-m4-preview** (the same release has `pipestory-m4-windows.zip`), Unblock if Windows asks, install over the previous version. Your data folder is kept.

## 2. Record a note

1. Open an episode and scroll to **Director's commentary** (after the acts).
2. Press **🎙 Record a voice note**. The first time, Windows or PipeStory asks for the microphone: allow it. (Windows Settings → Privacy & security → Microphone must allow desktop apps.)
3. Talk for 20 seconds to a few minutes, in English or Indonesian: how the day felt, what happened off screen, what you will do tomorrow ("Tomorrow I will …", "Besok aku mau …"), and anything the episode got wrong ("the 95 minutes was lunch with the team"). The maximum is 10 minutes; the recording stops by itself.
4. Press **Stop and save**. The microphone turns off.
5. The first time PipeStory needs its **speech model**: it says which one and how big (**small, about 497 MB** with the engine; Settings → Voice notes offers base 148 MB or tiny 78 MB). Press **Download the speech model**; a progress bar shows the download. It is checked and kept on your laptop; you only do this once.
6. After a short while (transcription runs at low priority; about a minute of CPU per 5 minutes of speech with small) the note shows your words, a **mood** (upbeat / low / mixed / calm), **Promised:** and **For the record:**.
7. **▶ Play** plays the recording. **Delete** (click twice) removes the note, its audio and its transcript.

**✎ Write a note** does the same with text, no microphone needed.

The tray's **Record a note** opens a page for today's notes (also before today's episode exists).

## 3. What the notes change

- The **next** episode's "Previously on" or "Next time" calls back your promise; corrections are believed over the screen data.
- After a note that sounds **low**, the Roast voice turns gentle for the next episode.
- A day with **less than an hour** on screen is told around your note ("In your own words"); a day with no screen time at all but a note still gets an episode.
- The Markdown file of an episode built after a note has a **Director's commentary** section.

To see it now: record a note on yesterday's episode, then Health → **Build today's episode**.

## 4. Privacy

- Audio never leaves the laptop and is never sent to any model. It is deleted after **30 days** (Settings → Voice notes → "Keep recordings for"); the transcript stays.
- The transcript is **scrubbed** (emails, phone numbers, keys, passwords, PINs, IPs) before it is analysed or used in a story. With a cloud storyteller only this scrubbed text could be sent, and only after the cloud approval you gave in M2.
- Files: `%LOCALAPPDATA%\PipeStory\media\<date>\note-…` (the note, the audio, the transcript, the insights).

## What to send back

- Did the microphone prompt appear once, and did recording/stop work?
- How long did the model download and the first transcription take? Was the transcript right in English? In Indonesian?
- Did the mood, promises and corrections make sense?
- Did the next episode call back your promise?
- Screenshots of the Director's commentary (light and dark).
