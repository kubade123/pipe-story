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

  it("an empty day says so and offers the way back", async () => {
    api.statsShow.mockResolvedValue({ ...structuredClone(empty), period: { ...empty.period, date: "2026-10-01", today: "2026-11-29" } });
    render(StatsPage, { initial: "2026-10-01" });
    expect(await screen.findByTestId("stats-empty")).toBeTruthy();
    expect(screen.getByText(t("ui.stats.back_today"))).toBeTruthy();
    expect(screen.queryByTestId("stats-chart")).toBeNull();
  });
});
