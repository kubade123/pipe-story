// The phone side: every call goes to the Kotlin plugin through the Rust `phone`
// command (src-tauri/src/lib.rs). In a plain browser (vite dev, vitest) an in-memory
// stand-in answers, so the screens can be developed and tested without a phone.
import type { Episode, IndexEntry } from "$shared/types";

export interface PhoneState {
  paired: boolean;
  pc_name: string | null;
  pc_address: string | null;
  pin: string | null;
  device_id: string;
  device_name: string;
  paused: boolean;
  usage_access: boolean;
  notifications: boolean;
  microphone: string;
  queued_usage: number;
  queued_notes: number;
  last_sync_utc: string | null;
  last_error: string | null;
  recording: boolean;
  debug: boolean;
  version: string;
}

export interface SyncResult {
  read_sessions?: number;
  sent_sessions?: number;
  sent_notes?: number;
  episodes?: number;
  error?: string;
}

export const inApp = () => typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;

async function call<T>(name: string, args: Record<string, unknown> = {}): Promise<T> {
  if (!inApp()) return fake<T>(name, args);
  const core = await import("@tauri-apps/api/core");
  return core.invoke<T>("phone", { call: name, args });
}

export const getState = () => call<PhoneState>("state");
export const pair = (code: string, deviceName?: string) => call<PhoneState>("pair", { code, device_name: deviceName ?? "" });
export const scan = () => call<{ code: string }>("scan");
export const unpair = () => call<PhoneState>("unpair");
export const syncNow = () => call<{ result: SyncResult; state: PhoneState }>("syncNow");
export const episodes = (refresh = false) => call<{ episodes: IndexEntry[]; error?: string }>("episodes", { refresh });
export const episode = (date: string) => call<Episode>("episode", { date });
export const openUsageAccess = () => call<{ opened: boolean }>("openUsageAccess");
export const setPaused = (paused: boolean) => call<PhoneState>("setPaused", { paused });
export const setDeviceName = (name: string) => call<PhoneState>("setDeviceName", { name });
export const recordStart = () => call<{ recording: boolean }>("recordStart");
export const recordStop = () => call<{ seconds: number }>("recordStop");
export const recordCancel = () => call<{ recording: boolean }>("recordCancel");
export const saveNote = (kind: "text" | "voice", storyDate: string, text: string) =>
  call<{ note_id: string; state: PhoneState }>("saveNote", { kind, story_date: storyDate, text });
export const requestNotifications = () => call<{ notifications: boolean }>("requestNotifications");

/** docs/NOTES_FORMAT.md §3: a note made outside an episode belongs to the current
 *  story day (local time minus the 04:00 day start): 01:30 on the 28th -> the 27th. */
export function defaultNoteDay(now = new Date()): string {
  return localDate(new Date(now.getTime() - 4 * 3600 * 1000));
}

export function localDate(d: Date): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

export function ago(iso: string | null, now = Date.now()): string {
  if (!iso) return "never";
  const s = Math.max(0, Math.round((now - Date.parse(iso)) / 1000));
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} days ago`;
}

// ------------------------------------------------------------ stand-in --

const mock: PhoneState & { notes: unknown[] } = {
  paired: false,
  pc_name: null,
  pc_address: null,
  pin: null,
  device_id: "android-0000000000000000",
  device_name: "Pixel 8",
  paused: false,
  usage_access: false,
  notifications: false,
  microphone: "prompt",
  queued_usage: 0,
  queued_notes: 0,
  last_sync_utc: null,
  last_error: null,
  recording: false,
  debug: true,
  version: "0.5.0",
  notes: [],
};

async function fake<T>(name: string, args: Record<string, unknown>): Promise<T> {
  const st = () => {
    const { notes: _n, ...s } = mock;
    return structuredClone(s) as PhoneState;
  };
  const demo = async () => (await import("../../../app/src/test/fixture-episode.json")).default as unknown as Episode;
  switch (name) {
    case "state":
      return st() as T;
    case "pair": {
      const code = String(args.code ?? "");
      if (!code.startsWith("pipestory-pair:v1?")) throw new Error("This is not a PipeStory pairing code.");
      if (code.includes("h=10.9.9.9")) throw new Error("PC not reachable at 10.9.9.9:47823 (timed out). The phone's connection never reached PipeStory on the PC.");
      Object.assign(mock, { paired: true, pc_name: "My PC", pc_address: "192.168.1.20:47823", pin: "3F".repeat(32) });
      return st() as T;
    }
    case "unpair":
      Object.assign(mock, { paired: false, pc_name: null, pc_address: null, pin: null });
      return st() as T;
    case "scan":
      throw new Error("The camera is only available in the Android app.");
    case "syncNow":
      mock.last_sync_utc = new Date().toISOString();
      mock.queued_notes = 0;
      return { result: { sent_sessions: 0, sent_notes: 0, episodes: 1 }, state: st() } as T;
    case "episodes": {
      if (!mock.paired) return { episodes: [] } as T;
      const e = await demo();
      return { episodes: [{ story_date: e.story_date, episode_no: e.episode_no, title: e.title, dek: e.dek, date_label: e.date_label, voice: e.voice, validation_status: e.validation_status, markdown_path: "", file: "" }] } as T;
    }
    case "episode":
      return (await demo()) as T;
    case "setPaused":
      mock.paused = Boolean(args.paused);
      return st() as T;
    case "setDeviceName":
      mock.device_name = String(args.name || mock.device_name);
      return st() as T;
    case "openUsageAccess":
      mock.usage_access = true;
      return { opened: true } as T;
    case "recordStart":
      mock.recording = true;
      return { recording: true } as T;
    case "recordStop":
      mock.recording = false;
      return { seconds: 12 } as T;
    case "recordCancel":
      mock.recording = false;
      return { recording: false } as T;
    case "saveNote":
      mock.notes.push(args);
      mock.queued_notes++;
      return { note_id: "n1", state: st() } as T;
    case "requestNotifications":
      mock.notifications = true;
      return { notifications: true } as T;
    default:
      throw new Error(`unknown call ${name}`);
  }
}
