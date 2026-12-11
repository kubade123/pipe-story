import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({
  soulList: vi.fn(async () => ({ souls: [], folder: "souls" })),
  setNativeLanguage: vi.fn(async () => {}),
  configShow: vi.fn(),
  configSave: vi.fn(),
  notesList: vi.fn(),
  notesAddText: vi.fn(),
  notesAddVoice: vi.fn(),
  notesProcess: vi.fn(),
  writeNoteAudio: vi.fn(),
  voiceStatus: vi.fn(),
  voiceSetup: vi.fn(),
}));
vi.mock("../lib/api", async (orig) => ({ ...(await orig<typeof import("../lib/api")>()), ...api }));
const close = vi.hoisted(() => vi.fn(async () => {}));
vi.mock("../lib/quickNoteStore.svelte", async (orig) => ({ ...(await orig<typeof import("../lib/quickNoteStore.svelte")>()), closeQuickNote: close }));

import QuickNote from "../lib/QuickNote.svelte";
import Settings from "../lib/Settings.svelte";

beforeEach(() => {
  Object.values(api).forEach((f) => f.mockReset());
  close.mockClear();
  api.soulList.mockResolvedValue({ souls: [], folder: "souls" });
  api.notesList.mockResolvedValue({ date: "2026-12-10", notes: [] });
  api.notesAddText.mockResolvedValue({ ok: true, note_id: "n1" });
  api.voiceStatus.mockResolvedValue({ ready: true, model: "small", model_label: "small", download_mb: 0, models: {}, installed_models: ["small"] });
});

describe("quick note window", () => {
  it("offers to download the speech model when none is installed", async () => {
    api.voiceStatus.mockResolvedValue({ ready: false, model: "small", model_label: "small", download_mb: 488, models: {}, installed_models: [] });
    api.voiceSetup.mockResolvedValue({ ready: true });
    render(QuickNote);
    const btn = await screen.findByTestId("quicknote-download-model");
    expect(btn.textContent).toContain("488");
    await fireEvent.click(btn);
    await waitFor(() => expect(api.voiceSetup).toHaveBeenCalledWith("small", expect.any(Function)));
    await waitFor(() => expect(screen.queryByTestId("quicknote-need-model")).toBeNull());
  });

  it("saves a typed note for the current story day with Ctrl+Enter, then closes", async () => {
    render(QuickNote);
    const box = await screen.findByTestId("quicknote-text");
    await waitFor(() => expect(screen.getByText(/Story day 2026-12-10/)).toBeTruthy());
    expect((screen.getByTestId("quicknote-save") as HTMLButtonElement).disabled).toBe(true); // nothing typed
    await fireEvent.input(box, { target: { value: "  Shipped the thing  " } });
    await fireEvent.keyDown(box, { key: "Enter", ctrlKey: true });
    await waitFor(() => expect(api.notesAddText).toHaveBeenCalledWith("2026-12-10", "Shipped the thing"));
    await waitFor(() => expect(close).toHaveBeenCalled(), { timeout: 3000 });
  });

  it("shows the error and keeps the text when saving fails", async () => {
    api.notesAddText.mockResolvedValue({ ok: false, message: "disk full" });
    render(QuickNote);
    const box = await screen.findByTestId("quicknote-text");
    await waitFor(() => expect((screen.getByTestId("quicknote-save") as HTMLButtonElement).disabled).toBe(true));
    await fireEvent.input(box, { target: { value: "hello" } });
    await fireEvent.click(await waitFor(() => { const b = screen.getByTestId("quicknote-save") as HTMLButtonElement; expect(b.disabled).toBe(false); return b; }));
    expect((await screen.findByRole("alert")).textContent).toContain("disk full");
    expect((box as HTMLTextAreaElement).value).toBe("hello");
    expect(close).not.toHaveBeenCalled();
  });

  it("Esc closes without saving", async () => {
    render(QuickNote);
    await fireEvent.keyDown(await screen.findByTestId("quicknote-text"), { key: "Escape" });
    expect(close).toHaveBeenCalled();
    expect(api.notesAddText).not.toHaveBeenCalled();
  });
});

const base = {
  exists: true, ok: true, error: null, warnings: [], path: "p", data_home: "d", stories_dir_effective: "s",
  values: {
    timezone: "system", day_start: "04:00", passive_apps: [], passive_title_patterns: [], denylist_apps: [], denylist_domains: [], denylist_title_patterns: [],
    work_allowlist_domains: [], internal_hostnames: [], stories_dir: "",
    profile: { name: "Budi", role: "data engineer", city: "", weekly_goal: "", inside_jokes: [], avoid_topics: [] },
    llm: { provider: "ollama", base_url: "http://localhost:11434", model: "llama3.1:8b", allow_cloud: false },
    narrator: { default_voice: "roast" }, app: { autostart: true, morning_time: "08:30" },
  },
  provider_defaults: { ollama: { base_url: "http://localhost:11434", model: "llama3.1:8b" } }, api_key_stored: {}, cloud: { is_cloud: false, approved: false },
};

describe("Settings > App: quick note shortcut", () => {
  it("defaults to on with Ctrl+Alt+N; a new key press and the switch are saved", async () => {
    api.configShow.mockResolvedValue(structuredClone(base)); // an older file: no [quicknote]
    api.configSave.mockResolvedValue({ ok: true, errors: {} });
    render(Settings, { tab: "app" });
    const key = (await screen.findByLabelText("Quick note shortcut")) as HTMLButtonElement;
    expect(key.textContent).toBe("Ctrl+Alt+N");
    await fireEvent.click(key);
    expect(key.textContent).toContain("Press the new keys");
    await fireEvent.keyDown(key, { key: "j", code: "KeyJ" }); // no Ctrl or Alt: refused, still waiting
    expect(await screen.findByText(/Use Ctrl, Alt or Win together with a key/)).toBeTruthy();
    await fireEvent.keyDown(key, { key: "Control", code: "ControlLeft", ctrlKey: true }); // only a modifier: waiting
    await fireEvent.keyDown(key, { key: "q", code: "KeyQ", ctrlKey: true, shiftKey: true });
    expect(key.textContent).toBe("Ctrl+Shift+Q");
    await fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
    await waitFor(() => expect(api.configSave).toHaveBeenCalled());
    expect(api.configSave.mock.calls.at(-1)![0].quicknote).toEqual({ enabled: true, hotkey: "Ctrl+Shift+Q" });
    await fireEvent.click(screen.getByLabelText("Quick note from anywhere"));
    expect(screen.queryByLabelText("Quick note shortcut")).toBeNull();
    await fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
    await waitFor(() => expect(api.configSave.mock.calls.at(-1)![0].quicknote).toEqual({ enabled: false, hotkey: "Ctrl+Shift+Q" }));
  }, 30000);

  it("shows why Windows refused a shortcut", async () => {
    api.configShow.mockResolvedValue({ ...structuredClone(base), values: { ...base.values, quicknote: { enabled: true, hotkey: "Alt+J" } } });
    const { quicknote } = await import("../lib/quickNoteStore.svelte");
    quicknote.error = "Alt+J is taken by another program";
    render(Settings, { tab: "app" });
    expect((await screen.findByTestId("quicknote-error")).textContent).toContain("taken by another program");
    quicknote.error = "";
  }, 30000);
});
