// Browser-only stand-in for the pipeline CLI (vite dev preview, screenshots).
// The real app always uses the bundled pipestory.exe.
import type { CollectorState, ConfigShow, JobResult, SettingsValues } from "./settings-types";

const defaults: SettingsValues = {
  timezone: "system",
  day_start: "04:00",
  passive_apps: ["Zoom.exe", "ms-teams.exe"],
  passive_title_patterns: ["YouTube", "Netflix"],
  denylist_apps: [],
  denylist_domains: [],
  denylist_title_patterns: [],
  work_allowlist_domains: ["github.com", "stackoverflow.com", "docs.*"],
  internal_hostnames: [],
  stories_dir: "",
  profile: { name: "", role: "data engineer", city: "", weekly_goal: "", inside_jokes: [], avoid_topics: [] },
  llm: { provider: "ollama", base_url: "http://localhost:11434", model: "llama3.1:8b", allow_cloud: false },
  narrator: { default_voice: "roast" },
};

const state = { values: structuredClone(defaults), exists: false, collector: false };

function show(): ConfigShow {
  return {
    path: "C:\\Users\\you\\AppData\\Local\\PipeStory\\pipestory.toml",
    exists: state.exists,
    data_home: "C:\\Users\\you\\AppData\\Local\\PipeStory",
    ok: true,
    error: null,
    warnings: [],
    values: structuredClone(state.values),
    provider_defaults: {
      ollama: { base_url: "http://localhost:11434", model: "llama3.1:8b" },
      openai_compatible: { base_url: "https://api.openai.com/v1", model: "gpt-4o-mini" },
      anthropic: { base_url: "https://api.anthropic.com", model: "claude-sonnet-5-5", api_key_env: "ANTHROPIC_API_KEY" },
      none: { base_url: "", model: "template" },
    },
    stories_dir_effective: "C:\\Users\\you\\AppData\\Local\\PipeStory\\stories",
    api_key_stored: { openai_compatible: false, anthropic: false },
    cloud: { is_cloud: ["openai_compatible", "anthropic"].includes(state.values.llm.provider), approved: false },
  };
}

export const mock = {
  async cli<T>(args: string[], stdin?: string): Promise<{ code: number; data: T }> {
    const [cmd, sub] = args;
    let data: unknown = {};
    if (cmd === "config" && sub === "show") data = show();
    else if (cmd === "config" && sub === "save") {
      state.values = JSON.parse(stdin || "{}");
      state.exists = true;
      data = { ok: true, errors: {} };
    } else if (cmd === "config" && sub === "reset") {
      state.values = structuredClone(defaults);
      data = { ok: true, backup: null };
    } else if (cmd === "llm-check") data = { ok: false, code: 1, message: "Demo mode: the storyteller check runs in the PipeStory app." };
    else if (cmd === "llm-models") data = { ok: true, models: ["llama3.1:8b"], message: "demo" };
    else if (cmd === "health")
      data = {
        today: new Date().toISOString().slice(0, 10),
        data_home: "C:\\Users\\you\\AppData\\Local\\PipeStory",
        checks: [
          { id: "settings", label: "Settings file", status: "ok", detail: "demo", fix: "" },
          { id: "today_data", label: "Today's activity", status: "warn", detail: "demo mode", fix: "Open the PipeStory app." },
        ],
      };
    else data = { ok: true, message: "demo" };
    return { code: 0, data: data as T };
  },
  async collector(action: "status" | "start" | "stop"): Promise<CollectorState> {
    if (action === "start") state.collector = true;
    if (action === "stop") state.collector = false;
    return { running: state.collector, exe: "pipestory-collector.exe", log: "logs\\collector.log" };
  },
  async job(args: string[], onLine: (l: string) => void): Promise<JobResult> {
    onLine(`demo: pipestory ${args.join(" ")}`);
    return { code: 0, stderr: "" };
  },
};
