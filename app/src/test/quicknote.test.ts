import { describe, expect, it } from "vitest";
import { applyQuicknoteSetting, DEFAULT_HOTKEY, hotkeyFromEvent, quicknote, validHotkey } from "../lib/quickNoteStore.svelte";

const press = (code: string, mods: Partial<Record<"ctrlKey" | "altKey" | "shiftKey" | "metaKey", boolean>> = {}) =>
  hotkeyFromEvent({ code, key: "", ctrlKey: false, altKey: false, shiftKey: false, metaKey: false, ...mods });

describe("quick note shortcut", () => {
  it("builds the shortcut from a key press, modifiers in a fixed order", () => {
    expect(press("KeyN", { altKey: true, ctrlKey: true })).toBe("Ctrl+Alt+N");
    expect(press("Digit7", { ctrlKey: true, shiftKey: true })).toBe("Ctrl+Shift+7");
    expect(press("F9", { altKey: true })).toBe("Alt+F9");
    expect(press("Space", { metaKey: true })).toBe("Super+Space");
  });

  it("needs Ctrl, Alt or Win (a bare letter or Shift alone would fire while typing)", () => {
    expect(press("KeyN")).toBeNull();
    expect(press("KeyN", { shiftKey: true })).toBeNull();
    expect(press("ControlLeft", { ctrlKey: true })).toBeNull();
    expect(press("Enter", { ctrlKey: true })).toBeNull();
  });

  it("validHotkey matches what the pipeline accepts", () => {
    expect(validHotkey(DEFAULT_HOTKEY)).toBe(true);
    expect(validHotkey("Ctrl+Shift+F12")).toBe(true);
    for (const bad of ["", "N", "Shift+N", "Ctrl+", "Ctrl+Ctrl+N", "ctrl+n", "Ctrl+Alt+Enter"]) expect(validHotkey(bad), bad).toBe(false);
  });

  it("older settings files have no [quicknote]: on, Ctrl+Alt+N; a saved choice is kept", () => {
    applyQuicknoteSetting(undefined);
    expect(quicknote).toMatchObject({ enabled: true, hotkey: "Ctrl+Alt+N" });
    applyQuicknoteSetting({ enabled: false, hotkey: "Alt+J" });
    expect(quicknote).toMatchObject({ enabled: false, hotkey: "Alt+J" });
  });
});
