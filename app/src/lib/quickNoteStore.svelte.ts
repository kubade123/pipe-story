// The quick note (0.24): the system-wide shortcut that opens a small always-on-top note window
// (src-tauri/src/quicknote.rs registers it; Settings > App changes it or turns it off).
import { inTauri } from "./api";

export const DEFAULT_HOTKEY = "Ctrl+Alt+N";

/** What the app knows about the shortcut: the saved setting and, when the system refused it, why. */
export const quicknote = $state({ enabled: true, hotkey: DEFAULT_HOTKEY, error: "" });

/** [quicknote] from the settings values (older files have none: on, Ctrl+Alt+N). */
export function applyQuicknoteSetting(v: { enabled?: boolean; hotkey?: string } | undefined) {
  quicknote.enabled = v?.enabled !== false;
  quicknote.hotkey = v?.hotkey || DEFAULT_HOTKEY;
}

/** Closes the quick-note window (the Rust side owns it). */
export async function closeQuickNote(): Promise<void> {
  if (inTauri()) {
    const core = await import("@tauri-apps/api/core");
    await core.invoke("close_quicknote");
  } else {
    window.close();
  }
}

const MODS: ["ctrlKey" | "altKey" | "shiftKey" | "metaKey", string][] = [["ctrlKey", "Ctrl"], ["altKey", "Alt"], ["shiftKey", "Shift"], ["metaKey", "Super"]];

/** The shortcut a key press describes, as Settings stores it ("Ctrl+Alt+N"), or null while it is
 *  only modifiers or has no Ctrl, Alt or Win (a bare letter would fire while you type). */
export function hotkeyFromEvent(e: Pick<KeyboardEvent, "code" | "key" | "ctrlKey" | "altKey" | "shiftKey" | "metaKey">): string | null {
  const m = /^Key([A-Z])$/.exec(e.code) ?? /^Digit(\d)$/.exec(e.code) ?? /^Numpad(\d)$/.exec(e.code);
  const f = /^F([1-9]|1\d|2[0-4])$/.exec(e.code);
  const key = m ? m[1] : f ? `F${f[1]}` : e.code === "Space" ? "Space" : null;
  if (!key) return null;
  const mods = MODS.filter(([k]) => e[k]).map(([, n]) => n);
  if (!mods.some((x) => x === "Ctrl" || x === "Alt" || x === "Super")) return null;
  return [...mods, key].join("+");
}

/** Does it look like a shortcut Settings can save? (the pipeline checks again: settings.clean_hotkey) */
export function validHotkey(s: string): boolean {
  const parts = s.split("+");
  const key = parts.pop() ?? "";
  return (
    parts.length > 0 &&
    new Set(parts).size === parts.length &&
    parts.every((p) => ["Ctrl", "Alt", "Shift", "Super"].includes(p)) &&
    parts.some((p) => p !== "Shift") &&
    /^(?:[A-Z0-9]|F(?:[1-9]|1\d|2[0-4])|Space)$/.test(key)
  );
}
