// Data access. Inside the Tauri app the Rust side reads the episode JSON files
// the pipeline writes (never the DuckDB file) and runs the pipeline CLI (a
// sidecar) for settings, health and builds. In a plain browser (vite dev,
// tests) it falls back to demo data and an in-memory mock.
import type { Episode, IndexEntry, Voice } from "./types";
import type {
  CloudPreview,
  CollectorState,
  ConfigShow,
  HealthCheck,
  JobResult,
  LlmCheck,
  LlmValues,
  MorningAnswer,
  SaveResult,
  SettingsValues,
} from "./settings-types";
import { mock } from "./mock";

export const inTauri = () => typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;

async function invoke<T>(cmd: string, args?: Record<string, unknown>): Promise<T> {
  const core = await import("@tauri-apps/api/core");
  return core.invoke<T>(cmd, args);
}

interface CliResult<T> {
  code: number;
  json: T | null;
  stdout: string;
  stderr: string;
}

/** Runs `pipestory <args>`; the answer is its JSON line. Plain error text otherwise. */
async function cli<T>(args: string[], stdin?: string): Promise<{ code: number; data: T }> {
  if (!inTauri()) return mock.cli<T>(args, stdin);
  const r = await invoke<CliResult<T>>("cli", { args, stdin: stdin ?? null });
  if (r.json === null) {
    const msg = (r.stderr || r.stdout || "").trim() || `the pipeline stopped with code ${r.code}`;
    throw new Error(msg);
  }
  return { code: r.code, data: r.json };
}

// ---------------------------------------------------------------- episodes --

export async function listEpisodes(): Promise<IndexEntry[]> {
  if (inTauri()) return invoke<IndexEntry[]>("list_episodes");
  const r = await fetch("demo/index.json").catch(() => null);
  return r && r.ok ? ((await r.json()).episodes as IndexEntry[]) : [];
}

export async function getEpisode(date: string): Promise<Episode> {
  if (inTauri()) return invoke<Episode>("get_episode", { date });
  const r = await fetch(`demo/${date}.json`);
  if (!r.ok) throw new Error(`no episode for ${date}`);
  return r.json();
}

/** Runs `pipestory episode --date D --voice V --json`; resolves with the new episode. */
export async function regenerate(date: string, voice: Voice): Promise<Episode> {
  if (inTauri()) return invoke<Episode>("regenerate_episode", { date, voice });
  throw new Error("Switching voices needs the PipeStory app (it runs the pipeline).");
}

export async function initialDate(): Promise<string | null> {
  if (inTauri()) return invoke<string | null>("initial_date");
  return new URLSearchParams(location.search).get("date");
}

// ---------------------------------------------------------------- settings --

export const configShow = async () => (await cli<ConfigShow>(["config", "show"])).data;
export const configSave = async (values: SettingsValues) => (await cli<SaveResult>(["config", "save"], JSON.stringify(values))).data;
export const configReset = async () => (await cli<{ ok: boolean; backup: string | null }>(["config", "reset"])).data;
export const llmCheck = async (llm: LlmValues) => (await cli<LlmCheck>(["llm-check", "--json", "--stdin"], JSON.stringify(llm))).data;
export const llmModels = async (llm: LlmValues) =>
  (await cli<{ ok: boolean; models: string[]; message: string }>(["llm-models", "--stdin"], JSON.stringify(llm))).data;
export const cloudPreview = async () => (await cli<CloudPreview>(["cloud-preview", "--json"])).data;
export const cloudApprove = async () => (await cli<{ ok: boolean }>(["cloud-approve"])).data;
export const secretSet = async (provider: string, key: string) =>
  (await cli<{ ok: boolean; message?: string }>(["secret", "set", "--provider", provider], key)).data;
export const secretDelete = async (provider: string) => (await cli<{ ok: boolean }>(["secret", "delete", "--provider", provider])).data;

// ------------------------------------------------------------------ health --

export const health = async () => (await cli<{ checks: HealthCheck[]; today: string; data_home: string }>(["health", "--json"])).data;

export async function collector(action: "status" | "start" | "stop"): Promise<CollectorState> {
  if (!inTauri()) return mock.collector(action);
  return invoke<CollectorState>("collector", { action });
}

export async function pauseTracking(minutes: number | null): Promise<CollectorState> {
  if (!inTauri()) return mock.pause(minutes);
  return invoke<CollectorState>("pause_tracking", { minutes });
}

export async function resumeTracking(): Promise<CollectorState> {
  if (!inTauri()) return mock.pause(-1);
  return invoke<CollectorState>("resume_tracking");
}

/** Autostart, backup task and toast registration from [app] (after saving settings). */
export async function applyAppSettings(): Promise<Record<string, unknown> | null> {
  if (!inTauri()) return null;
  return invoke<Record<string, unknown>>("apply_app_settings");
}

export async function morningCheck(): Promise<MorningAnswer> {
  if (!inTauri()) return { action: "not_due", next_check_sec: 3600, morning_time: "08:30" };
  return invoke<MorningAnswer>("morning_check");
}

/** Events from the tray, a second launch and the morning trigger. */
export async function onAppEvent<T>(name: "navigate" | "morning" | "build" | "tracking" | "hidden-to-tray", fn: (payload: T) => void): Promise<() => void> {
  if (!inTauri()) return () => {};
  const { listen } = await import("@tauri-apps/api/event");
  return listen<T>(name, (e) => fn(e.payload));
}

export async function dataFolder(): Promise<string> {
  return inTauri() ? invoke<string>("data_folder") : "C:\\Users\\you\\AppData\\Local\\PipeStory";
}

export async function openDataFolder(): Promise<void> {
  if (inTauri()) await invoke("open_data_folder");
}

/** Long pipeline job with live output (one line per callback). */
export async function runJob(args: string[], onLine: (line: string) => void): Promise<JobResult> {
  if (!inTauri()) return mock.job(args, onLine);
  const { listen } = await import("@tauri-apps/api/event");
  const job = `${Date.now()}-${Math.random().toString(36).slice(2)}`;
  const un = await listen<{ job: string; line: string }>("pipeline-output", (e) => {
    if (e.payload.job === job) onLine(e.payload.line);
  });
  try {
    return await invoke<JobResult>("cli_stream", { job, args });
  } finally {
    un();
  }
}
