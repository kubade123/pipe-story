// Data access. Inside the Tauri app the Rust side reads the episode JSON files
// the pipeline writes (never the DuckDB file) and runs the pipeline CLI (a
// sidecar) for settings, health and builds. In a plain browser (vite dev,
// tests) it falls back to demo data and an in-memory mock.
import type { PauseScope } from "./pause";
import type { Episode, IndexEntry, Poster, NewEpisodeAnswer, MyPhoto, MyPhotos, Note, NotesProcessResult, NoteTranscript, Soul, SoulDraft, SoulSaveResult, Voice, VoiceStatus } from "./types";
import { t } from "./i18n.svelte";
import { startJob, trackJob } from "./jobsStore.svelte";
import type {
  CloudPreview,
  CollectorState,
  ConfigShow,
  BuildFailure,
  HealthCheck,
  HeavyState,
  JobResult,
  LlmCheck,
  LlmValues,
  MorningAnswer,
  SaveResult,
  SettingsValues,
} from "./settings-types";
import { mock } from "./mock";
import type { Todo, YTodo } from "./todos";
import type { BetsShow, Rating, RatingRow, RatingSummary, Reason, Side } from "./bets";
import type { PickSources } from "./settings/pick";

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
  timed_out?: boolean;
}

/** Runs `pipestory <args>`; the answer is its JSON line. Plain error text otherwise.
 *  With `timeoutMs` the app stops the pipeline when it takes longer (0.15.1). */
export async function cli<T>(args: string[], stdin?: string, timeoutMs?: number): Promise<{ code: number; data: T }> {
  if (!inTauri()) return mock.cli<T>(args, stdin);
  // Anything that takes more than a second shows up in the jobs list.
  return trackJob(args, async () => {
    const r = await invoke<CliResult<T>>("cli", { args, stdin: stdin ?? null, timeoutMs: timeoutMs ?? null });
    if (r.timed_out) throw new Error(t("ui.errors.timed_out", { s: Math.round((timeoutMs ?? 0) / 1000) }));
    if (r.json === null) {
      const msg = (r.stderr || r.stdout || "").trim() || t("ui.errors.stopped", { code: r.code });
      throw new Error(msg);
    }
    return { code: r.code, data: r.json };
  }, 1000);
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
  if (!r.ok) throw new Error(t("ui.errors.no_episode", { date }));
  return r.json();
}

/** Runs `pipestory episode --date D --voice V [--depth deep] --json`; resolves with the new episode. */
export async function regenerate(date: string, voice: Voice, depth: "standard" | "deep" = "standard"): Promise<Episode> {
  if (inTauri()) return trackJob(["regenerate", "--date", date], () => invoke<Episode>("regenerate_episode", { date, voice, depth }));
  throw new Error(t("ui.errors.needs_app"));
}

/** The app language changed: the tray menu, toasts and CLI messages follow (Rust side). */
export async function setNativeLanguage(lang: string): Promise<void> {
  if (inTauri()) await invoke("set_language", { lang }).catch(() => null);
}

// ----------------------------------------------------- write like me (style) --

export interface StyleCard {
  self: string | null; self_also: string[]; address: string | null; english_share: number; code_switching: "none" | "light" | "heavy";
  fillers: string[]; english_phrases: string[]; avg_sentence_words: number; sentences: string;
}
export interface StyleInfo { lang: string; text: string; card: StyleCard | null; excerpts: string[]; off_for: string[]; path: string }
export const styleShow = async (lang?: string) => (await cli<StyleInfo>(["style", "show", ...(lang ? ["--lang", lang] : [])])).data;
export const styleSave = async (lang: string, text: string) => (await cli<{ ok: boolean }>(["style", "save", "--lang", lang], text)).data;
export const styleDelete = async (lang: string) => (await cli<{ ok: boolean }>(["style", "delete", "--lang", lang])).data;
export const styleTranscripts = async () =>
  (await cli<{ transcripts: { date: string; time: string; kind: string; text: string }[] }>(["style", "transcripts"])).data.transcripts;
export const styleToggle = async (voice: string, on: boolean) =>
  (await cli<{ off_for: string[] }>(["style", "toggle", "--voice", voice, ...(on ? [] : ["--off"])])).data.off_for;
export const stylePreview = async (voice: string) =>
  (await cli<{ ok: boolean; date?: string; episode?: Episode; message?: string }>(["style", "preview", "--voice", voice])).data;

// ------------------------------------------------------- storytellers (souls) --

export const soulList = async () => (await cli<{ souls: Soul[]; folder: string }>(["soul", "list"])).data;
export const soulShow = async (slug: string) => (await cli<{ ok: boolean; soul?: Soul; message?: string }>(["soul", "show", "--slug", slug])).data;
export const soulDuplicate = async (slug: string) => (await cli<{ ok: boolean; soul?: Soul; message?: string }>(["soul", "duplicate", "--slug", slug])).data;
export const soulSave = async (soul: SoulDraft, oldSlug: string | null) =>
  (await cli<SoulSaveResult>(["soul", "save", ...(oldSlug ? ["--slug", oldSlug] : [])], JSON.stringify(soul))).data;
export const soulDelete = async (slug: string) => (await cli<{ ok: boolean; message?: string }>(["soul", "delete", "--slug", slug])).data;
export const soulImport = async (text: string) => (await cli<SoulSaveResult>(["soul", "import"], text)).data;
export const soulExport = async (slug: string) => (await cli<{ ok: boolean; path?: string; message?: string }>(["soul", "export", "--slug", slug])).data;
export const soulPreview = async (soul: SoulDraft) =>
  (await cli<{ ok: boolean; date?: string; episode?: Episode; errors?: Record<string, string>; message?: string }>(["soul", "preview"], JSON.stringify(soul))).data;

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
/** 0.10.1 Settings pickers: apps and sites to choose from (local only, settings/pick.ts). */
export const pickSources = async () => (await cli<PickSources>(["pick", "sources"])).data;

// ------------------------------------------------------------------- stats --

/** 0.11 Stats page: a day, week or month (read-only, local, no storyteller call). */
/** The Stats page never waits longer than this for an answer (0.15.1). */
export const STATS_TIMEOUT_MS = 20_000;
export const statsShow = async (period: "day" | "week" | "month", date: string) =>
  (await cli<import("./stats/types").StatsPage | { ok: false; message: string }>(["stats", "show", "--period", period, "--date", date], undefined, STATS_TIMEOUT_MS)).data;
export const statsApp = async (name: string, date: string) =>
  (await cli<import("./stats/types").AppHistory | { ok: false; message: string }>(["stats", "app", "--name", name, "--date", date], undefined, STATS_TIMEOUT_MS)).data;

// ------------------------------------------------------------------ health --

export const health = async () => (await cli<{ checks: HealthCheck[]; today: string; data_home: string }>(["health", "--json"])).data;

/** I2: why the last morning build failed (null when it did not). Quiet: no entry in Jobs. */
export async function buildStatus(): Promise<BuildFailure | null> {
  if (!inTauri()) return mock.buildFailure();
  const r = await invoke<CliResult<{ failure: BuildFailure | null }>>("cli", { args: ["build-status", "--json"], stdin: null, timeoutMs: 15000 });
  return r.json?.failure ?? null;
}

/** I3: the heavy jobs list or one change (`pipestory heavy <action>`). Quiet: it polls. */
export async function heavy(action: "list" | "pause" | "resume" | "pause-all" | "resume-all" | "remove" | "config", extra: string[] = []): Promise<HeavyState> {
  if (!inTauri()) return mock.heavy(action, extra);
  const r = await invoke<CliResult<HeavyState>>("cli", { args: ["heavy", action, ...extra, "--json"], stdin: null, timeoutMs: 15000 });
  if (r.json === null) throw new Error((r.stderr || r.stdout || "").trim() || t("ui.errors.stopped", { code: r.code }));
  return r.json;
}

export async function collector(action: "status" | "start" | "stop"): Promise<CollectorState> {
  if (!inTauri()) return mock.collector(action);
  return invoke<CollectorState>("collector", { action });
}

/** `scope` (0.16): PC + phone (default), PC only or phone only. */
export async function pauseTracking(minutes: number | null, scope: PauseScope = "both"): Promise<CollectorState> {
  if (!inTauri()) return mock.pause(minutes, scope);
  return invoke<CollectorState>("pause_tracking", { minutes, scope });
}

export async function resumeTracking(scope: PauseScope = "both"): Promise<CollectorState> {
  if (!inTauri()) return mock.pause(-1, scope);
  return invoke<CollectorState>("resume_tracking", { scope });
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

// ------------------------------------------------------------------- notes --

export const notesList = async (date: string) => (await cli<{ date: string; notes: Note[] }>(["notes", "list", "--date", date, "--json"])).data;
/** 0.9 Notes page and feed counts: every note of the last `days` story days. */
export const notesListDays = async (days: number) => (await cli<{ date: string; days: number; notes: Note[] }>(["notes", "list", "--days", String(days), "--json"])).data;
export const notesAddText = async (date: string, text: string) =>
  (await cli<{ ok: boolean; note_id?: string; message?: string }>(["notes", "add", "--date", date, "--kind", "text", "--json"], text)).data;
export const notesAddVoice = async (date: string, stem: string, audio: string, seconds: number) =>
  (await cli<{ ok: boolean; note_id?: string; message?: string }>(
    ["notes", "add", "--date", date, "--kind", "voice", "--stem", stem, "--audio", audio, "--duration", String(seconds), "--json"],
  )).data;
export const notesDelete = async (id: string) => (await cli<{ ok: boolean }>(["notes", "delete", "--id", id])).data;
export const voiceStatus = async () => (await cli<VoiceStatus>(["voice", "status"])).data;

/** Lines `progress {...}` become events; the last JSON line is the answer. */
async function progressJob<T>(args: string[], onProgress: (e: Record<string, unknown>) => void): Promise<T> {
  if (!inTauri()) return mock.cli<T>(args).then((r) => r.data);
  let last: T | null = null;
  const r = await runJob(args, (line) => {
    if (line.startsWith("progress ")) {
      try { onProgress(JSON.parse(line.slice(9))); } catch { /* ignore */ }
    } else if (line.trim().startsWith("{")) {
      try { last = JSON.parse(line) as T; } catch { /* ignore */ }
    }
  });
  if (last === null) throw new Error((r.stderr || "").trim() || t("ui.errors.stopped", { code: r.code }));
  return last;
}

/** 0.17 Home: "Build new episode". Covers what happened since the last episode of today; with too little new activity the answer says so. */
export async function buildNewEpisode(onProgress: (e: Record<string, unknown>) => void): Promise<NewEpisodeAnswer> {
  if (!inTauri()) throw new Error(t("ui.errors.needs_app"));
  return progressJob<NewEpisodeAnswer>(["new-episode", "--json", "--no-toast"], onProgress);
}

export const notesProcess = (date: string, onProgress: (e: Record<string, unknown>) => void) =>
  progressJob<NotesProcessResult>(["notes", "process", "--date", date, "--json"], onProgress);
/** Words + paragraphs of one voice note (local files only). */
export const notesTranscript = async (id: string) => (await cli<NoteTranscript>(["notes", "transcript", "--id", id])).data;
/** An older note (no word timing): transcribe its 16 kHz WAV again, keep text and insights. */
export const notesRetime = (date: string, id: string, onProgress: (e: Record<string, unknown>) => void) =>
  progressJob<NotesProcessResult>(["notes", "process", "--date", date, "--retime", id, "--json"], onProgress);
export const voiceSetup = (model: string, onProgress: (e: Record<string, unknown>) => void) =>
  progressJob<VoiceStatus>(["voice", "setup", "--model", model], onProgress);

export async function writeNoteAudio(date: string, stem: string, ext: string, data: string): Promise<void> {
  if (!inTauri()) return;
  await invoke("write_note_audio", { date, stem, ext, data });
}

export async function readNoteAudio(date: string, file: string): Promise<{ mime: string; data: string }> {
  if (!inTauri()) {
    if (file === "demo.wav") return mock.demoAudio();  // browser preview of the demo week
    throw new Error(t("ui.errors.needs_app"));
  }
  return invoke("read_note_audio", { date, file });
}

// ----------------------------------------------------------------- moments --

/** Every moment, newest first (auto, starred and discarded; the page filters). */
export const momentsList = async () =>
  (await cli<{ moments: import("./types").Moment[] }>(["moments", "list", "--state", "auto", "--state", "starred", "--state", "discarded"])).data.moments;

// -------------------------------------------------------------- story reel --

export interface ReelFile { file: string; bytes?: number; duration?: number }
export interface ReelStatus {
  ok: boolean;
  date: string;
  has_moments: boolean;
  ready: boolean;
  stale: boolean;
  files: Partial<Record<"9x16" | "16x9", ReelFile>>;
  built_at?: string | null;
  job: { id: string; state: "queued" | "running" | "paused" | "done" | "failed"; pct: number | null; step: string; error: string } | null;
  queued?: boolean;
  message?: string;
}
/** The day's story reel (pipeline reel.py): is there one, is it up to date, is it being made. */
export const reelStatus = async (date: string) => (await cli<ReelStatus>(["reel", "status", "--date", date])).data;
/** "Make reel": queue it in the heavy jobs (made when the PC is idle or plugged in). */
export const reelMake = async (date: string) => (await cli<ReelStatus>(["reel", "make", "--date", date])).data;
/** "Save": a copy in <data folder>/exports/reels/. */
export const reelSave = async (date: string, aspect: "9x16" | "16x9") =>
  (await cli<{ ok: boolean; path?: string; folder?: string; message?: string }>(["reel", "save", "--date", date, "--aspect", aspect])).data;
/** The reel's MP4 as a Blob URL for the <video>. */
export async function reelUrl(date: string, file: string): Promise<string> {
  if (!inTauri()) throw new Error(t("ui.errors.needs_app"));
  const b64 = await invoke<string>("read_reel", { date, file });
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return URL.createObjectURL(new Blob([bytes], { type: "video/mp4" }));
}
/** Show a saved export in Explorer (the file selected): the way to share it on Windows. */
export async function revealExport(path: string): Promise<void> {
  if (!inTauri()) return;
  await invoke("reveal_export", { path });
}

/** Words and picture safety for a moment's meme card (F1). `fresh`: write new words. */
export const momentMeme = async (id: string, fresh = false) =>
  (await cli<{ ok: boolean; top?: string; bottom?: string; source?: "narrator" | "template"; photos?: Record<string, boolean>; message?: string }>(
    ["moments", "meme", "--id", id, ...(fresh ? ["--force"] : [])], undefined, 180_000)).data;

/** "Save PNG" of a meme: into exports/memes (in a plain browser it is downloaded). */
export async function memeSave(id: string, png: string): Promise<{ ok: boolean; path?: string; message?: string }> {
  if (!inTauri()) {
    const a = document.createElement("a");
    a.href = png;
    a.download = `meme-${id}.png`;
    a.click();
    return { ok: true, path: a.download };
  }
  return (await cli<{ ok: boolean; path?: string; message?: string }>(["moments", "meme-save", "--id", id], png)).data;
}

// ------------------------------------------------------------------ poster --

/** 0.25: the genre and tagline of an older episode, computed on open (no LLM). */
export const posterEnsure = async (id: string) => (await cli<{ ok: boolean; poster?: Poster; message?: string }>(["poster", "ensure", "--id", id])).data;

/** "Save poster": the PNG (a data URL) into the exports folder. In a plain browser it is downloaded instead. */
export async function posterSave(id: string, png: string): Promise<{ ok: boolean; path?: string; message?: string }> {
  if (!inTauri()) {
    const a = document.createElement("a");
    a.href = png;
    a.download = `poster-${id}.png`;
    a.click();
    return { ok: true, path: a.download };
  }
  return (await cli<{ ok: boolean; path?: string; message?: string }>(["poster", "save", "--id", id], png)).data;
}

// ------------------------------------------------------------------ photos --

export async function readShot(date: string, image: string): Promise<string> {
  if (!inTauri()) throw new Error(t("ui.errors.needs_app"));
  return invoke<string>("read_shot", { date, file: image });
}

export const photoRemove = async (date: string, shotId: string) =>
  (await cli<{ ok: boolean; removed: boolean; episodes_updated: number }>(["photos", "remove", "--date", date, "--shot", shotId])).data;

// ------------------------------------------------------------ looking back --

export interface Brief { date: string; episode_no: number; title: string; dek: string; voice: string; years_ago?: number }
export interface ShelfItem extends Brief { beat_id: string | null; heading?: string; kicker?: string; time?: string; excerpt?: string; starred_at: string }
export interface Summary {
  kind: "week" | "month" | "year"; key: string; label: string; from: string; to: string; title: string; arc: string; writer: string;
  episode_count: number; screen_time: string; episodes: Brief[];
  best_focus: { date: string; longest_focus: string; title: string } | null;
  biggest_comeback: { date: string; gain: string; title: string } | null;
  recurring_cast: { name: string; role: string; episodes: number }[];
  proud_moments: { date: string; title: string; heading?: string; time?: string }[];
}
export type Periods = Record<"weeks" | "months" | "years", { key: string; episodes: number }[]>;

export const onThisDay = async (date: string) =>
  (await cli<{ date: string; episodes: Brief[]; stars: { episode: boolean; acts: string[] } }>(["lookback", "onthisday", "--date", date])).data;
/** 0.17 "a month / a year ago today": the episodes of exactly those days, if any. */
export interface AgoItem extends Brief { kind: "month" | "year"; n: number }
export const agoToday = async () => (await cli<{ date: string; ago: AgoItem[] }>(["lookback", "agotoday", "--date", "today"])).data.ago;

// ------------------------------------------------------------------- to-dos --
// 0.24 to-dos from notes (pipeline/pipestory/todos.py)

export const todosList = async () => (await cli<{ todos: Todo[] }>(["todos", "list"])).data.todos;
export const todosYesterday = async (date: string) => (await cli<{ todos: YTodo[] }>(["todos", "yesterday", "--date", date])).data.todos;
export const todosAdd = async (text: string) => (await cli<{ ok: boolean }>(["todos", "add", "--text", text])).data;
export const todosSet = async (id: string, status: "open" | "done") => (await cli<{ ok: boolean }>(["todos", "set", "--id", id, "--status", status])).data;
export const todosEdit = async (id: string, text: string) => (await cli<{ ok: boolean }>(["todos", "edit", "--id", id, "--text", text])).data;
export const todosDelete = async (id: string) => (await cli<{ ok: boolean }>(["todos", "delete", "--id", id])).data;

// ------------------------------------------------- predictions and rating --
// F2 predictions as bets (pipestory/bets.py) and I1 "Kerasa kayak hari gua?" (pipestory/ratings.py)

export const betsShow = async (date: string) => (await cli<BetsShow>(["bets", "show", "--date", date])).data;
export const betsSide = async (date: string, side: Side | "none") => (await cli<{ ok: boolean }>(["bets", "side", "--date", date, "--side", side])).data;
export const ratingGet = async (date: string) => (await cli<{ rating: RatingRow | null }>(["ratings", "get", "--date", date])).data.rating;
export const ratingSet = async (date: string, rating: Rating | "none", reasons: Reason[] = []) =>
  (await cli<{ ok: boolean }>(["ratings", "set", "--date", date, "--rating", rating, "--reasons", reasons.join(",")])).data;
export const ratingSummary = async () => (await cli<RatingSummary>(["ratings", "summary"])).data;

/** 0.17 search over every episode: title, story, apps, photo captions, notes and transcripts. */
export type HitKind = "title" | "story" | "app" | "caption" | "note";
export interface SearchHit { date: string; episode_no: number | null; title: string | null; kind: HitKind; kinds: HitKind[]; snippet: string }
export const searchAll = async (query: string) => (await cli<{ query: string; results: SearchHit[] }>(["search", query])).data.results;
export const periodsList = async () => (await cli<Periods>(["lookback", "periods"])).data;
export const shelfList = async () => (await cli<{ shelf: ShelfItem[] }>(["lookback", "shelf"])).data.shelf;
export const summaryFor = async (kind: "week" | "month" | "year", key: string) => (await cli<Summary>(["lookback", "summary", `--${kind}`, key])).data;
/** Stars an episode or an act; a starred act is also a moment (the answer then has the day's `moments`). */
export const setStar = async (date: string, beat: string | null, on: boolean) =>
  (await cli<{ ok: boolean; moments?: import("./types").Moment[] }>(["star", "--date", date, ...(beat ? ["--beat", beat] : []), ...(on ? [] : ["--off"])])).data;
/** A moment's state: starred, discarded ("buang") or back to auto. Answers with the day's shown moments. */
export const momentSet = async (id: string, state: "auto" | "starred" | "discarded") =>
  (await cli<{ ok: boolean; message?: string; moments?: import("./types").Moment[] }>(["moments", "set", "--id", id, "--state", state])).data;
export const exportRange = async (from: string, to: string, format: "pdf" | "md" | "json") =>
  (await cli<{ ok: boolean; path?: string; episodes?: number; pages?: number; message?: string }>(["export", "--from", from, "--to", to, "--format", format])).data;

/** Events from the tray, a second launch and the morning trigger. */
export async function onAppEvent<T>(name: "navigate" | "morning" | "build" | "tracking" | "hidden-to-tray" | "app-settings" | "settings-changed" | "souls-changed" | "heavy", fn: (payload: T) => void): Promise<() => void> {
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

// ------------------------------------------------------ Settings > Storage --

export interface StorageInfo {
  home: string;
  default_home: string;
  fixed_by_env: boolean;
  /** the folder before the last move; "Delete old folder" removes it */
  previous: string;
  usage: { raw: number; audio: number; shots_chosen: number; shots_unchosen: number; total: number };
  free: number;
  retention: { raw_days: number; audio_days: number; unchosen_days: number; chosen_days: number };
}

export const storageInfo = async () => (await cli<StorageInfo>(["storage", "info"])).data;
export const storageDeleteOld = async () => (await cli<{ ok: boolean; error?: string }>(["storage", "delete-old"])).data;

/** location.json points to a folder that is not there (drive unplugged, folder renamed). */
export interface DataFolderState { missing: boolean; path: string; default_path: string }
export async function dataFolderState(): Promise<DataFolderState> {
  return inTauri() ? invoke<DataFolderState>("data_folder_state") : mock.dataFolderState();
}
export async function dataFolderUse(path: string): Promise<void> {
  if (inTauri()) await invoke("data_folder_use", { path });
  else mock.dataFolderUse();
}
export async function dataFolderUseDefault(): Promise<void> {
  if (inTauri()) await invoke("data_folder_use_default");
  else mock.dataFolderUse();
}

/** The Windows folder picker; null when cancelled (or in a browser, where the path is typed). */
export async function pickFolder(): Promise<string | null> {
  return inTauri() ? invoke<string | null>("pick_folder") : null;
}

/** Moves the data folder; the app stops tracking and phone sync, copies, checks, switches and
 *  starts them again. Shows in the jobs list with the copy's progress. */
export type MoveResult = { ok: boolean; home?: string; error?: string; reused_incomplete?: boolean };
export async function storageMove(target: string): Promise<MoveResult> {
  const h = startJob(t("ui.storage.moving"), "storage-move");
  let un = () => {};
  try {
    let r: MoveResult;
    if (!inTauri()) r = await mock.storageMove(target, (pct) => h.progress({ pct }));
    else {
      const { listen } = await import("@tauri-apps/api/event");
      un = await listen<number>("storage-progress", (e) => h.progress({ pct: e.payload }));
      r = await invoke<MoveResult>("storage_move", { target });
    }
    if (r.ok) h.done(); else h.fail(r.error ?? "");
    return r;
  } catch (e) {
    h.fail(e);
    throw e;
  } finally {
    un();
  }
}

/** Long pipeline job with live output (one line per callback). */
export function runJob(args: string[], onLine: (line: string) => void): Promise<JobResult> {
  return trackJob(args, async (h) => {
    // `progress {"pct": 40, "what": "..."}` lines feed the jobs list (header pill, inline text).
    const line = (l: string) => {
      if (l.startsWith("progress ")) {
        try {
          const e = JSON.parse(l.slice(9)) as { pct?: number; what?: string };
          h.progress({ pct: typeof e.pct === "number" ? e.pct : null, step: typeof e.what === "string" && /\s/.test(e.what) ? e.what : "" });
        } catch { /* not JSON */ }
      }
      onLine(l);
    };
    let r: JobResult;
    if (!inTauri()) r = await mock.job(args, line);
    else {
      const { listen } = await import("@tauri-apps/api/event");
      const job = `${Date.now()}-${Math.random().toString(36).slice(2)}`;
      const un = await listen<{ job: string; line: string }>("pipeline-output", (e) => {
        if (e.payload.job === job) line(e.payload.line);
      });
      try {
        r = await invoke<JobResult>("cli_stream", { job, args });
      } finally {
        un();
      }
    }
    if (r.code !== 0) h.fail((r.stderr || "").trim() || t("ui.errors.stopped", { code: r.code }));
    return r;
  });
}

// ------------------------------------------------- 0.13 the owner's pictures --

type PhotoAnswer = { ok: boolean; photo?: MyPhoto; error?: string };
export const myPhotos = async (date: string) => (await cli<MyPhotos>(["photos", "mine", "--date", date])).data;
/** `data` is the picture's bytes, base64 (copied, downscaled and stripped of metadata by the pipeline). */
export const photoAdd = async (date: string, data: string, source: "file" | "drop" | "paste", mtimeMs?: number, beat?: string | null) =>
  (await cli<PhotoAnswer>(["photos", "add", "--date", date, "--source", source,
    ...(mtimeMs ? ["--mtime", String(mtimeMs / 1000)] : []), ...(beat ? ["--beat", beat] : [])], data)).data;
export const photoAddGamebar = async (date: string, name: string) => (await cli<PhotoAnswer>(["photos", "add", "--date", date, "--gamebar", name])).data;
export const photoDismiss = async (date: string, name: string) => (await cli<PhotoAnswer>(["photos", "dismiss", "--date", date, "--gamebar", name])).data;
export const photoCaption = async (date: string, id: string, text: string) => (await cli<PhotoAnswer>(["photos", "caption", "--date", date, "--id", id], text)).data;
export const photoMove = async (date: string, id: string, beat: string | null) =>
  (await cli<PhotoAnswer>(["photos", "move", "--date", date, "--id", id, ...(beat ? ["--beat", beat] : [])])).data;
export const photoDelete = async (date: string, id: string) => (await cli<PhotoAnswer>(["photos", "delete", "--date", date, "--id", id])).data;

/** One of the owner's pictures as a data URL. */
export async function readMyPhoto(date: string, file: string): Promise<string> {
  if (inTauri()) return invoke<string>("read_photo", { date, file });
  return mock.photo(date, file);
}
