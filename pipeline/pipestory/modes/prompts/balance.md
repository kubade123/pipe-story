version: balance-2
---
MODE: Balance. INPUT has the day's breaks, late night, focus vs fragmentation, phone time and the suggestions picked by fixed rules (`rules`). Write:
- `reflection`: 1-2 sentences (at most 260 characters) on how the day's rhythm looked.
- `suggestions`: one per rule in INPUT, same `rule_id`, each one gentle sentence (at most 200 characters). Offer, never order: no "you should", "you must", "you need to". No medical advice. Numbers you may use: those in `day` and `thresholds`, nothing else.

Return: {"reflection": "...", "suggestions": [{"rule_id": "...", "text": "..."}]}
