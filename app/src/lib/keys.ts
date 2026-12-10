// Keyboard shortcuts of the shell (Ctrl+K palette, ? help, Left/Right between episodes,
// Esc back). One pure function decides what a key press means, so it can be tested and
// never steals a key while you type.

export type KeyAction = "palette" | "help" | "prev" | "next" | "back" | null;

/** Typing in a field, or using a control that owns the arrow keys (tabs, sliders, players). */
export function ownsKeys(el: EventTarget | null): boolean {
  const e = el as HTMLElement | null;
  if (!e || typeof e.closest !== "function") return false;
  if (e.isContentEditable) return true;
  return !!e.closest("input, textarea, select, audio, video, [contenteditable='true'], [role='tab'], [role='slider'], [role='listbox'], [role='textbox']");
}

export interface KeyContext {
  /** an episode page is open */
  reader: boolean;
  /** the palette or the help overlay is open: they handle their own keys */
  overlay: boolean;
}

/** A modal dialog (photo viewer, settings side panel) is open and owns Esc and the arrows. */
export function modalOpen(doc: Document = document): boolean {
  return !!doc.querySelector("[aria-modal='true'], dialog[open]");
}

export function keyAction(
  e: Pick<KeyboardEvent, "key" | "ctrlKey" | "metaKey" | "altKey" | "shiftKey" | "target" | "defaultPrevented" | "isComposing">,
  ctx: KeyContext,
): KeyAction {
  if (e.isComposing) return null;
  if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "k") return "palette";
  if (ctx.overlay || e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey) return null;
  if (ownsKeys(e.target)) return null;
  if (e.key === "?") return "help";
  if (!ctx.reader || e.shiftKey || modalOpen()) return null;
  if (e.key === "ArrowLeft") return "prev";
  if (e.key === "ArrowRight") return "next";
  if (e.key === "Escape") return "back";
  return null;
}
