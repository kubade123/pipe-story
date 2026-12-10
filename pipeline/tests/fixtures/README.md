# Fixture day: 2026-11-27 (timezone +07:00, day start 04:00)

`spool/2026-11-27.jsonl` (local times; the file holds UTC = local − 7 h):

| # | Local | App | State | Seconds | Notes |
|---|---|---|---|---|---|
| 1 | 08:00–09:00 | Code.exe | active | 3600 | |
| 2 | 09:00–09:20 | chrome.exe | active | 1200 | title matches a Stack Overflow visit |
| 3 | 09:20–09:30 | Code.exe | active | 600 | |
| – | | | | | malformed line (ignored) |
| 4 | 09:30–09:45 | Code.exe | idle | 900 | |
| 5 | 09:45–10:00 | — | locked | 900 | |
| 6 | 10:00–10:30 | chrome.exe | passive | 1800 | YouTube title |
| 7 | 10:30–11:00 | chrome.exe | active | 1800 | Reddit title |
| 8 | 10:58–11:10 | slack.exe | active | 600 after trim | overlaps #7 by 2 min; title has an email |
| 9 | 11:10–11:30 | ApplicationFrameHost.exe | active | 1200 | unresolved UWP host: counts against coverage |
| – | 11:30–13:00 | | | | sleep gap |
| 10 | 13:00–17:30 | Code.exe | active | 16200 | longer than 4 h: data-quality check fails |
| 11 | 17:30–17:35 | KeePassXC.exe | active | dropped | `denylist_apps` |
| 12 | 17:35–17:45 | WindowsTerminal.exe | active | 600 | title has DB credentials and an IP |
| 13 | 23:30–01:00 | chrome.exe | active | 5400 | late night |
| – | next day 04:00 | | | | other story_date (ignored) |

Golden numbers: active 31 200 s, passive 1 800, idle 900, locked 900; unlocked
33 900, attributed 32 700 → coverage 96.46 %. Focus arcs: 08:00–09:30 (5 400),
10:30–11:30 (3 600), 13:00–17:45 (16 800, longest), 23:30–01:00 (5 400).
Chrome (built by `tests/chrome_fixture.py`, two profiles): 15 page visits after
dropping a subframe, a `chrome://` page, a denylisted bank and a next-day
visit; 4 chains; the 10:31–10:44 chain (7 pages, 5 domains, 0 % work) is the
only rabbit hole.

## audio/jfk.wav

11 s of speech, 16 kHz mono PCM (John F. Kennedy, inaugural address, 1961; public domain), the sample
that ships with whisper.cpp (`samples/jfk.wav`, SHA-256 59dfb9a4…7860e). Used by the speech-to-text
tests: "ask not what your country can do for you".
