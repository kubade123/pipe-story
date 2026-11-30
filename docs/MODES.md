# PipeStory modes (M7): rules and contracts

Companion to [PRD.md](PRD.md) §3.4, [NARRATOR.md](NARRATOR.md), [I18N.md](I18N.md) and [SOULS.md](SOULS.md). A **mode** decides what the day is about; the **voice** (Roast, Coach, Noir or the owner's own storyteller, a soul) decides the tone. Code: `pipeline/pipestory/modes/`, UI `app/src/lib/DayView.svelte` + `app/src/lib/modes/`.

## 1. Lifecycle

- Each day has tabs: **Story** (default) · Data · Portfolio · Learner · Balance (Balance can be hidden: Settings → Ways to read a day, `[modes] show_balance`).
- Only Story is built in the morning. A mode page is built the **first time its tab is opened** (`pipestory mode show --date D --mode M`), then cached in `episodes/modes/D.M.json` and in `gold_episodes` (key `story_date + mode`; M2–M6 databases are migrated on first open).
- Cached pages are reused until their input changes: the input hash covers the facts, the storyteller input, the voice, the language and the prompt version. A rebuild of day D (`run --date D --force`, a note added later) marks D's pages **stale**; the next open recomputes and keeps the page when nothing changed. A page follows the story's voice (switching the story's voice rewrites a page on its next open). **Rewrite this page** = `mode regenerate` (forced).
- The page's facts are deterministic; the storyteller writes only words (one call per page), checked by the same fact validator as episodes (`narrator/facts.py`: every time, duration, count and percentage must be in the input), one retry with the violations, then **built-in template words** per mode. `validation_status` is `passed | retried | template`.
- Prompts: `modes/prompts/base.md` + `<mode>.md` + `tones.md`, each versioned; `prompt_version` = `modes-base-N+<mode>-N+tones-N`. The request is written to `logs/prompts/D/<time>-mode-M-payload.json` before anything is sent; cloud storytellers need `allow_cloud` and the existing approval.
- **Voice and language** follow the day's story: a page uses the story's voice, or the owner's storyteller (its soul text in the same delimited block as episodes, its never-mention words checked) and the story language (`[language] stories`, or the soul's own language), with that language's narrator rules. The storyteller reads durations in the language's long form ("4 jam 40 menit"); the page shows the short form ("4 j 40 m"). Built-in words and UI strings come from `locales/<code>.json` (`story.modes.*`, `ui.modes.*`).
- Voice notes feed every mode (`notes_today`, scrubbed; Roast softened after a low note, M4 rule). Phone data counts in every mode.

## 2. Silver and gold

| Table | Grain | Built from |
|---|---|---|
| `silver_work_items` | a project, file or shipping signal (git push, tests, deploy, commit) of D | scrubbed PC timeline titles (`project_in`, `files_in`), terminal titles |
| `silver_learning_topics` | a topic learned on D | Chrome segments on learning sites (docs, Q&A, tutorials, `[modes] learning_domains`; video sites only with tutorial-like titles), a file type used for the first time, "I learned / TIL / belajar …" sentences in notes, learning apps on the phone (≥ 5 min) |
| `dim_skill` | a skill across all days | work items (doing time) + topics (learning time); skills from file extensions, keywords and apps |
| `gold_portfolio_entries` | a confirmed accomplishment | rebuilt from `portfolio.json` (the owner's decisions) |
| `gold_episodes` | one page per day and mode | as above |

Both silver tables are rebuilt per `story_date` in the run (step `silver_mode_items`) and, for days built before M7, when a page needs them.

## 3. Data

Metrics (PC unless marked): screen, active, focus, longest focus, app switches, pages, sites, rabbit holes, after 23:00, first and last activity (clock times measured from the day start), phone time, pickups, phone after 23:00, notes. Each with today, the 7- and 30-day averages over earlier days **with data**, and the change. Anomaly rules:

- **A** ≥ 5 earlier days in 30: |today − avg30| ≥ 2 σ and ≥ the floor → high/low
- **B** else ≥ 3 earlier days in 7, avg7 > 0: |today − avg7| ≥ 50 % of avg7 and ≥ the floor → high/low
- **C** today > 0 while ≥ 3 earlier days were all 0 → first

Floors: 30 min for durations and clock times, 10 for counts (3 for rabbit holes and notes). Charts: 24 hourly bars from the day start (PC and phone), the last 30 days, top PC and phone apps; SVG with text alternatives, colors from the theme tokens (light and dark). The storyteller writes one line of commentary.

## 4. Portfolio

Candidates (stable ids from date, kind and key, so decisions survive rewrites): a project with ≥ 30 min active (files, skills, push/tests signals); a new file (never seen before, only once there is history) with ≥ 20 min that is not the file the project's day opened with; a push/deploy on a project with 10–30 min; a note sentence saying something was finished ("fixed", "shipped", "selesai", …, not "tomorrow I will"). The storyteller words each one (title + one sentence). **Nothing enters the portfolio until the owner confirms it** (Confirm, Edit = confirm with changes, Reject, Undo); decisions are in `portfolio.json`. Roll-ups (`portfolio rollup --week|--month`) use confirmed entries only: résumé bullets and a LinkedIn draft with Copy buttons. PipeStory never posts anything. The M6 export carries confirmed entries (PDF chapter, `portfolio.md`, `portfolio.json`).

## 5. Learner

Topics with source (scrubbed host), learning vs doing (doing = active time outside browsers, chat, mail and media), today-I-learned cards, a learning streak (consecutive days with a topic), a skill map. Review questions (up to 3 per day) are due the **next story day**: Leitner boxes with reviews after 1, 3, 7, 14, 30 days; *remembered* moves up a box, *forgot* goes back to box 0 (tomorrow), *skip* asks again tomorrow; after the last box a card is retired. Cards and answers: `learner/cards.json` (exported).

## 6. Balance

Breaks (gaps ≥ 5 min between moments on screen), the longest stretch without one, after-23:00 time (PC and phone), late nights this week, focus share, hours with ≥ 15 app switches, phone time and pickups. Suggestion rules (at most 3): `long_stretch` ≥ 2 h, `late_night` ≥ 30 min, `phone_late` ≥ 30 min, `few_breaks` (≥ 4 h on screen, ≤ 1 break), `fragmented` (≥ 2 hours), else `good`. Words are offers, never orders: "you should / must / need to" fails the check.

## 7. Privacy

Inputs are built from silver/gold only (scrubbed titles and hosts, scrubbed notes, the scrubbed profile); topics or entries whose names were scrubbed are dropped. `tests/test_privacy_prompt.py` builds every mode (and a roll-up) for a day full of secrets in titles, browsing, phone labels and notes and searches every request, page, review card and decision file: 0 leaks. `tools/story-eval` scans mode payloads and pages too.

## 8. Phone

The PC serves `GET /v1/episodes/D/modes` → `{date, modes: {data, portfolio, learner, balance}}` (the pages built so far, decisions included). The phone fetches them with the episode on every sync and shows them as **read-only** tabs; confirming entries and answering questions stay on the PC.
