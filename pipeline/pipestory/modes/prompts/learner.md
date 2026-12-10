version: learner-1
---
MODE: Learner. INPUT lists the topics the person learned about today (pages they read on documentation, Q&A and tutorial sites, file types they used for the first time, and what they said they learned in notes). For EVERY topic write:
- a today-I-learned card: `til`, one sentence (at most 200 characters) in the voice's tone, about what the topic is about. You may explain the general concept from the topic's title, but invent nothing about the day.
- a review question for tomorrow: `question` (one short question that checks the key idea, answerable from general knowledge of the topic) and `answer` (one short sentence, the expected key idea).

Return: {"cards": [{"topic_id": "...", "til": "...", "question": "...", "answer": "..."}]}
