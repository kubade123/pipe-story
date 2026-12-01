// 0.15 music: Settings › Music (every choice the owner's, saved to [music]) and the
// episode's "Today's soundtrack" block with the songs of each act.
import { fireEvent, render, screen, waitFor, within } from "@testing-library/svelte";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ConfigShow } from "../lib/settings-types";
import type { Episode } from "../lib/types";
import fixture from "./fixture-episode.json";

const api = vi.hoisted(() => ({
  soulList: vi.fn(async () => ({ souls: [], folder: "souls" })),
  configShow: vi.fn(),
  configSave: vi.fn(),
  configReset: vi.fn(),
  openDataFolder: vi.fn(),
  pickSources: vi.fn(),
  onAppEvent: vi.fn(async () => () => {}),
  llmModels: vi.fn(),
  llmCheck: vi.fn(),
  onThisDay: vi.fn(async () => []),
  getStars: vi.fn(async () => ({ episode: false, acts: [] })),
  listNotes: vi.fn(async () => []),
}));
vi.mock("../lib/api", () => api);

import EpisodeView from "../lib/Episode.svelte";
import Settings from "../lib/Settings.svelte";

const show = (music?: Record<string, unknown>): ConfigShow => ({
  path: "pipestory.toml", exists: true, data_home: "PipeStory", ok: true, error: null, warnings: [],
  values: {
    timezone: "system", day_start: "04:00", passive_apps: [], passive_title_patterns: [], denylist_apps: [], denylist_domains: [],
    denylist_title_patterns: [], work_allowlist_domains: [], internal_hostnames: [], stories_dir: "",
    profile: { name: "", role: "data engineer", city: "", weekly_goal: "", inside_jokes: [], avoid_topics: [] },
    llm: { provider: "none" }, narrator: { default_voice: "roast" }, app: { autostart: true, morning_time: "08:30" },
    ...(music ? { music } : {}),
  } as ConfigShow["values"],
  provider_defaults: {}, stories_dir_effective: "stories", api_key_stored: {}, cloud: { is_cloud: false, approved: false },
});

beforeEach(() => {
  Object.values(api).forEach((f) => f.mockReset());
  api.soulList.mockResolvedValue({ souls: [], folder: "souls" });
  api.onAppEvent.mockResolvedValue(() => {});
  api.onThisDay.mockResolvedValue([]);
  api.getStars.mockResolvedValue({ episode: false, acts: [] });
  api.listNotes.mockResolvedValue([]);
  api.pickSources.mockResolvedValue({ apps: { recorded: [], installed: [], phone: [] }, sites: [], busy: false, days: 90 });
});

describe("Settings › Music", () => {
  it("defaults for an older settings file, and every choice is saved", async () => {
    api.configShow.mockResolvedValue(show());
    api.configSave.mockResolvedValue({ ok: true, errors: {} });
    render(Settings);
    await fireEvent.click(await screen.findByRole("tab", { name: "Music" }));
    const pc = screen.getByLabelText("Music on this PC") as HTMLInputElement;
    const phone = screen.getByLabelText("Music on your phone") as HTMLInputElement;
    expect([pc.checked, phone.checked]).toEqual([true, false]);
    expect((screen.getByLabelText("What counts") as HTMLSelectElement).value).toBe("music");
    expect((screen.getByLabelText("How it shows") as HTMLSelectElement).value).toBe("story");
    expect(screen.queryByTestId("music-phone-steps")).toBeNull();
    await fireEvent.click(phone);
    expect(screen.getByTestId("music-phone-steps").textContent).toContain("notification access");
    await fireEvent.change(screen.getByLabelText("How it shows"), { target: { value: "list" } });
    await fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
    await waitFor(() => expect(api.configSave).toHaveBeenCalled());
    const sent = api.configSave.mock.calls.at(-1)![0].music;
    expect(sent).toEqual({ pc: true, phone: true, counts: "music", show: "list", always_channels: [], never_channels: [] });
  });
});

describe("Today's soundtrack", () => {
  const ep = structuredClone(fixture) as unknown as Episode;
  const beat = ep.acts[0].beat_id;
  ep.soundtrack = {
    show: "story", listened: "14m", top_artists: ["Tulus", "Mahalini"],
    tracks: [
      { title: "Hati-Hati di Jalan", artist: "Tulus", app: "Spotify", device: "pc", start: "08:05", end: "08:11", minutes: 6, beat_id: beat, kind: "music" },
      { title: "Sial", artist: "Mahalini", app: "YouTube Music", device: "phone", start: "12:30", end: "12:34", minutes: 4, beat_id: null, kind: "music" },
    ],
  };

  it("lists the songs and names the ones of each act", () => {
    const { container } = render(EpisodeView, { episode: ep });
    const block = screen.getByTestId("soundtrack");
    expect(within(block).getAllByTestId("track").map((r) => r.textContent?.replace(/\s+/g, " ").trim())).toEqual([
      "08:05 S Hati-Hati di JalanTulus Spotify",
      "12:30 Y SialMahalini YouTube Musicphone",
    ]);
    expect(block.textContent).toContain("14m of music");
    expect(block.textContent).toContain("Most played: Tulus, Mahalini");
    const acts = container.querySelectorAll(".chapter");
    expect(acts[0].querySelector('[data-testid="act-songs"]')?.textContent).toContain("Playing: “Hati-Hati di Jalan” · Tulus");
    expect(container.querySelectorAll('[data-testid="act-songs"]').length).toBe(1);
  });

  it("is absent without a soundtrack", () => {
    render(EpisodeView, { episode: fixture as unknown as Episode });
    expect(screen.queryByTestId("soundtrack")).toBeNull();
  });
});
