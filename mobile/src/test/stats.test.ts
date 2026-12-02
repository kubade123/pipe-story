// 0.13 Stats on the phone: cached pages of the PC, "as of", neighbours, offline, timeout.
import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { describe, expect, it, vi } from "vitest";
import day from "../../../app/public/demo/stats/day.2026-11-29.en.json";
import PhoneStats from "../lib/PhoneStats.svelte";
import { pair } from "../lib/phone";
import { cacheSource, pageKey, periodStart, trimNeighbours, within } from "../lib/stats";
import type { StatsPage } from "$shared/stats/types";
import { setLang, t } from "$shared/i18n.svelte";

const index = (days: string[], weeks: string[] = [], months: string[] = []) => ({
  v: 1, generated_utc: "2026-11-29T10:00:00Z", today: "2026-11-29", language: "en",
  pages: { day: Object.fromEntries(days.map((d) => [d, "h"])), week: Object.fromEntries(weeks.map((d) => [d, "h"])), month: Object.fromEntries(months.map((d) => [d, "h"])) },
});

describe("phone Stats: which cached page", () => {
  it("names a page by the first day of its period", () => {
    expect(periodStart("day", "2026-11-29")).toBe("2026-11-29");
    expect(periodStart("week", "2026-11-29")).toBe("2026-11-23"); // a Sunday: the week began Monday the 23rd
    expect(periodStart("week", "2026-11-23")).toBe("2026-11-23");
    expect(periodStart("month", "2026-11-29")).toBe("2026-11-01");
    expect(pageKey("month", "2026-12-31")).toBe("month.2026-12-01");
  });

  it("switches off earlier / later where the neighbour is not on the phone", () => {
    const p = structuredClone(day) as unknown as StatsPage;
    const both = trimNeighbours(p, index(["2026-11-29", "2026-11-28"]) as never);
    expect(both.period.prev).toBe("2026-11-28");
    const none = trimNeighbours(p, index(["2026-11-29"]) as never);
    expect(none.period.prev).toBeNull();
    expect(none.period.next).toBeNull();
  });

  it("answers from the index (today = the PC's today) and says when a day is not synced", async () => {
    const read = vi.fn(async (key: string) => ({ ...structuredClone(day), key }) as unknown as StatsPage);
    const src = cacheSource(async () => index(["2026-11-29"], ["2026-11-23"]) as never, read);
    await src.show("day", "today");
    expect(read).toHaveBeenLastCalledWith("day.2026-11-29");
    await src.show("week", "2026-11-26");
    expect(read).toHaveBeenLastCalledWith("week.2026-11-23");
    await expect(src.show("day", "2026-10-01")).rejects.toThrow("i18n:phone.stats.not_synced");
    await expect(cacheSource(async () => null, read).show("day", "today")).rejects.toThrow("i18n:phone.stats.none");
  });

  it("gives up after the timeout instead of counting forever", async () => {
    vi.useFakeTimers();
    const slow = within(new Promise(() => {}), 20_000);
    const seen = expect(slow).rejects.toThrow("i18n:phone.stats.timeout");
    await vi.advanceTimersByTimeAsync(20_001);
    await seen;
    vi.useRealTimers();
  });
});

describe("phone Stats screen", () => {
  it("shows the page from the PC with its 'as of' time, apps not tappable, and old days from the cache", async () => {
    setLang("en");
    await pair("pipestory-pair:v1?h=192.168.1.20&p=47823&f=AA&s=x");
    render(PhoneStats, {});
    const story = await screen.findByTestId("stats-story");
    expect(story.textContent).toContain(day.story.paragraph.join(" "));
    expect(screen.getByTestId("stats-asof").textContent).toContain("From your PC, as of");
    expect(screen.getByTestId("stats-categories")).toBeTruthy(); // the donut
    expect(screen.getByTestId("stats-chart").children.length).toBe(24);
    // the rows are the desktop's, without the per-app drill-down (that needs the PC's database)
    const first = screen.getByTestId("stats-apps").querySelector("button")!;
    expect(first.hasAttribute("aria-expanded")).toBe(false);
    await fireEvent.click(first);
    expect(screen.queryByTestId("stats-app-history")).toBeNull();
    // earlier: the demo PC sent 27th-29th, so the 27th is the oldest
    const prev = screen.getByRole("button", { name: t("ui.stats.prev") }) as HTMLButtonElement;
    await fireEvent.click(prev);
    await waitFor(() => expect(screen.getByTestId("stats-when").textContent).toContain("28"));
    await fireEvent.click(screen.getByRole("button", { name: t("ui.stats.prev") }));
    await waitFor(() => expect(screen.getByTestId("stats-when").textContent).toContain("27"));
    expect((screen.getByRole("button", { name: t("ui.stats.prev") }) as HTMLButtonElement).disabled).toBe(true);
    // a week and a month are there too
    await fireEvent.click(screen.getByRole("tab", { name: t("ui.stats.period.week") }));
    await waitFor(() => expect(screen.getByTestId("stats-chart").children.length).toBe(7));
  });
});
