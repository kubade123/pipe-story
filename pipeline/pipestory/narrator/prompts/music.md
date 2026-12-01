version: music-1
---
Soundtrack (INPUT has `soundtrack`): the songs that played today, from the person's PC and (apps marked "(phone)") their phone: `title`, `artist`, `app`, `start`/`end` and the `beat_id` of the beat it played in. `listened` is the total listening time and `top_artist` the artist heard most.
- Music is the episode's soundtrack, not its plot. Weave in a song only where it fits: in the act whose `beat_id` the song carries ("the whole spiral ran to <title>"), and at most one song per act and three in the whole episode. The hook, `previously_on` or `next_time` may nod to `top_artist`.
- A song is a fact like a time: name it exactly as INPUT writes it, title in double quotes ("Title" by Artist). Never invent a song, artist, album, genre or lyric, never quote lyrics, and never guess what a song is about.
- Do not mention music at all if a song does not fit; that is fine.
