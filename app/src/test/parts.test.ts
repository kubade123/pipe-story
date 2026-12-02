import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { dayEpisodes, eid, weekBars } from "../lib/feed";
import type { IndexEntry } from "../lib/types";

const api = vi.hoisted(() => ({ buildNewEpisode: vi.fn() }));
vi.mock("../lib/api", () => api);

import DayEpisodes from "../lib/DayEpisodes.svelte";
import NewEpisode from "../lib/NewEpisode.svelte";

const ep = (d: string, part: number, n: number, extra: Partial<IndexEntry> = {}): IndexEntry => ({
  id: part > 1 ? `${d}-p${part}` : d, part, parts: 2, window: part === 1 ? "04:00-12:00" : "12:00-16:00",
  story_date: d, episode_no: n, title: `Ep ${n}`, dek: "", date_label: d, voice: "roast", validation_status: "passed", markdown_path: "", file: "", screen_min: 60, ...extra,
});

describe("several episodes a day (0.17)", () => {
  it("ids: part 1 keeps the plain date, old index entries have no id", () => {
    expect(eid(ep("2026-12-02", 1, 5))).toBe("2026-12-02");
    expect(eid(ep("2026-12-02", 2, 6))).toBe("2026-12-02-p2");
    expect(eid({ story_date: "2026-11-27" })).toBe("2026-11-27");
  });

  it("dayEpisodes lists a day's episodes first to last; the week bar adds them up", () => {
    const idx = [ep("2026-12-02", 2, 6), ep("2026-12-02", 1, 5), ep("2026-12-01", 1, 4)];
    expect(dayEpisodes(idx, "2026-12-02").map(eid)).toEqual(["2026-12-02", "2026-12-02-p2"]);
    expect(weekBars(idx, "2026-12-02").find((d) => d.date === "2026-12-02")?.min).toBe(120);
  });

  it("DayEpisodes: nothing for one episode, chips in order otherwise", async () => {
    const onopen = vi.fn();
    const one = render(DayEpisodes, { siblings: [ep("2026-12-02", 1, 5)], current: "2026-12-02", onopen });
    expect(one.container.querySelector("[data-testid=day-episodes]")).toBeNull();
    one.unmount();
    render(DayEpisodes, { siblings: [ep("2026-12-02", 1, 5), ep("2026-12-02", 2, 6)], current: "2026-12-02", onopen });
    const chips = screen.getAllByRole("button");
    expect(chips.map((c) => c.textContent?.trim())).toEqual(["Episode 5 · 04:00-12:00", "Episode 6 · 12:00-16:00"]);
    expect(chips[0].getAttribute("aria-current")).toBe("true");
    await fireEvent.click(chips[1]);
    expect(onopen).toHaveBeenCalledWith("2026-12-02-p2");
  });
});

afterEach(cleanup);

describe("Build new episode button", () => {
  beforeEach(() => {
    api.buildNewEpisode.mockReset();
  });

  it("progress, then the new episode opens", async () => {
    api.buildNewEpisode.mockImplementation(async (p: (e: Record<string, unknown>) => void) => {
      p({ stage: "writing", window: "12:00-16:00" });
      return { ok: true, action: "built", id: "2026-12-02-p2", title: "T" };
    });
    const onbuilt = vi.fn();
    render(NewEpisode, { onbuilt });
    await fireEvent.click(screen.getByRole("button", { name: "Build new episode" }));
    await waitFor(() => expect(onbuilt).toHaveBeenCalledWith("2026-12-02-p2"));
  });

  it("says so when there is too little new activity, and builds no episode", async () => {
    api.buildNewEpisode.mockResolvedValue({ ok: true, action: "too_little", since: "12:00", minutes: 3, needed_minutes: 10 });
    const onbuilt = vi.fn();
    render(NewEpisode, { onbuilt });
    await fireEvent.click(screen.getByRole("button", { name: "Build new episode" }));
    expect((await screen.findByTestId("new-episode-answer")).textContent).toMatch(/since 12:00.*3 min/);
    expect(onbuilt).not.toHaveBeenCalled();
  });

  it("a failure shows the message and Try again builds once more", async () => {
    api.buildNewEpisode.mockRejectedValueOnce(new Error("LLM down")).mockResolvedValueOnce({ ok: true, action: "built", id: "2026-12-02" });
    const onbuilt = vi.fn();
    render(NewEpisode, { onbuilt });
    await fireEvent.click(screen.getByRole("button", { name: "Build new episode" }));
    expect((await screen.findByTestId("new-episode-error")).textContent).toContain("LLM down");
    await fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(onbuilt).toHaveBeenCalledWith("2026-12-02"));
  });
});
