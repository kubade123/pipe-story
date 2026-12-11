// 0.17: search over everything, "a month / a year ago today" cards, the one-time autostart question.
import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { highlight } from "../lib/feed";

const api = vi.hoisted(() => ({
  onThisDay: vi.fn(async () => ({ date: "", episodes: [], stars: { episode: false, acts: [] } })),
  agoToday: vi.fn(),
  searchAll: vi.fn(),
  configShow: vi.fn(),
  configSave: vi.fn(),
  buildStatus: vi.fn(async () => null),
  heavy: vi.fn(async () => ({ paused_all: false, settings: { when: "idle_or_ac", idle_minutes: 5 }, jobs: [], blocked: "" })),
  onAppEvent: vi.fn(async () => () => {}),
  runJob: vi.fn(),
  applyAppSettings: vi.fn(async () => null),
}));
vi.mock("../lib/api", () => api);

import Home from "../lib/Home.svelte";
import AutostartAsk from "../lib/AutostartAsk.svelte";

const INDEX = [{ story_date: "2026-11-27", episode_no: 4, title: "The Reddit spiral", dek: "d", date_label: "Friday, 27 November", voice: "roast", validation_status: "ok", markdown_path: "", file: "" }];

describe("0.17 search", () => {
  beforeEach(() => Object.values(api).forEach((f) => f.mockReset?.()));

  it("shows snippet, date and what matched, marks the words, opens the day", async () => {
    api.onThisDay.mockResolvedValue({ date: "", episodes: [], stars: { episode: false, acts: [] } });
    api.searchAll.mockResolvedValue([{ date: "2026-11-02", episode_no: 2, title: "Calm", kind: "note", kinds: ["note"], snippet: "remember to call the plumber tomorrow" }]);
    const onopen = vi.fn();
    render(Home, { index: INDEX as never, kind: "search", query: "plumber", onopen });
    const hits = await screen.findByTestId("search-hits");
    expect(api.searchAll).toHaveBeenCalledWith("plumber");
    expect(hits.textContent).toContain("Calm");
    expect(hits.textContent).toContain("Note");
    expect(hits.textContent).toContain("remember to call the plumber tomorrow");
    expect(hits.querySelector("mark")?.textContent).toBe("plumber");
    expect(screen.getByTestId("search-count").textContent).toBe("1 episode found");
    await fireEvent.click(hits.querySelector("button")!);
    expect(onopen).toHaveBeenCalledWith("2026-11-02");
  });

  it("falls back to the title matches when the full search is unavailable, and says when nothing matches", async () => {
    api.searchAll.mockRejectedValue(new Error("no"));
    render(Home, { index: INDEX as never, kind: "search", query: "reddit", onopen: vi.fn() });
    await waitFor(() => expect(api.searchAll).toHaveBeenCalled());
    expect(await screen.findByText("The Reddit spiral")).toBeTruthy();
  });

  it("an empty answer", async () => {
    api.searchAll.mockResolvedValue([]);
    render(Home, { index: INDEX as never, kind: "search", query: "zzzz", onopen: vi.fn() });
    expect((await screen.findByTestId("feed-empty")).textContent).toBe("No episode matches.");
  });

  it("highlight splits on the words, case-insensitively, and survives odd characters", () => {
    expect(highlight("The Reddit spiral", "reddit")).toEqual([{ text: "The ", hit: false }, { text: "Reddit", hit: true }, { text: " spiral", hit: false }]);
    expect(highlight("a (b) c", "(b")).toEqual([{ text: "a ", hit: false }, { text: "(b", hit: true }, { text: ") c", hit: false }]);
    expect(highlight("x", "")).toEqual([{ text: "x", hit: false }]);
  });
});

describe("0.17 a month / a year ago today", () => {
  beforeEach(() => Object.values(api).forEach((f) => f.mockReset?.()));

  it("cards on Home when such days exist, each opens its episode", async () => {
    api.onThisDay.mockResolvedValue({ date: "", episodes: [], stars: { episode: false, acts: [] } });
    api.agoToday.mockResolvedValue([
      { date: "2026-10-28", episode_no: 1, title: "A month", dek: "", voice: "roast", kind: "month", n: 1 },
      { date: "2024-11-28", episode_no: 1, title: "Long ago", dek: "dek", voice: "roast", kind: "year", n: 2 },
    ]);
    const onopen = vi.fn();
    render(Home, { index: INDEX as never, kind: "home", onopen });
    const cards = await screen.findByTestId("ago-today");
    expect(cards.textContent).toContain("A month ago today");
    expect(cards.textContent).toContain("2 years ago today");
    await fireEvent.click(cards.querySelector('[data-ago="year"]')!);
    expect(onopen).toHaveBeenCalledWith("2024-11-28");
  });

  it("nothing when there is no such day", async () => {
    api.onThisDay.mockResolvedValue({ date: "", episodes: [], stars: { episode: false, acts: [] } });
    api.agoToday.mockResolvedValue([]);
    render(Home, { index: INDEX as never, kind: "home", onopen: vi.fn() });
    await waitFor(() => expect(api.agoToday).toHaveBeenCalled());
    expect(screen.queryByTestId("ago-today")).toBeNull();
  });
});

describe("0.17 autostart is asked once", () => {
  beforeEach(() => Object.values(api).forEach((f) => f.mockReset?.()));
  const cfg = { exists: true, values: { app: { autostart: true, morning_time: "08:30", autostart_asked: false } } };

  it("nothing shown unless the shell asks", async () => {
    render(AutostartAsk, { show: false });
    expect(screen.queryByTestId("autostart-ask")).toBeNull();
  });

  it("No turns it off and is remembered", async () => {
    api.configShow.mockResolvedValue(cfg);
    api.configSave.mockResolvedValue({ ok: true, errors: {} });
    render(AutostartAsk, { show: true });
    await fireEvent.click(await screen.findByRole("button", { name: "No, thanks" }));
    await waitFor(() => expect(api.configSave).toHaveBeenCalled());
    expect(api.configSave.mock.calls[0][0].app).toMatchObject({ autostart: false, autostart_asked: true });
    expect(api.applyAppSettings).toHaveBeenCalled();
    await waitFor(() => expect(screen.queryByTestId("autostart-ask")).toBeNull());
  });

  it("Yes keeps it on", async () => {
    api.configShow.mockResolvedValue(cfg);
    api.configSave.mockResolvedValue({ ok: true, errors: {} });
    render(AutostartAsk, { show: true });
    await fireEvent.click(await screen.findByRole("button", { name: "Yes, start it" }));
    await waitFor(() => expect(api.configSave).toHaveBeenCalled());
    expect(api.configSave.mock.calls[0][0].app).toMatchObject({ autostart: true, autostart_asked: true });
  });
});
