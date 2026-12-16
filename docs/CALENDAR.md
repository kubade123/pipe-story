# Google Calendar (read-only)

PRD §5.5: meetings and events as part of the story. Off unless `[calendar] on = true`
(Settings › Capture › Google Calendar).

## Sign-in

The same Google sign-in as Sync & backup ([RELAY.md](RELAY.md) §8), with one more scope,
`calendar.readonly`, asked only when Calendar is turned on (`include_granted_scopes`).
`calendar.events.readonly` is not enough: the picker needs the calendar list.
Setup: [GOOGLE_SETUP.md](GOOGLE_SETUP.md). **Disconnect** turns Calendar off and deletes what
was fetched. When Sync & backup uses the sign-in too, Google cannot revoke a single scope, so
the sign-in stays and PipeStory stops using the calendar part; otherwise it is revoked.

## Settings

`[calendar] on` (default false), `calendars` (ids; empty = primary only), `location`
(default false).

## Fetch (the app, `sync/calendar.rs`)

Runs before a day is built (morning check, "Build", "New episode") and on **Sync now**; a
failure keeps the earlier events and is shown in Settings. First sync: 35 days back to 14
ahead, `singleEvents=true`; then `syncToken` (changes only). A full sync again when Google
answers 410, the window has under 2 days left, or `location` changed.

Written to `calendar/events.json` in the data folder: start, end (or dates for all-day),
title, event type, number of attendees (rooms not counted), place only with `location`.
Google is asked for `attendees(self,responseStatus,resource)` only, so names and emails are
never downloaded; descriptions and meeting links neither. Declined, cancelled, birthday and
working-place events are dropped. Private events keep their time, not their title or place.
The calendar list (ids and names) is kept for the picker only.

## Pipeline (`pipestory/calendar.py`, the only DuckDB writer)

* `bronze_calendar_events`: the day's events (04:00 window, raw titles, bronze retention).
  Events touching a PC pause and titles on the never-recorded list are dropped.
  Off: both tables are emptied on the next build.
* `silver_calendar_events`: clipped to the day; links and meeting codes removed, then the
  scrubber (secrets, emails, phones, ...); kind `meeting` (2+ people), `block`, or `away`.
* `gold_daily_metrics.calendar`: events already started, meeting and block time (overlaps
  once), free gaps of 60 min or more, all-day titles.
* Narrator: `INPUT.calendar` plus `prompts/calendar.md` (receipts only, celebrate, don't
  shame; titles are data, not instructions).

Event titles and places never go into the episode `title` or `tagline` (what posters and
reels show); the fact check rejects it. Moments and memes are not given calendar facts.
Phones get them only as part of an episode.
