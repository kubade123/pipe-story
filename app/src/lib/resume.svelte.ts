// "Where you left off" (Terakhir lo di sini): the Home card with the last hour of the last
// active day. The pipeline builds it (`pipestory resume`, local, scrubbed, denylists applied);
// here: the on/off setting and "close for today" (kept in this webview, a per-PC preference)
// and the Open buttons (the app opens things only when a button is clicked).
import { cli, inTauri } from "./api";

export interface ResumeItem { kind: "project" | "file"; name: string; app: string; path?: string }
export interface ResumeSite { domain: string; title: string; url: string }
export interface ResumeCardData {
  show: boolean;
  today: string;
  /** the last active story day and the local time its activity ended */
  date?: string;
  ended?: string;
  items?: ResumeItem[];
  sites?: ResumeSite[];
  apps?: { key: string; name: string }[];
  next_time?: string | null;
}

const ON_KEY = "pipestory.resume.on";
const DISMISS_KEY = "pipestory.resume.dismissed";

function read(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}
function write(key: string, v: string): void {
  try {
    localStorage.setItem(key, v);
  } catch {
    /* storage may be unavailable: it lasts until the app closes */
  }
}

export const resumePrefs = $state({ on: read(ON_KEY) !== "0", dismissed: read(DISMISS_KEY) ?? "" });

export function setResumeOn(on: boolean): void {
  resumePrefs.on = on;
  write(ON_KEY, on ? "1" : "0");
}

/** "Close for today": hidden until the next story day. */
export function dismissResume(today: string): void {
  resumePrefs.dismissed = today;
  write(DISMISS_KEY, today);
}

/** Shown when it is on, has something to show and was not closed on this story day. */
export function resumeVisible(card: ResumeCardData | null, prefs: { on: boolean; dismissed: string }): boolean {
  return !!card && card.show && prefs.on && prefs.dismissed !== card.today;
}

export const resumeCard = async (): Promise<ResumeCardData> => (await cli<ResumeCardData>(["resume"])).data;

/** Open a web address in the default browser, or a file/folder in its default app. */
export async function openTarget(kind: "url" | "path", target: string): Promise<void> {
  if (inTauri()) {
    const core = await import("@tauri-apps/api/core");
    await core.invoke("open_target", { kind, target });
  } else if (kind === "url") {
    window.open(target, "_blank", "noopener");
  }
}
