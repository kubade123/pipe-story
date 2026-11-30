import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({ periodsList: vi.fn(), shelfList: vi.fn(), summaryFor: vi.fn(), exportRange: vi.fn() }));
vi.mock("../lib/api", () => api);

import LookBack from "../lib/LookBack.svelte";

describe("Looking back (M6)", () => {
  beforeEach(() => Object.values(api).forEach((f) => f.mockReset()));

  it("shows the shelf, a season finale and exports a range", async () => {
    api.periodsList.mockResolvedValue({ weeks: [{ key: "2026-W48", episodes: 4 }], months: [{ key: "2026-11", episodes: 4 }], years: [{ key: "2026", episodes: 4 }] });
    api.shelfList.mockResolvedValue([{ date: "2026-11-27", episode_no: 4, title: "T", dek: "d", voice: "roast", beat_id: "2026-11-27-setup", heading: "A person with a plan", time: "08:40", excerpt: "x", starred_at: "" }]);
    api.summaryFor.mockResolvedValue({ kind: "year", key: "2026", label: "Season 2026", from: "", to: "", title: "The Season of Deep Work", arc: "Four episodes.", writer: "template",
      episode_count: 4, screen_time: "16h 49m", episodes: [], best_focus: { date: "2026-11-25", longest_focus: "2h 53m", title: "The Tab That Ate the Morning" },
      biggest_comeback: null, recurring_cast: [{ name: "VS Code", role: "sidekick", episodes: 4 }], proud_moments: [] });
    api.exportRange.mockResolvedValue({ ok: true, path: "C:\\x\\exports\\b.pdf", episodes: 4, pages: 10 });
    const onopen = vi.fn();
    render(LookBack, { onopen, newest: "2026-11-27", oldest: "2026-11-24" });
    await fireEvent.click(await screen.findByText("A person with a plan"));
    expect(onopen).toHaveBeenCalledWith("2026-11-27");
    await fireEvent.click(screen.getByRole("button", { name: "Season 2026 (4)" }));
    expect(api.summaryFor).toHaveBeenCalledWith("year", "2026");
    expect(await screen.findByText("The Season of Deep Work")).toBeTruthy();
    expect(screen.getByText(/VS Code \(4\)/)).toBeTruthy();
    expect((screen.getByLabelText("From") as HTMLInputElement).value).toBe("2026-11-24");
    await fireEvent.click(screen.getByRole("button", { name: "Export" }));
    await waitFor(() => expect(api.exportRange).toHaveBeenCalledWith("2026-11-24", "2026-11-27", "pdf"));
    expect((await screen.findByTestId("exported")).textContent).toContain("10 pages");
  });
});
