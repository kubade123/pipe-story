import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { beforeEach, describe, expect, it, vi } from "vitest";
import fixture from "./fixture-episode.json";

const api = vi.hoisted(() => ({
  soulList: vi.fn(async () => ({ souls: [], folder: "souls" })),
  setNativeLanguage: vi.fn(async () => {}),
  configShow: vi.fn(),
  configSave: vi.fn(),
  collector: vi.fn(),
  listEpisodes: vi.fn(),
  getEpisode: vi.fn(),
  initialDate: vi.fn(),
  regenerate: vi.fn(),
  health: vi.fn(),
  runJob: vi.fn(),
  onAppEvent: vi.fn(),
  pauseTracking: vi.fn(),
  resumeTracking: vi.fn(),
  morningCheck: vi.fn(),
  applyAppSettings: vi.fn(),
  openDataFolder: vi.fn(),
  searchAll: vi.fn(),
  notesList: vi.fn(),
  notesListDays: vi.fn(),
  myPhotos: vi.fn(),
}));
vi.mock("../lib/api", async (orig) => ({ ...(await orig<typeof import("../lib/api")>()), ...api }));
vi.mock("../lib/modes/api", () => ({ modeShow: vi.fn(async () => null), modeRegenerate: vi.fn() }));

import App from "../App.svelte";

const idx = (date: string, no: number, title: string) => ({
  story_date: date, episode_no: no, title, dek: "", date_label: date, voice: "roast", validation_status: "ok", markdown_path: "", file: `${date}.json`,
});
const EPISODES = [idx("2026-12-10", 3, "Friday deploy"), idx("2026-12-09", 2, "The quiet merge"), idx("2026-12-08", 1, "Pilot")];

beforeEach(() => {
  Object.values(api).forEach((f) => f.mockReset());
  localStorage.clear();
  sessionStorage.clear();
  api.soulList.mockResolvedValue({ souls: [], folder: "souls" });
  api.configShow.mockResolvedValue({
    exists: true, ok: true, error: null, warnings: [], path: "p", data_home: "d", stories_dir_effective: "s",
    values: {
      timezone: "system", day_start: "04:00", passive_apps: [], passive_title_patterns: [], denylist_apps: [], denylist_domains: [], denylist_title_patterns: [],
      work_allowlist_domains: [], internal_hostnames: [], stories_dir: "",
      profile: { name: "Budi", role: "data engineer", city: "", weekly_goal: "", inside_jokes: [], avoid_topics: [] },
      llm: { provider: "ollama", base_url: "http://localhost:11434", model: "llama3.1:8b", allow_cloud: false },
      narrator: { default_voice: "roast" }, app: { autostart: true, morning_time: "08:30", autostart_asked: true }, quicknote: { enabled: true, hotkey: "Alt+J" },
    },
    provider_defaults: { ollama: { base_url: "http://localhost:11434", model: "llama3.1:8b" } }, api_key_stored: {}, cloud: { is_cloud: false, approved: false },
  });
  api.collector.mockResolvedValue({ running: true, paused: false });
  api.listEpisodes.mockResolvedValue(EPISODES);
  api.getEpisode.mockImplementation(async (d: string) => ({ ...fixture, story_date: d, episode_id: d }));
  api.initialDate.mockResolvedValue(null);
  api.onAppEvent.mockResolvedValue(() => {});
  api.pauseTracking.mockResolvedValue({});
  api.searchAll.mockResolvedValue([]);
  api.notesList.mockResolvedValue({ date: "2026-12-10", notes: [] });
  api.notesListDays.mockResolvedValue({ date: "2026-12-10", days: 7, notes: [] });
  api.myPhotos.mockResolvedValue({ photos: [], suggestions: [], max: 12 });
});

const press = (key: string, init: KeyboardEventInit = {}) => fireEvent.keyDown(document.body, { key, ...init });

describe("command palette (Ctrl+K)", () => {
  it("opens, filters, runs an action with Enter and closes with Esc", async () => {
    render(App);
    await screen.findByRole("navigation", { name: "Sections" });
    await press("k", { ctrlKey: true });
    const box = await screen.findByTestId("palette-input");
    expect(document.activeElement).toBe(box);
    await fireEvent.input(box, { target: { value: "pause 15" } });
    await waitFor(() => expect(screen.getAllByTestId("palette-item")).toHaveLength(1));
    await fireEvent.keyDown(box, { key: "Enter" });
    expect(api.pauseTracking).toHaveBeenCalledWith(15);
    await waitFor(() => expect(screen.queryByTestId("palette")).toBeNull());
    await press("k", { ctrlKey: true });
    await screen.findByTestId("palette");
    await fireEvent.keyDown(screen.getByTestId("palette-input"), { key: "Escape" });
    expect(screen.queryByTestId("palette")).toBeNull();
  });

  it("jumps to an episode by title, using the arrow keys", async () => {
    render(App);
    await screen.findByRole("navigation", { name: "Sections" });
    await press("k", { ctrlKey: true });
    const box = await screen.findByTestId("palette-input");
    await fireEvent.input(box, { target: { value: "quiet" } });
    await waitFor(() => expect(screen.getAllByTestId("palette-item")[0].textContent).toContain("The quiet merge"));
    await fireEvent.keyDown(box, { key: "ArrowDown" });
    await fireEvent.keyDown(box, { key: "ArrowUp" });
    await fireEvent.keyDown(box, { key: "Enter" });
    await waitFor(() => expect(api.getEpisode).toHaveBeenCalledWith("2026-12-09"));
  });

  it("opens a Settings section from the palette", async () => {
    render(App);
    await screen.findByRole("navigation", { name: "Sections" });
    await press("k", { ctrlKey: true });
    await fireEvent.input(await screen.findByTestId("palette-input"), { target: { value: "settings storage" } });
    await waitFor(() => expect(screen.getAllByTestId("palette-item")[0].textContent).toContain("Settings: Storage"));
    await fireEvent.keyDown(screen.getByTestId("palette-input"), { key: "Enter" });
    await waitFor(() => expect(localStorage.getItem("pipestory.settingsTab")).toBe("storage"));
  }, 30000);

  it("the top bar button opens it too", async () => {
    render(App);
    await fireEvent.click(await screen.findByRole("button", { name: "Commands (Ctrl+K)" }));
    expect(await screen.findByTestId("palette")).toBeTruthy();
  });
});

describe("episode keys, help and memory", () => {
  it("Left/Right move between episodes, Esc goes back, and typing keeps its keys", async () => {
    render(App);
    await screen.findByRole("navigation", { name: "Sections" });
    await fireEvent.click((await screen.findAllByText(/The quiet merge/))[0]);
    await waitFor(() => expect(screen.getByTestId("reader")).toBeTruthy());
    expect(api.getEpisode).toHaveBeenLastCalledWith("2026-12-09");
    await press("ArrowLeft"); // older
    await waitFor(() => expect(api.getEpisode).toHaveBeenLastCalledWith("2026-12-08"));
    await press("ArrowRight");
    await waitFor(() => expect(api.getEpisode).toHaveBeenLastCalledWith("2026-12-09"));
    api.getEpisode.mockClear();
    const input = document.createElement("input");
    document.body.appendChild(input);
    await fireEvent.keyDown(input, { key: "ArrowLeft" });
    await fireEvent.keyDown(input, { key: "Escape" });
    expect(api.getEpisode).not.toHaveBeenCalled();
    expect(screen.queryByTestId("reader")).toBeTruthy();
    input.remove();
    await press("Escape");
    await waitFor(() => expect(screen.queryByTestId("reader")).toBeNull());
  });

  it("? shows the shortcuts, with the quick-note keys from Settings, and Esc closes it", async () => {
    render(App);
    await screen.findByRole("navigation", { name: "Sections" });
    await waitFor(() => expect(api.configShow).toHaveBeenCalled());
    await press("?", { shiftKey: true });
    const help = await screen.findByTestId("shortcuts");
    expect(help.textContent).toContain("Open the command palette");
    expect(help.textContent).toContain("Alt");
    expect(help.textContent).toContain("Quick note from anywhere");
    await fireEvent.keyDown(help, { key: "Escape" });
    expect(screen.queryByTestId("shortcuts")).toBeNull();
  });

  it("remembers the mode tab and the Settings section", async () => {
    localStorage.setItem("pipestory.mode", "data");
    localStorage.setItem("pipestory.settingsTab", "music");
    render(App);
    await screen.findByRole("navigation", { name: "Sections" });
    await fireEvent.click((await screen.findAllByText(/The quiet merge/))[0]);
    const tab = await screen.findByTestId("mode-tab-data");
    expect(tab.getAttribute("aria-selected")).toBe("true");
    await fireEvent.click(screen.getByTestId("mode-tab-story"));
    expect(localStorage.getItem("pipestory.mode")).toBe("story");
    await fireEvent.click(document.querySelector('[data-nav="settings"]')!);
    await waitFor(() => expect(document.querySelector('[data-tab="music"]:not([hidden])')).toBeTruthy());
  });
});
