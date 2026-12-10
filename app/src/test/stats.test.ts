import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { beforeEach, describe, expect, it, vi } from "vitest";
import day from "../../public/demo/stats/day.2026-11-29.en.json";
import week from "../../public/demo/stats/week.2026-11-29.en.json";
import empty from "../../public/demo/stats/empty.day.en.json";
import vscode from "../../public/demo/stats/app.vs-code.en.json";

const api = vi.hoisted(() => ({ statsShow: vi.fn(), statsApp: vi.fn() }));
vi.mock("../lib/api", () => api);

import StatsPage from "../lib/stats/StatsPage.svelte";
import { setLang, t } from "../lib/i18n.svelte";

describe("Stats page (0.11)", () => {
  beforeEach(() => {
    setLang("en");
    api.statsShow.mockReset();
    api.statsApp.mockReset();
  });

  it("story first, then the numbers, the annotated chart, chapters and apps; tap an app for its history", async () => {
    api.statsShow.mockImplementation((p: string) => Promise.resolve(structuredClone(p === "week" ? week : day)));
    api.statsApp.mockResolvedValue(structuredClone(vscode));
    const onepisode = vi.fn();
    render(StatsPage, { onepisode });
    const story = await screen.findByTestId("stats-story");
    expect(api.statsShow).toHaveBeenCalledWith("day", "today");
    expect(story.textContent).toContain(day.story.paragraph.join(" "));
    expect(screen.getByTestId("stats-callout").textContent).toBe(day.story.callouts[0].text);
    expect(screen.getByTestId("stats-chart").children.length).toBe(24);
    expect(screen.getByTestId("stats-chapters").querySelectorAll("li").length).toBe(3);
    expect(screen.getByTestId("stats-delta").textContent).toBe(t("ui.stats.up", { pct: day.headline.screen_delta_pct }));
    await fireEvent.click(screen.getByTestId("stats-episode"));
    expect(onepisode).toHaveBeenCalledWith("2026-11-29");
    await fireEvent.click(screen.getByTestId("stats-apps").querySelector("button")!);
    expect(await screen.findByTestId("stats-app-history")).toBeTruthy();
    await waitFor(() => expect(screen.getByTestId("stats-app-history").textContent).toContain(vscode.line!));
    await fireEvent.click(screen.getByRole("tab", { name: t("ui.stats.period.week") }));
    await waitFor(() => expect(screen.getByTestId("stats-chart").children.length).toBe(7));
    expect(api.statsShow).toHaveBeenLastCalledWith("week", "2026-11-29");
    expect(screen.queryByTestId("stats-chapters")).toBeNull();
  });

  it("while counting, a skeleton of the page shows (no bare 'Counting…' line)", async () => {
    let answer: (v: unknown) => void = () => {};
    api.statsShow.mockReturnValue(new Promise((r) => (answer = r)));
    render(StatsPage, {});
    const skel = await screen.findByTestId("stats-skeleton");
    expect(skel.getAttribute("aria-busy")).toBe("true");
    expect(skel.querySelector(".sr-only")!.textContent).toBe(t("ui.stats.loading"));
    answer(structuredClone(day));
    expect(await screen.findByTestId("stats-story")).toBeTruthy();
    expect(screen.queryByTestId("stats-skeleton")).toBeNull();
  });

  it("an empty day says so and offers the way back", async () => {
    api.statsShow.mockResolvedValue({ ...structuredClone(empty), period: { ...empty.period, date: "2026-10-01", today: "2026-11-29" } });
    render(StatsPage, { initial: "2026-10-01" });
    expect(await screen.findByTestId("stats-empty")).toBeTruthy();
    expect(screen.getByText(t("ui.stats.back_today"))).toBeTruthy();
    expect(screen.queryByTestId("stats-chart")).toBeNull();
  });

  // 0.15.1 regression (owner's PC): "other" (unknown apps) is one of the top six AND there are
  // more than six categories. The donut used to add a second "other" slice for the rest: a
  // duplicate key in a keyed each, the page threw while drawing and stayed on "Counting…".
  it("unknown apps in the top six plus a long tail: one 'other' slice, the page draws", async () => {
    const d = structuredClone(day) as typeof day;
    const total = d.summary.screen_sec;
    const share: [string, number][] = [["code", 30], ["other", 20], ["chat", 15], ["browsing", 10], ["video", 10], ["social", 5], ["music", 5], ["files", 5]];
    d.summary.categories = share.map(([key, pct]) => ({ key, sec: Math.round((total * pct) / 100), pct }));
    api.statsShow.mockResolvedValue(d);
    render(StatsPage, {});
    expect(await screen.findByTestId("stats-story")).toBeTruthy();
    const legend = [...screen.getByTestId("stats-categories").querySelectorAll("li span")].map((x) => x.textContent);
    expect(legend.filter((x) => x === t("ui.stats.cat.other"))).toHaveLength(1);
    expect(legend).toHaveLength(7); // six named categories + one "other": its own 20% + files 5%
    expect(screen.getByTestId("stats-categories").querySelector("li:last-child b")!.textContent).toBe("25%");
  });

  it("a failed answer shows the error with Try again and Copy details", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.assign(navigator, { clipboard: { writeText } });
    api.statsShow.mockRejectedValueOnce(new Error(t("ui.errors.timed_out", { s: 20 }))).mockResolvedValue(structuredClone(day));
    render(StatsPage, {});
    const err = await screen.findByTestId("stats-error");
    expect(err.textContent).toContain(t("ui.errors.timed_out", { s: 20 }));
    await fireEvent.click(screen.getByText(t("ui.stats.copy_details")));
    await waitFor(() => expect(writeText).toHaveBeenCalled());
    expect(writeText.mock.calls[0][0]).toContain("period=day date=today");
    await fireEvent.click(screen.getByText(t("ui.stats.retry")));
    expect(await screen.findByTestId("stats-story")).toBeTruthy();
    expect(api.statsShow).toHaveBeenCalledTimes(2);
  });

  it("an answer the page cannot draw shows an error with Try again, never an endless Counting…", async () => {
    const broken = { ...structuredClone(day), story: null };
    api.statsShow.mockResolvedValueOnce(broken).mockResolvedValue(structuredClone(day));
    render(StatsPage, {});
    expect(await screen.findByTestId("stats-error")).toBeTruthy();
    expect(screen.queryByTestId("stats-skeleton")).toBeNull();
    await fireEvent.click(screen.getByText(t("ui.stats.retry")));
    expect(await screen.findByTestId("stats-story")).toBeTruthy();
  });
});
