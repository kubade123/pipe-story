# Google Calendar source (parked design, not built)

Status: **parked by the owner (2026-12-02).** Nothing below is implemented. This file holds
the design worked out against the code on `main` (0.11.1) so the work can resume later.

## Scope (owner-approved)

Read-only Google Calendar as a new episode source (PRD §5.5 "Calendar: meetings, events,
read-only"). Every option is the user's choice in the app.

## Design

**OAuth.** Installed-app OAuth 2.0 with PKCE (S256) and a loopback redirect
(`http://127.0.0.1:<random port>`), opened in the system browser. Scopes:
`https://www.googleapis.com/auth/calendar.readonly openid email` (email only to show which
account). `access_type=offline`, `prompt=consent`. More than one account; Disconnect revokes
the token at Google (`oauth2.googleapis.com/revoke`) and deletes it locally.
Runs in the pipeline sidecar as `pipestory calendar connect` (a streamed job, like
`voice setup`), so it needs `"calendar"` in `allowed()` in `app/src-tauri/src/lib.rs`.

**Client ID/secret.** Build time: the Tauri app reads `GOOGLE_OAUTH_CLIENT_ID` and
`GOOGLE_OAUTH_CLIENT_SECRET` with `option_env!` (`build.rs`: `rerun-if-env-changed`) and
hands them to pipeline child processes as `PIPESTORY_GOOGLE_CLIENT_ID/SECRET` (an empty value
counts as missing). The GitHub Actions secrets are passed only to the `tauri build` steps
in `release.yml` and the FULL `windows` job in `ci.yml`, so CI passes without them, and
the cached PyInstaller exe never contains them. Settings › Advanced: the user can paste their
own client ID + secret, kept in secret storage and used before the built-in one. With neither,
Connect shows "Calendar isn't set up in this build".

**Secrets.** Refresh tokens and the user's client secret go through `pipestory/secrets.py`
(Windows Credential Manager, which uses DPAPI), under targets `PipeStory/calendar/...`. They are
never written to `pipestory.toml` or logged. Account metadata (email, chosen calendars,
sync tokens, last sync, last error) lives in `calendar/accounts.json` in the data folder.

**Settings** (`[calendar]` in pipestory.toml, new Settings tab "Calendar", EN + ID):
`titles = "scrubbed" | "time_only"` (default scrubbed), `skip_private = true`,
`skip_declined = true`, `skip_all_day = true`. Calendar checkboxes per account from
`calendarList` (default: primary only). Status line: last sync time, errors in plain words
("Google sign-in expired — reconnect").

**Sync.** Incremental `events.list` with `singleEvents=true`. The first full sync uses
`timeMin` = now − 35 days (bronze retention). Later syncs send `syncToken`; a 410 response
starts a new full sync. Sync runs at the start of `pipestory run` (a step that never fails the
run) and from Settings › Sync now. It writes JSON cache files only, never DuckDB.

**Data model.**
- bronze `bronze_calendar_events` (`device_id = calendar-<account hash>`, `source = calendar`,
  start/end UTC, title, visibility, my response, all-day, story_date, lineage). Private,
  declined, cancelled and all-day events, and titles matching the denylist, are dropped at
  ingest, so they are never stored.
- silver `silver_meetings`: events clipped to the 04:00→04:00 story day, with scrubbed titles.
  Before the existing scrubber runs, URLs are replaced with `[link]`, Meet-style codes and
  long digit groups with `[code]`.
- gold `gold_daily_metrics.meetings`: count, meeting_sec (overlaps merged), and items.
  Meetings are kept apart from screen time and never added to it.
- Narrator: `day.meetings` (start, end, length, plus title only in "scrubbed" mode) and
  `day.meeting_time`. The fact validator already accepts every value in the input.
  Stats: one sentence of meeting time in the day narrative.

**Tests planned.** A fake Google token + Calendar server (code exchange, refresh,
expired/revoked token, private/declined filtering, incremental sync + 410), scrubbing, and
a prompt-payload scan proving time-only mode sends no titles. Web UI screenshots EN/ID
of Settings › Calendar: not connected, connected with 2 calendars, error. No live Google
calls in CI.

## Not done

Everything: code, UI, i18n keys, tests, CI/release secrets wiring, version bump
(it was to be 0.14.0), and release notes.
