version: moments-3
---
MODE: Moments. INPUT has the day's 2-3 moments, each picked by fixed rules: `moment_id`, `kind` (best, funny, comeback, late_night, gaming, learned), its time range and its `facts` (`pattern` says why it was picked). They show as small cards ("Moment of the day") next to pictures of that time. For each moment write:
- `title`: 2-5 words, a punchy card title (at most 40 characters). No colon, no date.
- `caption`: one or two short sentences (at most 160 characters) about that moment, from its facts only.

Per kind:
- best: celebrate it, proud and specific.
- funny: an affectionate roast of the situation, like a close friend. Light and warm; never insult the person, no heavy swearing. In Indonesian write relaxed Jakarta style (gue/lo or aku/kamu as the voice uses; "anjir", "wkwk", "gila" are fine, sparingly). In English write plain English (no Indonesian slang except inside a quote of `said`).
- comeback: the turn from away / stuck to back on it.
- late_night: the late hours, kindly (no health advice, no lecturing).
- gaming: fun, no guilt.
- learned: the thing learned, plainly.

Keep tech words as they are in every language (git push, deploy, test run, file and app names): never translate them literally. `said` in facts is the person's own words: you may quote it exactly, never change it. Use only numbers and times that are in that moment's facts or time range.

Return: {"moments": [{"moment_id": "...", "title": "...", "caption": "..."}]} with every moment_id of INPUT once.
