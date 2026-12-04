import { describe, expect, it } from "vitest";
import { describeArgs, jobFor, jobs, trackJob } from "../lib/jobsStore.svelte";

describe("jobs", () => {
  it("names a retime by its note and tracks progress then done", async () => {
    expect(describeArgs(["notes", "process", "--date", "2026-01-02", "--retime", "n1"])[1]).toBe("note:n1");
    await trackJob(["notes", "process", "--date", "2026-01-02", "--retime", "n1"], async (h) => {
      h.progress({ pct: 40 });
      expect(jobFor("note:n1")?.pct).toBe(40);
    });
    expect(jobFor("note:n1")).toBeUndefined();
    expect(jobs.list[0].state).toBe("done");
  });
  it("records the reason when it fails", async () => {
    await expect(trackJob(["export"], async () => { throw new Error("disk full"); })).rejects.toThrow("disk full");
    expect(jobs.list[0].state).toBe("failed");
    expect(jobs.list[0].error).toBe("disk full");
  });
  it("hides a quick job", async () => {
    const n = jobs.list.length;
    await trackJob(["notes", "list"], async () => 1, 1000);
    expect(jobs.list.length).toBe(n);
  });
});
