# Heavy jobs and the morning build (I2, I3)

## The morning episode always gets built (I2)

`pipestory morning` builds yesterday's episode. If that fails (network, provider, a crash, a
locked database) it tries again after 30 s, 2 min and 5 min (`buildfail.RETRY_DELAYS`). Then:

* a notification says so (once a day), `last_build_failure.json` in the data folder keeps the
  reason, Home shows a banner and Health a "Morning episode" check, both with **Try again**
  (builds that day again at once). The raw error is only inside "Technical details".
* if the storyteller stays down the **template episode** is kept, as before, and labelled
  (the episode says "written from the plain template"; Health shows a warning).
* the app asks again after 3 h; a successful build, also by hand, clears the note.

## Heavy jobs (I3)

For the story-reel renderer (ffmpeg), clips and cloud backup. State: `heavy_jobs.json`.

```python
from pipestory import heavy

@heavy.register("reel")
def reel(job, ctl):            # job["params"], ctl.progress(), ctl.check(), ctl.run_low(cmd)
    ctl.run_low(["ffmpeg", "-i", job["params"]["src"], "out.mp4"])   # low priority, stops when asked

heavy.enqueue(home, "reel", {"src": "..."}, label="Story reel")
```

* The app runs `pipestory heavy tick` every minute at below-normal priority; a tick runs the
  next queued job only if nothing is paused (the job, **Pause all heavy jobs**, PipeStory's
  privacy pause) and the PC is idle (no input for `idle_minutes`, default 5) or on AC power.
  Setting `when`: `idle_or_ac` (default), `idle`, `ac`, `always` (Jobs list, or
  `pipestory heavy config --when idle`).
* `ctl.run_low` starts children with BELOW_NORMAL priority and kills them when the job must
  give way; the job goes back to queued/paused and starts over on a later tick.
* CLI: `pipestory heavy list|add|pause|resume|pause-all|resume-all|remove|config --json`.
  `add --kind noop` is a test job.
