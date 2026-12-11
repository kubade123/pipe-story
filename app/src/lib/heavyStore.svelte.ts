// I3: the heavy background jobs (story reel, clips, cloud backup) as the Jobs list shows
// them. The jobs live in the data folder and run in the pipeline (heavy.py); this store
// only mirrors them and sends the owner's pause / resume / "when" choices.
import { heavy as call } from "./api";
import type { HeavyState } from "./settings-types";

export const heavyState = $state<HeavyState>({ paused_all: false, settings: { when: "idle_or_ac", idle_minutes: 5 }, jobs: [], blocked: "" });

function take(s: HeavyState) {
  heavyState.paused_all = s.paused_all;
  heavyState.settings = s.settings;
  heavyState.jobs = s.jobs;
  heavyState.blocked = s.blocked;
}

export const heavyActive = () => heavyState.jobs.filter((j) => j.state !== "done" && j.state !== "failed");

export async function loadHeavy(action: Parameters<typeof call>[0] = "list", extra: string[] = []): Promise<void> {
  try {
    take(await call(action, extra));
  } catch {
    /* the list stays as it was; the next poll tries again */
  }
}

export const pauseHeavy = (id: string) => loadHeavy("pause", ["--id", id]);
export const resumeHeavy = (id: string) => loadHeavy("resume", ["--id", id]);
export const removeHeavy = (id: string) => loadHeavy("remove", ["--id", id]);
export const pauseAllHeavy = (on: boolean) => loadHeavy(on ? "pause-all" : "resume-all");
export const setHeavyWhen = (when: string) => loadHeavy("config", ["--when", when]);
