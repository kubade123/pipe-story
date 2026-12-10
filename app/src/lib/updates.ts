// 0.10 auto-update (src-tauri/src/updates.rs, docs/RELEASING.md). The Rust side checks
// the GitHub release feed, verifies the signed package and installs it; this file is the
// UI's view of it. In a plain browser (vite preview, web e2e) a stand-in answers, and
// `?update=<state>` shows one state: available, downloading, waiting, installing,
// error-signature, error-network, uptodate, off.
import { i18n } from "./i18n.svelte";

export interface UpdateInfo {
  version: string;
  current: string;
  date?: string | null;
  /** release notes by language code ("en", "id", ...) */
  notes: Record<string, string>;
  url?: string | null;
}

export interface UpdateStatus {
  auto: boolean;
  channel: "preview" | "stable";
  channels: string[];
  current: string;
  last_check_utc: string | null;
  last_error: { key: string; detail: string } | null;
  available: UpdateInfo | null;
  snoozed: boolean;
  feed: string;
  installing: boolean;
}

export interface UpdateProgress {
  stage: "checking" | "download" | "waiting_build" | "stopping" | "installing";
  received?: number;
  total?: number | null;
}

const inTauri = () => typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;

async function invoke<T>(cmd: string, args?: Record<string, unknown>): Promise<T> {
  const core = await import("@tauri-apps/api/core");
  return core.invoke<T>(cmd, args);
}

// ------------------------------------------------------------ browser stand-in --
const demoState = typeof location !== "undefined" ? new URLSearchParams(location.search).get("update") ?? "" : "";
const DEMO: UpdateInfo = {
  version: "0.10.1",
  current: "0.10.0",
  date: "2026-12-02T09:00:00Z",
  notes: {
    en: "- **Updates arrive in the app**: a quiet note when a new version is ready, installed when you choose *Install & restart*.\n- Faster morning episodes.\n- Fix: the tray icon after sleep ([details](https://github.com/kubade123/pipe-story/releases)).",
    id: "- **Pembaruan datang lewat aplikasi**: kabar pelan saat versi baru siap, dipasang saat kamu memilih *Pasang & mulai ulang*.\n- Episode pagi lebih cepat.\n- Perbaikan: ikon tray setelah sleep ([detail](https://github.com/kubade123/pipe-story/releases)).",
  },
  url: "https://github.com/kubade123/pipe-story/releases",
};
const mock: UpdateStatus = {
  auto: demoState !== "off",
  channel: "preview",
  channels: ["preview", "stable"],
  current: "0.10.0",
  last_check_utc: demoState === "off" ? null : "2026-12-02T09:15:00Z",
  last_error: demoState.startsWith("error-") ? { key: demoState.slice(6), detail: "" } : null,
  available: ["available", "downloading", "waiting", "installing", "error-signature"].includes(demoState) ? DEMO : null,
  snoozed: false,
  feed: "https://github.com/kubade123/pipe-story/releases/download/updates-preview/latest.json",
  installing: false,
};
/** The failed install the stand-in shows for `?update=error-signature` (a message key). */
export function demoError(): string {
  return demoState === "error-signature" ? "ui.updates.err.signature" : "";
}

/** The progress the stand-in shows for `?update=downloading|waiting|installing`. */
export function demoProgress(): UpdateProgress | null {
  if (demoState === "downloading") return { stage: "download", received: 23_400_000, total: 54_100_000 };
  if (demoState === "waiting") return { stage: "waiting_build" };
  if (demoState === "installing") return { stage: "installing" };
  return null;
}

// -------------------------------------------------------------------- calls --
export async function updateStatus(): Promise<UpdateStatus> {
  return inTauri() ? invoke<UpdateStatus>("update_status") : { ...mock };
}

export async function updateSet(change: { auto?: boolean; channel?: string }): Promise<UpdateStatus> {
  if (!inTauri()) {
    if (change.auto !== undefined) mock.auto = change.auto;
    if (change.channel) mock.channel = change.channel as UpdateStatus["channel"];
    return { ...mock };
  }
  return invoke<UpdateStatus>("update_set", { auto: change.auto ?? null, channel: change.channel ?? null });
}

export async function updateCheck(): Promise<UpdateStatus> {
  if (!inTauri()) {
    mock.last_check_utc = new Date().toISOString();
    return { ...mock };
  }
  return invoke<UpdateStatus>("update_check");
}

/** Download, verify, install and restart into `page`. Resolves only when it failed. */
export async function updateInstall(page: string): Promise<void> {
  if (!inTauri()) throw new Error("i18n:ui.updates.err.browser");
  await invoke("update_install", { page });
}

export async function updateLater(version: string): Promise<UpdateStatus> {
  if (!inTauri()) {
    mock.snoozed = true;
    return { ...mock };
  }
  return invoke<UpdateStatus>("update_later", { version });
}

/** After an update restart: the page that was open (once). */
export async function updateResume(): Promise<string | null> {
  return inTauri() ? invoke<string | null>("update_resume").catch(() => null) : null;
}

export async function onUpdateEvent<T>(name: "update-available" | "update-progress", fn: (p: T) => void): Promise<() => void> {
  if (!inTauri()) return () => {};
  const { listen } = await import("@tauri-apps/api/event");
  return listen<T>(name, (e) => fn(e.payload));
}

// ------------------------------------------------------------------ helpers --
/** Plain MAJOR.MINOR.PATCH compare; only a strictly newer version is an update. */
export function isNewer(remote: string, current: string): boolean {
  const p = (v: string) => {
    const m = /^v?(\d+)\.(\d+)\.(\d+)(-.+)?$/.exec(v.trim());
    return m ? { n: [Number(m[1]), Number(m[2]), Number(m[3])], pre: !!m[4] } : null;
  };
  const a = p(remote), b = p(current);
  if (!a || !b) return false;
  for (let i = 0; i < 3; i++) if (a.n[i] !== b.n[i]) return a.n[i] > b.n[i];
  return !a.pre && b.pre;
}

/** The notes in the app language, else English, else any. */
export function notesFor(info: UpdateInfo | null, lang = i18n.lang): string {
  if (!info) return "";
  return info.notes[lang] ?? info.notes.en ?? Object.values(info.notes)[0] ?? "";
}

/** Notes are short Markdown lists: one entry per list item (bullets and headings dropped;
 *  the inline Markdown is kept for `inline()`). */
export function noteLines(text: string): string[] {
  return text
    .split(/\r?\n/)
    .map((l) => l.replace(/^\s*[-*•]\s+/, "").trim())
    .filter((l) => l && !l.startsWith("#"));
}

/** One piece of a note line: text, optionally bold / italic / a link. */
export interface Seg {
  text: string;
  bold?: boolean;
  italic?: boolean;
  href?: string;
}

// **bold**, __bold__, *italic*, _italic_, [text](https://...) — nothing else (no HTML:
// the pieces are rendered as text nodes, links only to https)
const INLINE = /\*\*(.+?)\*\*|__(.+?)__|\*(\S(?:.*?\S)?)\*|(?<![\w])_(\S(?:.*?\S)?)_(?![\w])|\[([^\]]+)\]\((https:\/\/[^\s)]+)\)/g;

/** A safe subset of inline Markdown -> segments (Markdown markers never shown). */
export function inline(line: string): Seg[] {
  const out: Seg[] = [];
  let last = 0;
  for (const m of line.matchAll(INLINE)) {
    if (m.index! > last) out.push({ text: line.slice(last, m.index) });
    if (m[1] !== undefined || m[2] !== undefined) out.push({ text: plain(m[1] ?? m[2]), bold: true });
    else if (m[3] !== undefined || m[4] !== undefined) out.push({ text: plain(m[3] ?? m[4]), italic: true });
    else out.push({ text: plain(m[5]), href: m[6] });
    last = m.index! + m[0].length;
  }
  if (last < line.length) out.push({ text: line.slice(last) });
  return out.filter((x) => x.text);
}

/** The line as plain text (markers removed). */
export function plain(line: string): string {
  return inline(line).map((x) => x.text).join("");
}

export function percent(p: UpdateProgress | null): number | null {
  if (!p || p.stage !== "download" || !p.total) return null;
  return Math.max(0, Math.min(100, Math.round(((p.received ?? 0) / p.total) * 100)));
}

export const mb = (n: number | null | undefined) => ((n ?? 0) / 1_000_000).toFixed(1);
