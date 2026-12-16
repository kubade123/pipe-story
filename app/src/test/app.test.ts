import { render, screen } from "@testing-library/svelte";
import { describe, expect, it, vi } from "vitest";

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
  llmCheck: vi.fn(),
  llmModels: vi.fn(),
  cloudPreview: vi.fn(),
  cloudApprove: vi.fn(),
  secretSet: vi.fn(),
  secretDelete: vi.fn(),
  configReset: vi.fn(),
  openDataFolder: vi.fn(),
  onAppEvent: vi.fn(),
  pauseTracking: vi.fn(),
  resumeTracking: vi.fn(),
  morningCheck: vi.fn(),
  buildStatus: vi.fn(async () => null),
  heavy: vi.fn(async () => ({ paused_all: false, settings: { when: "idle_or_ac", idle_minutes: 5 }, jobs: [], blocked: "" })),
  applyAppSettings: vi.fn(),
  dataFolderState: vi.fn(async () => ({ missing: false, path: "", default_path: "C:\\PipeStory" })),
  dataFolderUse: vi.fn(),
  dataFolderUseDefault: vi.fn(),
  pickFolder: vi.fn(),
}));
vi.mock("../lib/api", () => api);
vi.mock("../lib/relay", () => ({ onRelayCycle: vi.fn(async () => () => {}) }));

import App from "../App.svelte";

describe("first run", () => {
  it("opens the wizard with its choices and no section tabs", async () => {
    api.configShow.mockResolvedValue({
      exists: false, ok: true, error: null, warnings: [], path: "p", data_home: "d", stories_dir_effective: "s",
      values: { llm: { provider: "ollama", base_url: "http://localhost:11434", model: "llama3.1:8b" }, profile: {}, narrator: { default_voice: "roast" } },
      provider_defaults: {}, api_key_stored: {}, cloud: { is_cloud: false, approved: false },
    });
    api.collector.mockReturnValue(new Promise(() => {}));
    api.listEpisodes.mockResolvedValue([]);
    api.initialDate.mockResolvedValue(null);
    api.onAppEvent.mockResolvedValue(() => {});
    render(App);
    expect(await screen.findByRole("region", { name: "First-time setup" })).toBeTruthy();
    expect(screen.getAllByRole("radio")).toHaveLength(4);
    expect(screen.queryByRole("navigation", { name: "Sections" })).toBeNull();
    expect(api.configShow).toHaveBeenCalledTimes(1);
  });
});

describe("data folder missing", () => {
  it("shows the clear screen, never the first-run wizard", async () => {
    api.dataFolderState.mockResolvedValueOnce({ missing: true, path: "D:\\PipeStory", default_path: "C:\\PipeStory" });
    api.configShow.mockClear();
    render(App);
    const box = await screen.findByTestId("missing-folder");
    expect(box.textContent).toContain("Data folder not found (drive unplugged?)");
    expect(box.textContent).toContain("D:\\PipeStory");
    expect(screen.getByRole("button", { name: "Retry" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Choose folder…" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Use default folder" })).toBeTruthy();
    expect(screen.queryByRole("region", { name: "First-time setup" })).toBeNull();
    expect(api.configShow).not.toHaveBeenCalled(); // nothing else is read from the missing folder
  });
});
