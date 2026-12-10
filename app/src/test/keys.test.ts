import { afterEach, describe, expect, it } from "vitest";
import { keyAction, modalOpen } from "../lib/keys";

const ev = (key: string, extra: Record<string, unknown> = {}) => ({
  key, ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, target: document.body, defaultPrevented: false, isComposing: false, ...extra,
}) as Parameters<typeof keyAction>[0];
const reader = { reader: true, overlay: false };

afterEach(() => { document.body.innerHTML = ""; });

describe("keyboard shortcuts", () => {
  it("Ctrl+K opens the palette, even while typing", () => {
    document.body.innerHTML = `<input id="i">`;
    expect(keyAction(ev("k", { ctrlKey: true, target: document.getElementById("i") }), reader)).toBe("palette");
    expect(keyAction(ev("K", { metaKey: true }), { reader: false, overlay: true })).toBe("palette");
    expect(keyAction(ev("k", { ctrlKey: true, shiftKey: true }), reader)).toBeNull();
  });

  it("arrows and Esc move between episodes only on an episode page", () => {
    expect(keyAction(ev("ArrowLeft"), reader)).toBe("prev");
    expect(keyAction(ev("ArrowRight"), reader)).toBe("next");
    expect(keyAction(ev("Escape"), reader)).toBe("back");
    expect(keyAction(ev("ArrowLeft"), { reader: false, overlay: false })).toBeNull();
    expect(keyAction(ev("Escape"), { reader: false, overlay: false })).toBeNull();
  });

  it("does not steal keys while typing or from controls that use the arrows", () => {
    document.body.innerHTML = `<input id="a"><textarea id="b"></textarea><select id="c"></select><div contenteditable="true" id="d"><b id="d2">x</b></div>
      <div role="tablist"><button role="tab" id="e">Story</button></div><input type="range" id="f"><audio id="g"></audio>`;
    for (const id of ["a", "b", "c", "d2", "e", "f", "g"]) {
      const target = document.getElementById(id);
      expect(keyAction(ev("ArrowLeft", { target }), reader), id).toBeNull();
      expect(keyAction(ev("Escape", { target }), reader), id).toBeNull();
      expect(keyAction(ev("?", { target, shiftKey: true }), reader), id).toBeNull();
    }
  });

  it("leaves modified keys, handled keys, composing and open dialogs alone", () => {
    expect(keyAction(ev("ArrowLeft", { altKey: true }), reader)).toBeNull(); // browser back
    expect(keyAction(ev("ArrowRight", { shiftKey: true }), reader)).toBeNull(); // selecting text
    expect(keyAction(ev("Escape", { defaultPrevented: true }), reader)).toBeNull();
    expect(keyAction(ev("ArrowLeft", { isComposing: true }), reader)).toBeNull();
    expect(keyAction(ev("ArrowLeft"), { reader: true, overlay: true })).toBeNull();
    document.body.innerHTML = `<div role="dialog" aria-modal="true"></div>`;
    expect(modalOpen()).toBe(true);
    expect(keyAction(ev("Escape"), reader)).toBeNull(); // the photo viewer closes itself
    expect(keyAction(ev("ArrowRight"), reader)).toBeNull();
  });

  it("? opens the help anywhere outside a field", () => {
    expect(keyAction(ev("?", { shiftKey: true }), { reader: false, overlay: false })).toBe("help");
    expect(keyAction(ev("?", { shiftKey: true }), { reader: false, overlay: true })).toBeNull();
  });
});
