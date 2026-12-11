// Remembers where you were: the scroll position of each episode (this session), and the
// last mode tab and Settings section (kept between launches). Storage can be blocked, so
// every access is guarded and nothing depends on it.

const SCROLL = "pipestory.scroll";
const MODE = "pipestory.mode";
const SETTINGS_TAB = "pipestory.settingsTab";
const MAX_EPISODES = 200;

function read(store: "session" | "local", key: string): string | null {
  try { return (store === "session" ? sessionStorage : localStorage).getItem(key); } catch { return null; }
}
function write(store: "session" | "local", key: string, value: string) {
  try { (store === "session" ? sessionStorage : localStorage).setItem(key, value); } catch { /* storage may be unavailable */ }
}

function scrolls(): Record<string, number> {
  try {
    const v = JSON.parse(read("session", SCROLL) ?? "{}");
    return v && typeof v === "object" && !Array.isArray(v) ? v : {};
  } catch {
    return {};
  }
}

export function saveScroll(id: string, y: number) {
  if (!id) return;
  const all = scrolls();
  delete all[id]; // re-insert: the newest are last
  if (y > 40) all[id] = Math.round(y);
  const keys = Object.keys(all);
  for (const k of keys.slice(0, Math.max(0, keys.length - MAX_EPISODES))) delete all[k];
  write("session", SCROLL, JSON.stringify(all));
}

export function savedScroll(id: string): number {
  const y = scrolls()[id];
  return typeof y === "number" && y > 0 ? y : 0;
}

export function savedMode<T extends string>(allowed: readonly T[], fallback: T): T {
  const m = read("local", MODE);
  return (allowed as readonly string[]).includes(m ?? "") ? (m as T) : fallback;
}
export const saveMode = (mode: string) => write("local", MODE, mode);

export function savedSettingsTab<T extends string>(allowed: readonly T[]): T | "" {
  const m = read("local", SETTINGS_TAB);
  return (allowed as readonly string[]).includes(m ?? "") ? (m as T) : "";
}
export const saveSettingsTab = (tab: string) => write("local", SETTINGS_TAB, tab);
