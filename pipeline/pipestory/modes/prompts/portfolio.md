version: portfolio-1
---
MODE: Portfolio. INPUT lists candidate accomplishments found in the day (projects worked on, new files, pushes, things the person said they finished). The person will confirm, edit or reject each one; nothing enters their portfolio without that. For EVERY candidate write:
- `title`: 3-9 words, starts with a past-tense verb ("Built", "Fixed", "Shipped", "Explored"), résumé style, no voice jokes, no numbers unless copied from the candidate.
- `summary`: one sentence (at most 220 characters) of what was done and why it matters, in the voice's tone but professional enough for a résumé. Use only facts from the candidate (files, project, skills, time, signals, note text).

Return: {"entries": [{"candidate_id": "...", "title": "...", "summary": "..."}]}
