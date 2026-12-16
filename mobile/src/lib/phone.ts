/// <reference types="vite/client" />
// The phone side: every call goes to the Kotlin plugin through the Rust `phone`
// command (src-tauri/src/lib.rs). In a plain browser (vite dev, vitest) an in-memory
// stand-in answers, so the screens can be developed and tested without a phone.
import type { Episode, IndexEntry, MyPhotos, Note, NotesSource } from "$shared/types";
import { fmtWhen, i18n, resolve, setLang, t, tmsg } from "$shared/i18n.svelte";
import type { ModePage, PageMode } from "$shared/modes/types";
import type { StatsPage } from "$shared/stats/types";
import { flash } from "./toast.svelte";
import type { Todo } from "$shared/todos";
import { todosMock } from "$shared/todos-mock";
import { feedbackMock } from "$shared/bets-mock";
import type { FeedbackSource, FeedbackView, Rating, Reason, Side } from "$shared/bets";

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
  /** 0.15 music (older apps: absent) */
  music?: boolean;
  /** 0.17 daily reminder "Your story for today is ready" (older apps: absent) */
  nudge?: boolean;
  nudge_time?: string;
  music_access?: boolean;
  /** the PC's answer: false = "Music on your phone" is off on the PC; null = not known yet */
  pc_music?: boolean | null;
  queued_songs?: number;
  /** Sleep and steps from Health Connect (older apps: absent). "absent" = no Health Connect here. */
  health_status?: "available" | "absent";
  health?: boolean;
  health_access?: boolean;
  health_background?: boolean;
  /** false = turned off on the PC; null = not known yet */
  pc_health?: boolean | null;
  /** 0.16 pause for PC + phone (older apps: absent). The phone's end (null = until resumed). */
  pause_until_ms?: number | null;
  /** the PC's own pause as it last said; null = not known (not synced yet, or an older PC) */
  pc_pause?: { paused: boolean; forever?: boolean; until_ms?: number | null } | null;
  /** false = the PC is older than 0.16 and cannot be paused from the phone */
  pc_pause_supported?: boolean | null;
  /** toast + vibration on save, and PipeStory in the Share menu (older apps: absent = on) */
  feedback?: boolean;
  share_target?: boolean;
  /** the PC's day start ("HH:MM", from /v1/status; older apps: absent = 04:00) */
  day_start?: string;
  /** notes the PC refused (400/413) or whose audio is gone: listed on the Note screen */
  failed_notes?: number;
  /** the encrypted Google Drive relay (docs/RELAY.md; older apps: absent) */
  relay?: RelayState;
}

/** What the phone knows about the relay: the PC's setting (from the LAN sync) and this phone's sign-in. */
export interface RelayState {
  /** the PC has the relay on and gave this phone the key */
  enabled: boolean;
  backend: "gdrive" | "folder" | null;
  has_key: boolean;
  /** the PC's Google account (the phone signs into the same one) */
  account: string | null;
  signed_in: boolean;
  /** how the last sync went: straight to the PC, or through Drive */
  route: "lan" | "relay" | null;
  last_utc: string | null;
  /** the last relay error, one plain line (i18n:phone.err.relay_*) */
  error: string | null;
  /** false = the PC has not published anything yet */
  published: boolean;
  /** blobs that did not open (tampered or another key), skipped */
  bad: number;
  /** to-do ticks, bet sides, ratings and pause changes waiting to go out */
  queued_edits: number;
}

export type PauseScope = "both" | "pc" | "phone";

const hm = (ms: number) => fmtWhen(new Date(ms).toISOString());

/** "PC paused until 15:30 · phone recording" (the PC's part only when the phone knows it). */
export function pauseLine(st: PhoneState): string {
  const parts: string[] = [];
  const pc = st.pc_pause;
  if (pc) parts.push(!pc.paused ? t("ui.pause.pc_on") : pc.until_ms ? t("ui.pause.pc_until", { time: hm(pc.until_ms) }) : t("ui.pause.pc_forever"));
  parts.push(!st.paused ? t("ui.pause.phone_on") : st.pause_until_ms ? t("ui.pause.phone_until", { time: hm(st.pause_until_ms) }) : t("ui.pause.phone_forever"));
  return parts.join(" · ");
}

export const anyPaused = (st: PhoneState | null) => Boolean(st && (st.paused || st.pc_pause?.paused));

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

/** A call to the Kotlin plugin (for modules with their own browser stand-in). */
export async function phoneCall<T>(name: string, args: Record<string, unknown> = {}): Promise<T> {
  const core = await import("@tauri-apps/api/core");
  return core.invoke<T>("phone", { call: name, args });
}

export const getState = () => call<PhoneState>("state");
export const pair = (code: string, deviceName?: string) => call<PhoneState>("pair", { code, device_name: deviceName ?? "" });
export const scan = () => call<{ code: string }>("scan");
export const unpair = () => call<PhoneState>("unpair");
export const syncNow = () => call<{ result: SyncResult; state: PhoneState }>("syncNow");
/** RELAY.md §8: Google's consent screen once (drive.appdata only), then the relay is used when the PC is away. */
export const relayConnect = () => call<PhoneState>("relayConnect");
export const relayDisconnect = () => call<PhoneState>("relayDisconnect");
export const episodes = (refresh = false) => call<{ episodes: IndexEntry[]; error?: string }>("episodes", { refresh });
export const episode = (date: string) => call<Episode>("episode", { date });
/** 0.16.1: the owner's own pictures of a day, and one picture (a data URL; cached on the phone after the first fetch). */
export const myPhotos = (date: string) => call<MyPhotos>("photos", { date });
/** The picture as a URL the web view loads straight from the phone's files (`thumb`: the small copy). A data URL
 *  through the bridge is the fallback (the browser preview, or a web view that cannot load the file). */
export async function photoData(date: string, kind: "shot" | "mine", file: string, size: "thumb" | "full" = "full"): Promise<string> {
  const thumb = size === "thumb";
  const r = await call<{ src?: string; path?: string }>("photo", { date, kind, file, thumb });
  if (r.src) return r.src;
  const url = await fileUrl(r.path!);
  if (await loads(url)) return url;
  return (await call<{ src: string }>("photo", { date, kind, file, thumb, inline: true })).src;
}

/** A path on the phone as a URL for the web view (Tauri's asset protocol). */
async function fileUrl(path: string): Promise<string> {
  const core = await import("@tauri-apps/api/core");
  return core.convertFileSrc(path);
}

/** Does the web view manage to load this image? (CSP or scope trouble must never leave a blank picture.) */
const loads = (url: string) => new Promise<boolean>((ok) => {
  const img = new Image();
  img.onload = () => ok(true);
  img.onerror = () => ok(false);
  img.src = url;
});
/** 0.24 to-dos from notes: the list saved on the phone (works offline) with the ticks still waiting for the PC applied.
 *  `refresh` syncs first. A tick shows at once and is sent on the next sync (the PC wins when it changed the item later). */
export interface PhoneTodos { todos: Todo[]; pending: number; synced_ms: number; error?: string }
export const todos = (refresh = false) => call<PhoneTodos>("todos", { refresh });
export const todoTick = (id: string, done: boolean) => call<PhoneTodos>("todoTick", { id, done });
/** F2/I1 bets and the rating of one episode day: the PC's answer saved on the phone (works offline) with the taps still
 *  waiting for the PC applied; a tap shows at once and is sent on the next sync (the latest change wins there). */
export const feedback = (date: string) => call<FeedbackView>("feedback", { date });
export const phoneFeedback: FeedbackSource = {
  read: feedback,
  side: (date: string, side: Side | "none") => call<FeedbackView>("betSide", { date, side }),
  rate: (date: string, rating: Rating | "none", reasons: Reason[]) => call<FeedbackView>("rateEpisode", { date, rating, reasons }),
};
/** M7: the mode pages the PC built for a day (read-only on the phone). */
export const modes = (date: string) => call<{ date: string; modes: Partial<Record<PageMode, ModePage>> }>("modes", { date });

/** 0.21.1: the day's notes the PC has (scrubbed text; a voice note's words and audio are fetched when opened).
 *  The pipeline CLI does not exist on the phone, so the desktop's own Commentary reads through this. */
export const phoneNotes: NotesSource = {
  async list(date) {
    const r = await call<{ notes: (Note & { time?: string })[] }>("notes", { date });
    // the PC sends the UTC time; the phone shows its own local time
    return r.notes.map((n) => ({ ...n, time: n.recorded_utc ? clock(n.recorded_utc) : "" }));
  },
  words: (date, stem) => call("noteWords", { date, stem }),
  audio: async (date, file, inline = false) => {
    const r = await call<{ mime: string; data?: string; path?: string }>("noteAudio", { date, file, inline });
    return r.path ? { mime: r.mime, url: await fileUrl(r.path) } : { mime: r.mime, data: r.data };
  },
};
const clock = (utc: string) => {
  const d = new Date(utc);
  return Number.isNaN(d.getTime()) ? "" : `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
};

// 0.13 Stats on the phone (see ./stats.ts): the PC's pages as the phone last received them
export interface StatsIndex {
  v: number;
  generated_utc: string;
  today: string;
  language: string;
  pages: Record<"day" | "week" | "month", Record<string, string>>;
}
export interface StatsIndexAnswer { index: StatsIndex | null; synced_ms: number; error?: string }
/** The cached list of pages; `refresh` asks the PC first (it may take a moment the first time). */
export const statsIndex = (refresh: boolean) => call<StatsIndexAnswer>("statsIndex", { refresh });
export const statsPageFile = (key: string) => call<StatsPage>("statsPage", { key });
export const statsIcons = (q: { apps: string[]; names: string[]; sites: string[] }) =>
  call<{ apps?: Record<string, string>; names?: Record<string, string>; sites?: Record<string, string> }>("statsIcons", q);

export const openUsageAccess = () => call<{ opened: boolean }>("openUsageAccess");
export const setPaused = (paused: boolean) => call<PhoneState>("setPaused", { paused });
/** 0.16: pause (minutes null = until resumed) or resume PC + phone, the PC or the phone. */
export const setPause = (scope: PauseScope, pause: boolean, minutes: number | null = null) => call<PhoneState>("setPause", { scope, pause, minutes });
/** 0.16: what the PC says about pause, right now (app open). */
export const pauseRefresh = () => call<PhoneState>("pauseRefresh");
/** 0.17 the daily reminder: on/off and the time (HH:MM). */
export const setNudge = (on: boolean, time: string) => call<PhoneState>("setNudge", { on, time });
/** 0.17 true once after a tap on the reminder: open today's episode. */
export const takeOpen = () => call<{ open: boolean }>("takeOpen");

/** something the Share menu handed over: a picture (with a small preview) or text/link. */
export interface SharedItem { id: string; kind: "image" | "text"; text?: string; preview?: string }
/** once after the widget or the Share menu opened the app. */
export const takeLaunch = () => call<{ note: "record" | "text" | "open" | null; share: SharedItem | null }>("takeLaunch");
export const shareSave = (id: string, storyDate: string, caption: string) => call<{ note_id: string; state: PhoneState }>("shareSave", { id, story_date: storyDate, caption });
export const shareDiscard = () => call<{ ok: boolean }>("shareDiscard");
export const setShareTarget = (on: boolean) => call<PhoneState>("setShareTarget", { on });
export const setFeedback = (on: boolean) => call<PhoneState>("setFeedback", { on });
/** A short message over the screen (Android's toast; a plain one in the browser preview). */
export const toast = (text: string) => call<{ ok: boolean }>("toast", { text }).catch(() => null);
export const setMusic = (on: boolean) => call<PhoneState>("setMusic", { on });
export const setHealth = (on: boolean) => call<PhoneState>("setHealth", { on });
export const askHealth = () => call<PhoneState>("askHealth");
export const openHealthSettings = () => call<{ opened: boolean }>("openHealthSettings");
export const openNotificationAccess = () => call<{ opened: boolean }>("openNotificationAccess");
export const setDeviceName = (name: string) => call<PhoneState>("setDeviceName", { name });
/** The recording right now (real time from the phone's recorder, not a JS timer). `saved`: a note the
 *  notification's Stop or the 10-minute limit saved while no screen asked (given once). */
export interface RecStatus { recording: boolean; elapsed_ms: number; max_ms: number; day: string | null; saved: { note_id: string; seconds: number; story_date: string } | null }
export const recordStart = (storyDate: string) => call<RecStatus>("recordStart", { story_date: storyDate });
export const recordStatus = () => call<RecStatus>("recordStatus");
/** A note the PC refused goes back into the queue. */
export const retryNote = (noteId: string) => call<{ state: PhoneState }>("retryNote", { note_id: noteId });
/** After "Don't allow": the app's own settings page (Permissions -> Microphone). */
export const openAppSettings = () => call<{ opened: boolean }>("openAppSettings");
/** Stopping saves the voice note on the phone at once (queued for the PC; no PC needed). */
export const recordStop = (storyDate: string) => call<{ seconds: number; note_id: string; state: PhoneState }>("recordStop", { story_date: storyDate });
/** Drops the recording in progress, or (with `noteId`) a saved note the PC does not have yet. */
export const recordCancel = (noteId?: string) => call<{ recording: boolean; state?: PhoneState }>("recordCancel", { note_id: noteId ?? "" });
export const saveNote = (storyDate: string, text: string) =>
  call<{ note_id: string; state: PhoneState }>("saveNote", { kind: "text", story_date: storyDate, text });
/** Notes saved on the phone that the PC has not confirmed yet. */
export interface PendingNote { note_id: string; kind: "text" | "voice" | "photo"; story_date: string; recorded_utc: string; duration_sec: number; text: string; failed?: boolean; fail_reason?: string }
export const pendingNotes = () => call<{ notes: PendingNote[] }>("pendingNotes").then((r) => r.notes);
export const requestNotifications = () => call<{ notifications: boolean }>("requestNotifications");
export const setStrings = (strings: Record<string, string>) => call<{ ok: boolean }>("setStrings", { strings });

/** The phone's language: its own (Android) locale unless chosen in Settings. Episodes
 *  stay in the language the PC wrote them in (its "language of the stories"). */
export function languagePref(): string {
  try { return localStorage.getItem("pipestory.lang") || "auto"; } catch { return "auto"; }
}

export async function applyLanguage(pref = languagePref()): Promise<string> {
  try { localStorage.setItem("pipestory.lang", pref); } catch { /* storage may be unavailable */ }
  const lang = setLang(resolve(pref));
  // what Android shows itself: the "episode ready" notification and the QR scanner prompt
  await setStrings({ lang, notify_title: t("phone.notify.title"), channel: t("phone.notify.channel"), scan_prompt: t("phone.pair.scan_prompt"),
    update_title: t("phone.updates.notify_title"), update_body: t("phone.updates.notify_body"), update_channel: t("phone.updates.title"),
    nudge_title: t("phone.notify.nudge_title"), health_why: t("phone.health.why"), nudge_channel: t("phone.notify.nudge_channel"),
    tile_on: t("phone.qol.native.tile_on"), tile_paused: t("phone.qol.native.tile_paused"), widget_record: t("phone.qol.native.widget_record"), widget_write: t("phone.qol.native.widget_write"),
    fb_saved: t("phone.qol.native.fb_saved"), fb_queued: t("phone.qol.native.fb_queued"), fb_uploaded: t("phone.qol.native.fb_uploaded"),
    rec_channel: t("phone.qol.native.rec_channel"), rec_title: t("phone.qol.native.rec_title"), rec_text: t("phone.qol.native.rec_text"), rec_stop: t("phone.qol.native.rec_stop"),
    ready_title: t("phone.notify.ready_title") }).catch(() => null);
  return lang;
}

/** An error from the phone side, in the app's language. */
export const errText = (e: unknown) => tmsg(String(e ?? ""));

/** The PC could not be reached at all (the screens then explain what to check). */
export const unreachable = (raw: string | null | undefined) => /not reachable|phone\.err\.unreachable/i.test(raw ?? "");

/** docs/NOTES_FORMAT.md §3: a note made outside an episode belongs to the current
 *  story day (local time minus the PC's day start, 04:00 unless changed there): 01:30 on the 28th -> the 27th. */
export function defaultNoteDay(now = new Date(), dayStart = "04:00"): string {
  const m = /^(\d{1,2}):(\d{2})$/.exec(dayStart.trim());
  const min = m && +m[1] < 24 && +m[2] < 60 ? +m[1] * 60 + +m[2] : 240;
  return localDate(new Date(now.getTime() - min * 60 * 1000));
}

/** The day before (YYYY-MM-DD). */
export function dayBefore(day: string): string {
  const [y, m, d] = day.split("-").map(Number);
  return localDate(new Date(y, m - 1, d - 1));
}

/** A real calendar day (2026-13-45 and 2026-02-30 are not). */
export function validDay(day: string): boolean {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(day);
  if (!m) return false;
  const d = new Date(+m[1], +m[2] - 1, +m[3]);
  return d.getFullYear() === +m[1] && d.getMonth() === +m[2] - 1 && d.getDate() === +m[3];
}

export function localDate(d: Date): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

export function ago(iso: string | null, now = Date.now()): string {
  if (!iso) return t("ui.common.never");
  const s = Math.max(0, Math.round((now - Date.parse(iso)) / 1000));
  if (s < 60) return t("phone.ago.now");
  if (s < 3600) return t("phone.ago.min", { count: Math.round(s / 60) });
  if (s < 86400) return t("phone.ago.hours", { count: Math.round(s / 3600) });
  return t("phone.ago.days", { count: Math.round(s / 86400) });
}

// ------------------------------------------------------------ stand-in --

// `?paired` starts the browser preview paired, with the desktop's demo week (screenshots)
const previewPaired = typeof location !== "undefined" && new URLSearchParams(location.search).has("paired");
const DEMO = import.meta.glob<{ default: unknown }>("../../../app/public/demo/*.json");
async function demoFile<T>(name: string): Promise<T | null> {
  const f = DEMO[`../../../app/public/demo/${name}.json`];
  return f ? ((await f()).default as T) : null;
}

const mock: PhoneState & { notes: unknown[]; shared?: unknown; launched?: boolean; todoPending: number; recStart?: number; recDay?: string } = {
  paired: previewPaired,
  pc_name: previewPaired ? "DESKTOP-PS" : null,
  pc_address: previewPaired ? "192.168.1.20:47823" : null,
  pin: previewPaired ? "3F".repeat(32) : null,
  device_id: "android-0000000000000000",
  device_name: "Pixel 8",
  paused: false,
  usage_access: previewPaired,
  notifications: false,
  microphone: "prompt",
  queued_usage: 0,
  queued_notes: 0,
  last_sync_utc: previewPaired ? new Date(Date.now() - 12 * 60000).toISOString() : null,
  // `?paired&offline` previews the phone after a sync that could not reach the PC (the saved copy, as of)
  last_error: previewPaired && new URLSearchParams(location.search).has("offline") ? 'i18n:phone.err.unreachable_timeout|{"address":"192.168.1.20:47823"}' : null,
  recording: false,
  debug: true,
  version: "0.5.0",
  music: false,
  music_access: false,
  pc_music: null,
  queued_songs: 0,
  // `?nohealth` previews a phone without Health Connect
  health_status: typeof location !== "undefined" && new URLSearchParams(location.search).has("nohealth") ? "absent" : "available",
  health: false,
  health_access: false,
  health_background: false,
  pc_health: null,
  pause_until_ms: null,
  pc_pause: null,
  pc_pause_supported: previewPaired ? true : null,
  day_start: "04:00",
  // `?failed` previews a note the PC refused
  notes: typeof location !== "undefined" && new URLSearchParams(location.search).has("failed")
    ? [{ note_id: "f1", kind: "voice", story_date: "2026-11-29", recorded_utc: "2026-11-29T11:02:00Z", duration_sec: 83, text: "", failed: true, fail_reason: "empty audio" }]
    : [],
  todoPending: 0,
  relay: previewRelay(),
};

/** `?paired&relay=<lan|signin|relay|error|folder>` previews the Sync screen's relay states (screenshots). */
function previewRelay(): RelayState | undefined {
  const v = typeof location !== "undefined" ? new URLSearchParams(location.search).get("relay") : null;
  return v ? relayDemo(v) : undefined;
}

function relayDemo(v: string): RelayState {
  const ago = (min: number) => new Date(Date.now() - min * 60000).toISOString();
  return {
    enabled: true, backend: v === "folder" ? "folder" : "gdrive", has_key: true, account: "owner@example.com",
    signed_in: v === "relay" || v === "lan", route: v === "signin" || v === "folder" ? "lan" : v === "lan" ? "lan" : "relay",
    last_utc: v === "relay" ? ago(6) : v === "error" ? ago(140) : null,
    error: v === "error" ? "i18n:phone.err.relay_sign_in" : null, published: true, bad: 0, queued_edits: v === "error" ? 2 : 0,
  };
}

async function fake<T>(name: string, args: Record<string, unknown>): Promise<T> {
  const st = () => {
    const { notes: _n, shared: _s, launched: _l, todoPending: _p, recStart: _r, recDay: _d, ...s } = mock;
    return structuredClone(s) as PhoneState;
  };
  const demo = async () => (await import("../../../app/src/test/fixture-episode.json")).default as unknown as Episode;
  switch (name) {
    case "state":
      return st() as T;
    case "pair": {
      const code = String(args.code ?? "");
      if (!code.startsWith("pipestory-pair:v1?")) throw new Error("i18n:phone.err.not_code");
      if (code.includes("h=10.9.9.9")) throw new Error('i18n:phone.err.unreachable_timeout|{"address":"10.9.9.9:47823"}');
      Object.assign(mock, { paired: true, pc_name: "My PC", pc_address: "192.168.1.20:47823", pin: "3F".repeat(32) });
      return st() as T;
    }
    case "unpair":
      Object.assign(mock, { paired: false, pc_name: null, pc_address: null, pin: null });
      return st() as T;
    case "scan":
      throw new Error("i18n:phone.err.no_camera");
    case "relayConnect":
      mock.relay = { ...(mock.relay ?? relayDemo("signin")), signed_in: true, error: null };
      return st() as T;
    case "relayDisconnect":
      if (mock.relay) mock.relay.signed_in = false;
      return st() as T;
    case "syncNow":
      mock.last_sync_utc = new Date().toISOString();
      mock.queued_notes = 0;
      mock.notes.length = 0;
      return { result: { sent_sessions: 0, sent_notes: 0, episodes: 1 }, state: st() } as T;
    case "todos":
    case "todoTick": {
      if (name === "todoTick") {
        todosMock(["todos", "set", "--id", String(args.id), "--status", args.done ? "done" : "open"]);
        mock.todoPending++;
      } else if (args.refresh) mock.todoPending = 0;
      const todos = (todosMock(["todos", "list"]) as { todos: Todo[] }).todos;
      return { todos, pending: mock.todoPending, synced_ms: Date.now() - 12 * 60000 } as T;
    }
    case "feedback": return feedbackMock.view(String(args.date)) as T;
    case "betSide": return feedbackMock.side(String(args.date), String(args.side)) as T;
    case "rateEpisode": return feedbackMock.rate(String(args.date), String(args.rating), (args.reasons as string[]) ?? []) as T;
    case "episodes": {
      if (!mock.paired) return { episodes: [] } as T;
      const idx = previewPaired ? await demoFile<{ episodes: IndexEntry[] }>("index") : null;
      const down = args.refresh && previewPaired && new URLSearchParams(location.search).has("offline") ? { error: 'i18n:phone.err.unreachable_timeout|{"address":"192.168.1.20:47823"}' } : {};
      if (idx) return { ...down, episodes: idx.episodes.map((e) => ({ ...e, starred: ["2026-11-28", "2026-11-25"].includes(e.story_date) })) } as T;
      const e = await demo();
      return { episodes: [{ story_date: e.story_date, episode_no: e.episode_no, title: e.title, dek: e.dek, date_label: e.date_label, voice: e.voice, validation_status: e.validation_status, markdown_path: "", file: "" }] } as T;
    }
    case "episode":
      return ((previewPaired && (await demoFile<Episode>(String(args.date)))) || (await demo())) as T;
    case "photos":
      return { date: args.date, max: 12, photos: [], suggestions: [], gamebar: false } as T;
    case "photo":
      return { src: "data:image/svg+xml;utf8," + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="320" height="240"><rect width="320" height="240" fill="#6b7a99"/></svg>') } as T;
    case "notes": {
      // the browser preview's day with a voice note (demo audio and words) and a text note
      if (!previewPaired || args.date !== "2026-11-29") return { date: args.date, notes: [] } as T;
      const { DEMO_VOICE } = await import("../../../app/src/lib/mock");
      const n = (stem: string, kind: string, utc: string, extra: Record<string, unknown>) => ({ note_id: `demo-${stem}`, stem: `note-${stem}`, kind, source: "android", story_date: "2026-11-29",
        recorded_utc: utc, duration_sec: null, audio: null, mood: "neutral", promises: [], corrections: [], language: "en", state: "ready", timed: false, ...extra });
      return { date: args.date, notes: [
        n("20261129T110200Z-a1b2c3d4", "voice", "2026-11-29T11:02:00Z", { duration_sec: 102, audio: "note-20261129T110200Z-a1b2c3d4.m4a", text: DEMO_VOICE, mood: "positive", timed: true }),
        n("20261129T144000Z-b2c3d4e5", "text", "2026-11-29T14:40:00Z", { text: "Tomorrow I will write the runbook." }),
      ] } as T;
    }
    case "noteWords": {
      const { demoTranscript } = await import("../../../app/src/lib/mock");
      const v = demoTranscript(String(args.stem));
      return { note_id: v.note_id, words: v.words, language: "en" } as T;
    }
    case "noteAudio":
      return (await import("../../../app/src/lib/mock")).demoAudio() as T;
    case "modes": {
      // the demo day's pages as the PC builds them (app/public/demo/modes)
      const files = import.meta.glob("../../../app/public/demo/modes/*.json", { eager: true, import: "default" });
      const out: Record<string, unknown> = {};
      for (const [p, v] of Object.entries(files)) {
        const m = /(\d{4}-\d{2}-\d{2})\.(\w+)\.json$/.exec(p);
        if (m && m[1] === args.date && m[2] !== "balance") out[m[2]] = v;
      }
      return { date: args.date, modes: out } as T;
    }
    case "statsIndex":
    case "statsPage":
    case "statsIcons":
      return (await fakeStats(name, args)) as T;
    case "setPaused":
      mock.paused = Boolean(args.paused);
      mock.pause_until_ms = null;
      return st() as T;
    case "setPause": {
      const until = args.pause ? (args.minutes ? Date.now() + Number(args.minutes) * 60000 : null) : null;
      if (args.scope !== "pc") Object.assign(mock, { paused: Boolean(args.pause), pause_until_ms: until });
      if (args.scope !== "phone" && mock.paired) mock.pc_pause = { paused: Boolean(args.pause), forever: Boolean(args.pause) && until === null, until_ms: until };
      return st() as T;
    }
    case "pauseRefresh":
      if (mock.paired && !mock.pc_pause) mock.pc_pause = { paused: false, forever: false, until_ms: null };
      return st() as T;
    case "setHealth":
      Object.assign(mock, { health: Boolean(args.on), ...(args.on ? {} : { health_access: false }) });
      return st() as T;
    case "askHealth":
      Object.assign(mock, { health_access: true, health_background: true });
      return st() as T;
    case "openHealthSettings":
      return { opened: true } as T;
    case "setDeviceName":
      mock.device_name = String(args.name || mock.device_name);
      return st() as T;
    case "setNudge":
      Object.assign(mock, { nudge: Boolean(args.on), nudge_time: /^\d{2}:\d{2}$/.test(String(args.time)) ? String(args.time) : mock.nudge_time });
      return st() as T;
    case "takeOpen":
      return { open: false } as T;
    case "takeLaunch": {
      // `?share=image|text` and `?widget=record|text` preview what the Share menu and the widget open
      const q = new URLSearchParams(location.search);
      const share = q.get("share") && !mock.shared ? q.get("share") : null;
      if (share) mock.shared = share === "text"
        ? { id: "s1", kind: "text", text: "Tonton ini: https://example.org/artikel-menarik" }
        : { id: "s1", kind: "image", text: "", preview: "data:image/svg+xml;utf8," + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="360" height="240"><rect width="360" height="240" fill="#6b7a99"/><circle cx="270" cy="70" r="30" fill="#f2d16b"/><path d="M0 240 L110 110 L190 190 L250 140 L360 240Z" fill="#3d4a66"/></svg>') };
      const note = q.get("widget") && !mock.launched ? q.get("widget") : null;
      mock.launched = true;
      return { note, share: mock.shared ?? null } as T;
    }
    case "shareSave": {
      const it = mock.shared as { kind: string; text?: string } | undefined;
      mock.notes.push({ note_id: `s${mock.notes.length}`, kind: it?.kind === "image" ? "photo" : "text", story_date: args.story_date, recorded_utc: new Date().toISOString(), duration_sec: 0, text: args.caption || it?.text || "" });
      mock.queued_notes++;
      mock.shared = undefined;
      return { note_id: "n1", state: st() } as T;
    }
    case "shareDiscard":
      mock.shared = undefined;
      return { ok: true } as T;
    case "setShareTarget":
      mock.share_target = Boolean(args.on);
      return st() as T;
    case "setFeedback":
      mock.feedback = Boolean(args.on);
      return st() as T;
    case "toast":
      flash(String(args.text ?? ""));
      return { ok: true } as T;
    case "setMusic":
      mock.music = Boolean(args.on);
      if (!mock.music) mock.queued_songs = 0;
      return st() as T;
    case "openNotificationAccess":
      mock.music_access = true;
      return { opened: true } as T;
    case "openUsageAccess":
      mock.usage_access = true;
      return { opened: true } as T;
    case "recordStart":
      if (mock.microphone === "denied") throw new Error("i18n:phone.err.no_mic");
      if (!mock.recording) Object.assign(mock, { recording: true, recStart: Date.now() - (previewRecMs ?? 0), recDay: String(args.story_date ?? "") });
      return fake<T>("recordStatus", {});
    case "recordStatus":
      return { recording: mock.recording, elapsed_ms: mock.recording ? Date.now() - (mock.recStart ?? Date.now()) : 0, max_ms: 600000, day: mock.recDay ?? null, saved: null } as T;
    case "retryNote": {
      const n = (mock.notes as { note_id: string; failed?: boolean }[]).find((x) => x.note_id === args.note_id);
      if (n) n.failed = false;
      return { state: st() } as T;
    }
    case "openAppSettings":
      mock.microphone = "granted";
      return { opened: true } as T;
    case "recordStop":
      if (!mock.recording) throw new Error("i18n:phone.err.nothing_recorded");
      mock.recording = false;
      mock.notes.push({ note_id: `v${mock.notes.length}`, kind: "voice", story_date: args.story_date, recorded_utc: new Date().toISOString(), duration_sec: 12, text: "" });
      mock.queued_notes++;
      return { seconds: 12, note_id: `v${mock.notes.length - 1}`, state: st() } as T;
    case "recordCancel": {
      if (!args.note_id) mock.recording = false;
      const i = (mock.notes as { note_id: string }[]).findIndex((n) => n.note_id === args.note_id);
      if (i >= 0) { mock.notes.splice(i, 1); mock.queued_notes--; }
      return { recording: false, state: st() } as T;
    }
    case "pendingNotes":
      return { notes: structuredClone(mock.notes) } as T;
    case "saveNote":
      mock.notes.push({ note_id: `t${mock.notes.length}`, kind: "text", story_date: args.story_date, recorded_utc: new Date().toISOString(), duration_sec: 0, text: args.text });
      mock.queued_notes++;
      return { note_id: "n1", state: st() } as T;
    case "requestNotifications":
      mock.notifications = true;
      return { notifications: true } as T;
    case "setStrings":
      return { ok: true } as T;
    default:
      throw new Error(`unknown call ${name}`);
  }
}

// the desktop demo's pages (app/public/demo/stats), as the PC would export them
const DEMO_STATS = import.meta.glob<{ default: StatsPage }>("../../../app/public/demo/stats/{day,week,month}.*.json");
let demoPages: Record<string, StatsPage> | null = null;
let demoLang = "";
async function fakeStats(name: string, args: Record<string, unknown>): Promise<unknown> {
  if (name === "statsIcons") return { apps: {}, names: {}, sites: {} }; // the browser demo uses its own simulated icons
  const lang = i18n.lang === "id" ? "id" : "en";
  if (!demoPages || demoLang !== lang) {
    demoLang = lang;
    demoPages = {};
    for (const [path, load] of Object.entries(DEMO_STATS)) {
      if (!path.endsWith(`.${lang}.json`)) continue;
      const page = (await load()).default;
      demoPages[`${page.period.kind}.${page.period.from}`] = page;
    }
  }
  if (name === "statsPage") {
    const p = demoPages[String(args.key)];
    if (!p) throw new Error("i18n:phone.err.stats_missing");
    return structuredClone(p);
  }
  if (!mock.paired || previewStatsNone) return { index: null, synced_ms: 0 };
  const pages: StatsIndex["pages"] = { day: {}, week: {}, month: {} };
  for (const k of Object.keys(demoPages)) {
    const [kind, from] = k.split(".");
    pages[kind as "day"][from] = "demo";
  }
  const today = Object.values(demoPages)[0]?.period.today ?? "2026-11-29";
  const generated = new Date(Date.now() - 25 * 60000).toISOString();
  return { index: { v: 1, generated_utc: generated, today, language: "en", pages }, synced_ms: Date.now() - 12 * 60000 };
}
// `?recording` previews a recording that has been running for 83 s (screenshots of the pill and the screen)
const previewRecMs = typeof location !== "undefined" && new URLSearchParams(location.search).has("recording") ? 83_000 : null;
if (previewRecMs !== null) Object.assign(mock, { recording: true, recStart: Date.now() - previewRecMs });
// `?nomic` previews the microphone after "Don't allow"
if (typeof location !== "undefined" && new URLSearchParams(location.search).has("nomic")) mock.microphone = "denied";
const previewStatsNone = typeof location !== "undefined" && new URLSearchParams(location.search).has("nostats");
