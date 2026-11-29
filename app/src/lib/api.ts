// Data access. Inside the Tauri app the Rust side reads the episode JSON files
// the pipeline writes (never the DuckDB file) and runs the pipeline CLI to
// regenerate. In a plain browser (vite dev, tests) it falls back to demo data.
import type { Episode, IndexEntry, Voice } from "./types";

const inTauri = () => typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;

async function invoke<T>(cmd: string, args?: Record<string, unknown>): Promise<T> {
  const core = await import("@tauri-apps/api/core");
  return core.invoke<T>(cmd, args);
}

export async function listEpisodes(): Promise<IndexEntry[]> {
  if (inTauri()) return invoke<IndexEntry[]>("list_episodes");
  const r = await fetch("demo/index.json");
  return r.ok ? ((await r.json()).episodes as IndexEntry[]) : [];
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
