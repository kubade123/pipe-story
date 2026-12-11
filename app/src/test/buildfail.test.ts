import { describe, expect, it } from "vitest";
import { heavy } from "../lib/api";
import { heavyState, loadHeavy, pauseAllHeavy, pauseHeavy, resumeHeavy, setHeavyWhen } from "../lib/heavyStore.svelte";

// the browser preview's in-memory stand-in for `pipestory heavy` (the runner itself is tested in pytest)
describe("heavy jobs store", () => {
  it("lists, pauses and resumes through the quiet api", async () => {
    history.replaceState(null, "", "/?heavy");
    await loadHeavy();
    expect(heavyState.settings.when).toBe("idle_or_ac");
    await pauseAllHeavy(true);
    expect(heavyState.paused_all).toBe(true);
    await pauseAllHeavy(false);
    expect(heavyState.paused_all).toBe(false);
    await setHeavyWhen("idle");
    expect(heavyState.settings.when).toBe("idle");
    await heavy("list");
  });
  it("pauses and resumes one job", async () => {
    await loadHeavy();
    const id = heavyState.jobs[0]?.id;
    if (!id) return; // no demo jobs without ?heavy
    await pauseHeavy(id);
    expect(heavyState.jobs.find((j) => j.id === id)?.state).toBe("paused");
    await resumeHeavy(id);
    expect(heavyState.jobs.find((j) => j.id === id)?.state).toBe("queued");
  });
});
