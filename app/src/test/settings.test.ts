import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ConfigShow } from "../lib/settings-types";

const base: ConfigShow = {
  path: "C:\\Users\\you\\AppData\\Local\\PipeStory\\pipestory.toml",
  exists: true,
  data_home: "C:\\Users\\you\\AppData\\Local\\PipeStory",
  ok: true,
  error: null,
  warnings: [],
  values: {
    timezone: "system",
    day_start: "04:00",
    passive_apps: [],
    passive_title_patterns: [],
    denylist_apps: ["KeePassXC.exe"],
    denylist_domains: [],
    denylist_title_patterns: [],
    work_allowlist_domains: ["github.com"],
    internal_hostnames: [],
    stories_dir: "",
    profile: { name: "Budi", role: "data engineer", city: "Jakarta", weekly_goal: "", inside_jokes: [], avoid_topics: ["salary"] },
    llm: { provider: "ollama", base_url: "http://localhost:11434", model: "llama3.1:8b", allow_cloud: false },
    narrator: { default_voice: "roast" },
  },
  provider_defaults: {
    ollama: { base_url: "http://localhost:11434", model: "llama3.1:8b" },
    openai_compatible: { base_url: "https://api.openai.com/v1", model: "gpt-4o-mini" },
    anthropic: { base_url: "https://api.anthropic.com", model: "claude-sonnet-5-5" },
    none: { base_url: "", model: "template" },
  },
  stories_dir_effective: "C:\\Users\\you\\AppData\\Local\\PipeStory\\stories",
  api_key_stored: { openai_compatible: false, anthropic: false },
  cloud: { is_cloud: false, approved: false },
};
base.values.app = { autostart: true, morning_time: "08:30" };

const api = vi.hoisted(() => ({
  soulList: vi.fn(async () => ({ souls: [], folder: "souls" })),
  setNativeLanguage: vi.fn(async () => {}),
  configShow: vi.fn(),
  configSave: vi.fn(),
  configReset: vi.fn(),
  llmCheck: vi.fn(),
  llmModels: vi.fn(),
  cloudPreview: vi.fn(),
  cloudApprove: vi.fn(),
  secretSet: vi.fn(),
  secretDelete: vi.fn(),
  openDataFolder: vi.fn(),
  onAppEvent: vi.fn(),
  pauseTracking: vi.fn(),
  resumeTracking: vi.fn(),
  morningCheck: vi.fn(),
  applyAppSettings: vi.fn(),
  health: vi.fn(),
  collector: vi.fn(),
  listEpisodes: vi.fn(),
  runJob: vi.fn(),
  pickSources: vi.fn(),
  storageInfo: vi.fn(),
  storageMove: vi.fn(),
  storageDeleteOld: vi.fn(),
  pickFolder: vi.fn(),
}));
vi.mock("../lib/api", () => api);

import Health from "../lib/Health.svelte";
import Settings from "../lib/Settings.svelte";
import Wizard from "../lib/Wizard.svelte";

beforeEach(() => {
  Object.values(api).forEach((f) => f.mockReset());
  api.soulList.mockResolvedValue({ souls: [], folder: "souls" });
  api.configShow.mockResolvedValue(structuredClone(base));
  api.llmModels.mockResolvedValue({ ok: true, models: ["llama3.1:8b", "qwen2.5:7b"], message: "2 model(s) pulled in Ollama" });
  api.collector.mockResolvedValue({ running: false, exe: "pipestory-collector.exe", log: "collector.log" });
  api.listEpisodes.mockResolvedValue([{ story_date: "2026-11-27" }]);
  api.onAppEvent.mockResolvedValue(() => {});
  api.storageInfo.mockResolvedValue({ ...storageInfo });
  api.pickSources.mockResolvedValue({ apps: { recorded: [{ key: "chrome.exe", name: "Chrome", week_sec: 7800, total_sec: 9000 }], installed: [], phone: [] }, sites: [], busy: false, days: 90 });
});

const storageInfo = {
  home: "C:\\Users\\you\\AppData\\Local\\PipeStory", default_home: "C:\\Users\\you\\AppData\\Local\\PipeStory", fixed_by_env: false, previous: "",
  usage: { raw: 412_000_000, audio: 96_500_000, shots_chosen: 58_200_000, shots_unchosen: 231_000_000, total: 1_030_000_000 }, free: 182_000_000_000,
  retention: { raw_days: 30, audio_days: 30, unchosen_days: 0, chosen_days: 0 },
};

describe("Settings > Storage", () => {
  it("shows the folder, the retention numbers and the space each uses; saves a changed number", async () => {
    api.configSave.mockResolvedValue({ ok: true, errors: {} });
    render(Settings, { tab: "storage" });
    expect(((await screen.findByTestId("storage-home")) as HTMLInputElement).value).toContain("PipeStory");
    await waitFor(() => expect(screen.getByTestId("storage-keep").textContent).toContain("412 MB used"));
    expect(screen.getByTestId("storage-folder").textContent).toContain("1.0 GB used · 182.0 GB free");
    expect((document.getElementById("st-raw") as HTMLInputElement).value).toBe("30");
    expect((document.getElementById("v-keep") as HTMLInputElement).value).toBe("30");
    expect((document.getElementById("st-un") as HTMLInputElement).value).toBe("0");
    expect((document.getElementById("st-ch") as HTMLInputElement).value).toBe("0");
    await fireEvent.input(document.getElementById("st-ch")!, { target: { value: "90" } });
    await fireEvent.change(document.getElementById("st-ch")!);
    await waitFor(() => expect(api.configSave).toHaveBeenCalled());
    expect(api.configSave.mock.calls[0][0].screenshots.keep_chosen_days).toBe(90);
  });

  it("moves the folder, then offers to delete the old one", async () => {
    api.storageMove.mockResolvedValue({ ok: true, home: "D:\\PipeStory" });
    render(Settings, { tab: "storage" });
    await screen.findByTestId("storage-home");
    await fireEvent.click(screen.getByRole("button", { name: "Move data folder…" }));
    await fireEvent.input(document.getElementById("st-target")!, { target: { value: "D:\\PipeStory" } });
    api.storageInfo.mockResolvedValue({ ...storageInfo, home: "D:\\PipeStory", previous: storageInfo.home });
    await fireEvent.click(screen.getByRole("button", { name: "Move" }));
    await waitFor(() => expect(api.storageMove).toHaveBeenCalledWith("D:\\PipeStory"));
    expect((await screen.findByTestId("storage-note")).textContent).toContain("Moved to D:\\PipeStory");
    expect((screen.getByTestId("storage-home") as HTMLInputElement).value).toBe("D:\\PipeStory");
    api.storageDeleteOld.mockResolvedValue({ ok: true });
    api.storageInfo.mockResolvedValue({ ...storageInfo, home: "D:\\PipeStory", previous: "" });
    const del = screen.getByRole("button", { name: "Delete old folder" });
    await fireEvent.click(del);
    expect(api.storageDeleteOld).not.toHaveBeenCalled(); // asks first
    await fireEvent.click(screen.getByRole("button", { name: "Yes, delete it" }));
    await waitFor(() => expect(api.storageDeleteOld).toHaveBeenCalled());
    await waitFor(() => expect(screen.queryByTestId("storage-old")).toBeNull());
  });

  it("says so when it reused an unfinished copy of an earlier try", async () => {
    api.storageMove.mockResolvedValue({ ok: true, home: "D:\\PipeStory", reused_incomplete: true });
    render(Settings, { tab: "storage" });
    await screen.findByTestId("storage-home");
    await fireEvent.click(screen.getByRole("button", { name: "Move data folder…" }));
    await fireEvent.input(document.getElementById("st-target")!, { target: { value: "D:\\PipeStory" } });
    await fireEvent.click(screen.getByRole("button", { name: "Move" }));
    expect((await screen.findByTestId("storage-note")).textContent).toContain("unfinished copy");
  });

  it("says why a folder was refused and keeps the old one", async () => {
    api.storageMove.mockResolvedValue({ ok: false, error: "That folder is not empty. Choose an empty or new folder." });
    render(Settings, { tab: "storage" });
    await screen.findByTestId("storage-home");
    await fireEvent.click(screen.getByRole("button", { name: "Move data folder…" }));
    await fireEvent.input(document.getElementById("st-target")!, { target: { value: "D:\\Docs" } });
    await fireEvent.click(screen.getByRole("button", { name: "Move" }));
    expect((await screen.findByTestId("storage-error")).textContent).toContain("Not moved: That folder is not empty");
    expect(screen.queryByTestId("storage-old")).toBeNull();
  });

  it("cannot move a folder that PIPESTORY_HOME sets", async () => {
    api.storageInfo.mockResolvedValue({ ...storageInfo, fixed_by_env: true });
    render(Settings, { tab: "storage" });
    expect(await screen.findByTestId("storage-env")).toBeTruthy();
    expect((screen.getByRole("button", { name: "Move data folder…" }) as HTMLButtonElement).disabled).toBe(true);
  });
});

describe("Settings", () => {
  it("shows the current values and saves them", async () => {
    api.configSave.mockResolvedValue({ ok: true, errors: {} });
    render(Settings);
    const name = (await screen.findByLabelText("Name")) as HTMLInputElement;
    expect(name.value).toBe("Budi");
    expect((screen.getByLabelText(/never mention/) as HTMLTextAreaElement).value).toBe("salary");
    expect((screen.getByLabelText("Your data and settings") as HTMLInputElement).value).toContain("PipeStory");
    await fireEvent.input(name, { target: { value: "Budi S" } });
    await fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
    await waitFor(() => expect(api.configSave).toHaveBeenCalled());
    expect(api.configSave.mock.calls[0][0].profile.name).toBe("Budi S");
    expect(await screen.findByText("Saved.")).toBeTruthy();
  });

  it("shows field errors next to the field", async () => {
    api.configSave.mockResolvedValue({ ok: false, errors: { "llm.base_url": "Use an address like http://localhost:11434", timezone: "Use \"system\"" } });
    render(Settings);
    await screen.findByLabelText("Name");
    await fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
    expect(await screen.findByText("Use an address like http://localhost:11434")).toBeTruthy();
    // the summary names every field (in page order) and links to it; the inputs are marked invalid
    const summary = await screen.findByTestId("save-errors");
    expect(summary.textContent).toContain("Fix 2 fields (marked in red): Address, Time zone");
    const link = screen.getByRole("button", { name: "Address" });
    await fireEvent.click(link);
    await waitFor(() => expect(document.getElementById("llm-url")?.getAttribute("aria-invalid")).toBe("true"));
    expect(document.getElementById("llm-url")?.getAttribute("aria-describedby")).toContain("err-llm.base_url");
    expect(document.activeElement?.id).toBe("llm-url");
    // what is mandatory for these choices (Ollama) is labelled, with a note at the top
    expect(screen.getByTestId("required-note")).toBeTruthy();
    expect(document.querySelector('[data-required="llm.base_url"]')).toBeTruthy();
    expect(document.querySelector('[data-required="timezone"]')).toBeTruthy();
    expect(document.querySelector('[data-required="profile.name"]')).toBeNull();
  });

  it("names a field hidden in a closed section and opens it", async () => {
    const cloud = structuredClone(base);
    cloud.values.llm = { provider: "openai_compatible", base_url: "http://localhost:20128/v1", model: "x", api_key_env: "BAD NAME" };
    api.configShow.mockResolvedValue(cloud);
    api.configSave.mockResolvedValue({ ok: false, errors: { "llm.api_key_env": "An environment variable name has only letters" } });
    render(Settings);
    await screen.findByLabelText("Name");
    const details = document.getElementById("llm-env")!.closest("details")!;
    expect(details.open).toBe(false);
    await fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
    const summary = await screen.findByTestId("save-errors");
    expect(summary.textContent).toContain("Environment variable name");
    await waitFor(() => expect(details.open).toBe(true)); // the first problem is revealed at once
    expect(document.getElementById("llm-env")?.getAttribute("aria-invalid")).toBe("true");
  });

  it("summarize() maps errors to fields, sections and visibility", async () => {
    const { summarize, isRequired, isShown } = await import("../lib/settings/validation");
    const v = structuredClone(base.values);
    const p = summarize({ "llm.effort": "x", timezone: "y", _file: "z" }, v);
    expect(p.map((x) => [x.field, x.section, x.input])).toEqual([["llm.effort", "storyteller", null], ["timezone", "day", "d-tz"], ["_file", "file", null]]);
    expect(isShown("llm.effort", v)).toBe(false);
    expect(isRequired("llm.model", v)).toBe(true);
    v.llm.provider = "none";
    expect(isRequired("llm.model", v)).toBe(false);
  });

  it("offers a reset when the file is broken", async () => {
    api.configShow.mockResolvedValueOnce({ ...structuredClone(base), ok: false, error: "pipestory.toml has a mistake at line 1, column 1" });
    api.configReset.mockResolvedValue({ ok: true, backup: "pipestory.toml.broken-1" });
    render(Settings);
    expect(await screen.findByText(/line 1, column 1/)).toBeTruthy();
    await fireEvent.click(screen.getByRole("button", { name: "Reset to defaults (keep a backup)" }));
    await waitFor(() => expect(api.configReset).toHaveBeenCalled());
    expect(await screen.findByText(/pipestory.toml.broken-1/)).toBeTruthy();
  });

  it("storyteller: 9router defaults, model list, cloud approval and test connection", async () => {
    api.llmCheck.mockResolvedValue({ ok: false, code: 3, message: "needs allow_cloud" });
    api.cloudPreview.mockResolvedValue({ provider: "openai_compatible", base_url: "", is_cloud: true, approved: false, date: "2026-11-27", payload: { request: { model: "m" } }, message: "" });
    api.cloudApprove.mockResolvedValue({ ok: true });
    render(Settings);
    await screen.findByLabelText("Name");
    await fireEvent.click(screen.getByRole("tab", { name: "AI" }));
    await fireEvent.click(screen.getByLabelText(/9router \/ OpenAI-compatible/));
    expect((screen.getByLabelText(/^Address/) as HTMLInputElement).value).toBe("http://localhost:20128/v1");
    await waitFor(() => expect(api.llmModels).toHaveBeenCalled());
    await fireEvent.click(screen.getByRole("button", { name: "Test connection" }));
    expect(await screen.findByText(/needs allow_cloud/)).toBeTruthy();
    await fireEvent.click(screen.getByLabelText(/Allow sending/));
    await fireEvent.click(screen.getByRole("button", { name: "Show what would be sent" }));
    expect(await screen.findByLabelText("Exact data that would be sent")).toBeTruthy();
    await fireEvent.click(screen.getByRole("button", { name: /I approve/ }));
    expect(await screen.findByText("Approved for this service.")).toBeTruthy();
  });

  it("stores an API key through the Credential Manager command, not the form", async () => {
    api.secretSet.mockResolvedValue({ ok: true });
    api.configSave.mockResolvedValue({ ok: true, errors: {} });
    render(Settings);
    await screen.findByLabelText("Name");
    await fireEvent.click(screen.getByRole("tab", { name: "AI" }));
    await fireEvent.click(screen.getByLabelText(/Claude \(Anthropic API\)/));
    const model = screen.getByLabelText("Model") as HTMLSelectElement;
    expect(model.value).toBe("claude-haiku-5-5");
    expect([...model.options].map((o) => o.value)).toEqual(["claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"]);
    expect(screen.getByText(/about \$0.003 per episode/)).toBeTruthy();
    expect((screen.getByLabelText("Effort") as HTMLSelectElement).value).toBe("medium");
    await fireEvent.input(screen.getByLabelText("API key"), { target: { value: "sk-ant-not-real" } });
    await fireEvent.click(screen.getByRole("button", { name: "Save key" }));
    await waitFor(() => expect(api.secretSet).toHaveBeenCalledWith("anthropic", "sk-ant-not-real"));
    await fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
    await waitFor(() => expect(api.configSave).toHaveBeenCalled());
    expect(JSON.stringify(api.configSave.mock.calls[0][0])).not.toContain("sk-ant");
    expect(api.configSave.mock.calls[0][0].llm).toMatchObject({ provider: "anthropic", anthropic: { model: "claude-haiku-5-5", effort: "medium" } });
  });
});

describe("Settings › AI, one provider at a time (0.10.1, owner's bug)", () => {
  const withLlm = (llm: Record<string, unknown>) => {
    const c = structuredClone(base);
    c.values.llm = llm as never;
    api.configShow.mockResolvedValue(c);
  };
  const openAi = async () => {
    render(Settings);
    await screen.findByLabelText("Name");
    await fireEvent.click(screen.getByRole("tab", { name: "AI" }));
  };

  it("Claude shows no address, also for a 0.10.0 file with Ollama's address left in it", async () => {
    withLlm({ provider: "anthropic", base_url: "http://localhost:11434", model: "claude-haiku-5-5", allow_cloud: true });
    api.configSave.mockResolvedValue({ ok: true, errors: {} });
    await openAi();
    const ep = screen.getByTestId("claude-endpoint") as HTMLDetailsElement;
    expect(ep.open).toBe(false);
    expect((document.getElementById("llm-url") as HTMLInputElement).value).toBe("");
    expect(document.body.textContent).not.toContain("localhost:11434");
    await fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
    await waitFor(() => expect(api.configSave).toHaveBeenCalled());
    const llm = api.configSave.mock.calls[0][0].llm;
    expect(llm.base_url).toBeUndefined();
    expect(llm.anthropic.base_url).toBe("");
    expect(llm.ollama.base_url).toBe("http://localhost:11434"); // Ollama's own, kept for Ollama
  });

  it("switching providers keeps each one's address and model", async () => {
    withLlm({ provider: "ollama", allow_cloud: false, ollama: { base_url: "http://192.168.1.5:11434", model: "qwen2.5:7b" }, anthropic: { model: "claude-opus-5-5" } });
    api.configSave.mockResolvedValue({ ok: true, errors: {} });
    await openAi();
    expect((document.getElementById("llm-url") as HTMLInputElement).value).toBe("http://192.168.1.5:11434");
    expect((screen.getByLabelText(/^Model/) as HTMLInputElement).value).toBe("qwen2.5:7b");
    await fireEvent.click(screen.getByLabelText(/Claude \(Anthropic API\)/));
    expect((screen.getByLabelText("Model") as HTMLSelectElement).value).toBe("claude-opus-5-5");
    expect((document.getElementById("llm-url") as HTMLInputElement).value).toBe("");
    expect(document.querySelector('[data-required="llm.base_url"]')).toBeNull(); // no Ollama address demanded
    await fireEvent.click(screen.getByLabelText(/9router/));
    expect((document.getElementById("llm-url") as HTMLInputElement).value).toBe("http://localhost:20128/v1");
    await fireEvent.click(screen.getByLabelText(/^Ollama/));
    expect((document.getElementById("llm-url") as HTMLInputElement).value).toBe("http://192.168.1.5:11434");
    await fireEvent.input(document.getElementById("llm-url")!, { target: { value: "http://10.0.0.2:11434" } });
    await fireEvent.click(screen.getByLabelText(/Claude \(Anthropic API\)/));
    await fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
    await waitFor(() => expect(api.configSave).toHaveBeenCalled());
    const llm = api.configSave.mock.calls.at(-1)![0].llm;
    expect(llm).toMatchObject({ provider: "anthropic", ollama: { base_url: "http://10.0.0.2:11434", model: "qwen2.5:7b" }, anthropic: { model: "claude-opus-5-5", base_url: "" } });
  });

  it("No LLM shows neither address nor model", async () => {
    withLlm({ provider: "none", base_url: "http://localhost:11434" });
    await openAi();
    expect(document.getElementById("llm-url")).toBeNull();
    expect(document.getElementById("llm-model")).toBeNull();
  });
});

describe("Settings 0.9: tabs, autosave, search, jump to a field", () => {
  it("saves a change by itself and says Saved.", async () => {
    api.configSave.mockResolvedValue({ ok: true, errors: {} });
    render(Settings);
    const city = (await screen.findByLabelText("City")) as HTMLInputElement;
    await fireEvent.input(city, { target: { value: "Bandung" } });
    await fireEvent.change(city);
    await waitFor(() => expect(api.configSave).toHaveBeenCalled(), { timeout: 2000 });
    expect(api.configSave.mock.calls.at(-1)![0].profile.city).toBe("Bandung");
    expect(await screen.findByText("Saved.")).toBeTruthy();
  });

  it("names a failing field with its tab and jumps there", async () => {
    api.configSave.mockResolvedValue({ ok: false, errors: { timezone: "Use \"system\"", denylist_domains: "not a domain" } });
    render(Settings);
    await screen.findByLabelText("Name");
    expect(screen.getByRole("tab", { name: "Profile" }).getAttribute("aria-selected")).toBe("true");
    await fireEvent.change(screen.getByLabelText("City"));
    const summary = await screen.findByTestId("save-errors", {}, { timeout: 2000 });
    expect(summary.textContent).toContain("Capture › Time zone");
    expect(summary.textContent).toContain("Privacy › Websites to ignore");
    // autosave does not move you; the tabs show how many problems each has
    expect(screen.getByRole("tab", { name: /Profile/ }).getAttribute("aria-selected")).toBe("true");
    expect(screen.getByRole("tab", { name: /Capture/ }).textContent).toContain("1");
    await fireEvent.click(screen.getByRole("button", { name: "Time zone" }));
    await waitFor(() => expect(screen.getByRole("tab", { name: /Capture/ }).getAttribute("aria-selected")).toBe("true"));
    expect(document.activeElement?.id).toBe("d-tz");
    // a field inside a sub-page: the link opens the side panel
    const details = document.getElementById("pv-doms")!.closest("details")!;
    expect(details.open).toBe(false);
    await fireEvent.click(screen.getByRole("button", { name: "Websites to ignore" }));
    await waitFor(() => expect(details.open).toBe(true));
    expect(screen.getByRole("tab", { name: /Privacy/ }).getAttribute("aria-selected")).toBe("true");
    expect(document.getElementById("pv-doms")?.getAttribute("aria-invalid")).toBe("true");
  });

  it("Save now pressed during an autosave still jumps to the problem", async () => {
    let release: (v: unknown) => void = () => {};
    api.configSave.mockImplementationOnce(() => new Promise((r) => (release = r)));
    api.configSave.mockResolvedValue({ ok: false, errors: { timezone: "Use \"system\"" } });
    render(Settings);
    await screen.findByLabelText("Name");
    await fireEvent.change(screen.getByLabelText("City"));
    await waitFor(() => expect(api.configSave).toHaveBeenCalledTimes(1), { timeout: 2000 });
    await fireEvent.click(document.querySelector('[data-action="save-settings"]')!);
    release({ ok: false, errors: { timezone: "Use \"system\"" } });
    await waitFor(() => expect(screen.getByRole("tab", { name: /Capture/ }).getAttribute("aria-selected")).toBe("true"), { timeout: 2000 });
    expect(document.activeElement?.id).toBe("d-tz");
  });

  it("the status line follows a language switch (owner's report: 'Saved.' in the Indonesian app)", async () => {
    const { setLang } = await import("../lib/i18n.svelte");
    api.configSave.mockResolvedValue({ ok: true, errors: {} });
    render(Settings);
    await fireEvent.change(await screen.findByLabelText("City"));
    expect(await screen.findByText("Saved.", {}, { timeout: 2000 })).toBeTruthy();
    setLang("id");
    try {
      expect(await screen.findByText("Tersimpan.")).toBeTruthy();
      expect(screen.queryByText("Saved.")).toBeNull();
    } finally {
      setLang("en");
    }
  });

  it("search finds a setting in any tab", async () => {
    render(Settings);
    await screen.findByLabelText("Name");
    await fireEvent.input(screen.getByTestId("settings-search"), { target: { value: "morning" } });
    await waitFor(() => {
      const row = document.getElementById("a-morning")!.closest(".srow") as HTMLElement;
      expect(row.hidden).toBe(false);
      expect((row.closest("[data-tab]") as HTMLElement).hidden).toBe(false);
      expect((document.getElementById("p-name")!.closest(".srow") as HTMLElement).hidden).toBe(true);
    });
  });

  it("labels required fields", async () => {
    render(Settings);
    await screen.findByLabelText("Name");
    expect(document.querySelector('[data-required="day_start"]')?.textContent).toBe("Required");
    expect(document.querySelector('[data-required="app.morning_time"]')).toBeTruthy();
  });
});

describe("Settings: App (M3)", () => {
  it("saves autostart and the morning time", async () => {
    api.configSave.mockResolvedValue({ ok: true, errors: {} });
    render(Settings);
    const auto = (await screen.findByLabelText(/Start PipeStory with Windows/)) as HTMLInputElement;
    expect(auto.checked).toBe(true);
    const time = screen.getByLabelText(/^Build yesterday's episode at/) as HTMLInputElement;
    expect(time.value).toBe("08:30");
    await fireEvent.click(auto);
    await fireEvent.input(time, { target: { value: "07:15" } });
    await fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
    await waitFor(() => expect(api.configSave).toHaveBeenCalled());
    expect(api.configSave.mock.calls[0][0].app).toEqual({ autostart: false, morning_time: "07:15", nudge: true, nudge_time: "21:00" });
  });

  it("daily reminder: on at 21:00 by default, time can change, or switch it off", async () => {
    api.configSave.mockResolvedValue({ ok: true, errors: {} });
    render(Settings);
    const on = (await screen.findByLabelText(/Tell me when today's story is ready/)) as HTMLInputElement;
    expect(on.checked).toBe(true);
    const at = screen.getByLabelText("Daily reminder at") as HTMLInputElement;
    expect(at.value).toBe("21:00");
    await fireEvent.input(at, { target: { value: "20:15" } });
    await fireEvent.click(on);
    expect(screen.queryByLabelText("Daily reminder at")).toBeNull();
    await fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
    await waitFor(() => expect(api.configSave).toHaveBeenCalled());
    expect(api.configSave.mock.calls.at(-1)![0].app).toMatchObject({ nudge: false, nudge_time: "20:15" });
  });
});

describe("Health: tracking and morning (M3)", () => {
  it("pauses and resumes tracking, and checks the morning build", async () => {
    api.health.mockResolvedValue({ today: "2026-11-30", data_home: "x", checks: [] });
    api.collector.mockResolvedValue({ running: true, exe: "c", log: "l", restarts: 2, paused: false });
    api.pauseTracking.mockResolvedValue({ running: true, exe: "c", log: "l", paused: true, pause_label: "Paused until 14:30", paused_until: new Date(new Date().setHours(14, 30, 0, 0)).toISOString() });
    api.resumeTracking.mockResolvedValue({ running: true, exe: "c", log: "l", paused: false });
    api.morningCheck.mockResolvedValue({ action: "not_due", date: "2026-11-29", due_local: "2026-11-30 08:30", morning_time: "08:30", next_check_sec: 600 });
    render(Health);
    expect(await screen.findByText(/Restarted 2 times/)).toBeTruthy();
    await fireEvent.click(await screen.findByRole("button", { name: "Pause 15 min" }));
    expect(api.pauseTracking).toHaveBeenCalledWith(15, "both");
    expect(await screen.findByText(/PC paused until 14:30 · phone recording/)).toBeTruthy();
    await fireEvent.click(screen.getByRole("button", { name: "Resume tracking" }));
    expect(api.resumeTracking).toHaveBeenCalledWith("both");
    expect(await screen.findByRole("button", { name: "Pause until resumed" })).toBeTruthy();
    // 0.16: PC + phone by default, or PC only / phone only
    await fireEvent.click(screen.getByRole("radio", { name: "Phone only" }));
    await fireEvent.click(screen.getByRole("button", { name: "Pause 1 hour" }));
    expect(api.pauseTracking).toHaveBeenLastCalledWith(60, "phone");
    await fireEvent.click(screen.getByRole("button", { name: "Check the morning build now" }));
    expect(await screen.findByText("Yesterday's episode (2026-11-29) will be built at 08:30.")).toBeTruthy();
  });
});

describe("Health: the three pause choices (0.16)", () => {
  it("PC only pauses just this PC; PC + phone shows both sides and only Resume", async () => {
    const at = new Date(new Date().setHours(14, 30, 0, 0)).toISOString();
    api.health.mockResolvedValue({ today: "2026-11-30", data_home: "x", checks: [] });
    api.collector.mockResolvedValue({ running: true, exe: "c", log: "l", paused: false });
    api.pauseTracking.mockResolvedValueOnce({ running: true, exe: "c", log: "l", paused: true, paused_until: at });
    render(Health);
    const radios = await screen.findAllByRole("radio");
    expect(radios.length).toBe(3);
    expect(screen.getByRole("radio", { name: "PC + phone" }).getAttribute("aria-checked")).toBe("true");
    await fireEvent.click(screen.getByRole("radio", { name: "PC only" }));
    await fireEvent.click(screen.getByRole("button", { name: "Pause 15 min" }));
    expect(api.pauseTracking).toHaveBeenLastCalledWith(15, "pc");
    expect(await screen.findByText(/PC paused until 14:30 · phone recording/)).toBeTruthy();
    expect(screen.queryByText(/No phone is paired/)).toBeNull();
    // both sides paused (no phone paired): one Resume, the choices are hidden
    api.pauseTracking.mockResolvedValueOnce({ running: true, exe: "c", log: "l", paused: true, paused_until: at, phone_paused: true, phone_paused_until: at, phone_paired: false });
    await fireEvent.click(screen.getByRole("radio", { name: "PC + phone" }));
    await fireEvent.click(screen.getByRole("button", { name: "Pause 15 min" }));
    expect(api.pauseTracking).toHaveBeenLastCalledWith(15, "both");
    expect(await screen.findByText(/No phone is paired/)).toBeTruthy();
    expect(screen.queryAllByRole("radio").length).toBe(0);
    expect(screen.getByRole("button", { name: "Resume tracking" })).toBeTruthy();
  });
});

describe("Health", () => {
  it("shows checks with fixes and builds an episode with live output", async () => {
    api.health.mockResolvedValue({
      today: "2026-11-30",
      data_home: "x",
      checks: [
        { id: "settings", label: "Settings file", status: "ok", detail: "pipestory.toml is valid", fix: "" },
        { id: "llm", label: "Storyteller (LLM)", status: "fail", detail: "Ollama is not reachable", fix: "Open Settings > Storyteller." },
      ],
    });
    api.collector.mockResolvedValueOnce({ running: false, exe: "c", log: "l" }).mockResolvedValue({ running: true, exe: "c", log: "l" });
    api.runJob.mockImplementation(async (_args: string[], onLine: (l: string) => void) => {
      onLine("silver_story_beats ok");
      return { code: 1, stderr: "Settings problem: line 2" };
    });
    render(Health);
    expect(await screen.findByText("Ollama is not reachable")).toBeTruthy();
    expect(screen.getByText("Open Settings > Storyteller.")).toBeTruthy();
    await fireEvent.click(await screen.findByRole("button", { name: "Start" }));
    expect(await screen.findByText(/Running: your screen activity/)).toBeTruthy();
    await fireEvent.click(screen.getByRole("button", { name: "Build today's episode" }));
    expect(await screen.findByText("Settings problem: line 2")).toBeTruthy();
    expect(screen.getByText(/silver_story_beats ok/)).toBeTruthy();
    expect(api.runJob.mock.calls[0][0]).toEqual(["run", "--date", "today", "--force"]);
  });
});

describe("First-run wizard", () => {
  it("walks storyteller -> profile -> privacy -> start recording and saves", async () => {
    api.configSave.mockResolvedValue({ ok: true, errors: {} });
    const ondone = vi.fn();
    render(Wizard, { ondone });
    expect(await screen.findByText(/step 1 of 4/)).toBeTruthy();
    await fireEvent.click(screen.getByLabelText(/No LLM/));
    await fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(await screen.findByLabelText("Name")).toBeTruthy();
    await fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(await screen.findByLabelText(/Websites that are work/)).toBeTruthy();
    await fireEvent.click(screen.getByRole("button", { name: "Next" }));
    await waitFor(() => expect(api.configSave).toHaveBeenCalled());
    expect(api.configSave.mock.calls[0][0].llm.provider).toBe("none");
    api.collector.mockResolvedValue({ running: true, exe: "c", log: "l" });
    await fireEvent.click(await screen.findByRole("button", { name: "Start recording" }));
    expect(await screen.findByText(/Recording is running/)).toBeTruthy();
    await fireEvent.click(screen.getByRole("button", { name: "Finish" }));
    await waitFor(() => expect(ondone).toHaveBeenCalled());
  });

  it("shows the storyteller choices at once with settings App already loaded", () => {
    api.collector.mockReturnValue(new Promise(() => {})); // a slow recorder check must not block step 1
    render(Wizard, { ondone: vi.fn(), initial: structuredClone(base) });
    // synchronously: no await, no second config call
    expect(screen.getAllByRole("radio")).toHaveLength(4);
    expect(screen.getByLabelText(/No LLM/)).toBeTruthy();
    expect(api.configShow).not.toHaveBeenCalled();
  });

  it("loads the settings itself when started without them", async () => {
    render(Wizard, { ondone: vi.fn() });
    expect(screen.getByRole("status").textContent).toMatch(/Loading your settings/);
    expect(await screen.findAllByRole("radio")).toHaveLength(4);
  });

  it("jumps back to the step with an invalid field", async () => {
    api.configSave.mockResolvedValue({ ok: false, errors: { "llm.base_url": "Use an address like http://localhost:11434" } });
    render(Wizard, { ondone: vi.fn() });
    await screen.findByText(/step 1 of 4/);
    for (let i = 0; i < 3; i++) await fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(await screen.findByText(/step 1 of 4/)).toBeTruthy();
    expect(screen.getByText("Use an address like http://localhost:11434")).toBeTruthy();
  });
});
