import { beforeEach, describe, expect, it } from "vitest";
import { savedMode, savedScroll, savedSettingsTab, saveMode, saveScroll, saveSettingsTab } from "../lib/remember";

beforeEach(() => { sessionStorage.clear(); localStorage.clear(); });

describe("remember where you were", () => {
  it("keeps the scroll position per episode for the session", () => {
    saveScroll("2026-12-10", 1234.4);
    saveScroll("2026-12-09", 600);
    expect(savedScroll("2026-12-10")).toBe(1234);
    expect(savedScroll("2026-12-09")).toBe(600);
    expect(savedScroll("2026-12-01")).toBe(0);
  });

  it("forgets a position near the top and the oldest ones beyond 200", () => {
    saveScroll("a", 900);
    saveScroll("a", 10);
    expect(savedScroll("a")).toBe(0);
    for (let i = 0; i < 205; i++) saveScroll(`e${i}`, 500);
    expect(savedScroll("e0")).toBe(0);
    expect(savedScroll("e204")).toBe(500);
  });

  it("restores the last mode tab and Settings section, ignoring unknown ones", () => {
    const modes = ["story", "data", "balance"] as const;
    expect(savedMode(modes, "story")).toBe("story");
    saveMode("data");
    expect(savedMode(modes, "story")).toBe("data");
    saveMode("gone");
    expect(savedMode(modes, "story")).toBe("story");
    expect(savedSettingsTab(["profile", "app"])).toBe("");
    saveSettingsTab("app");
    expect(savedSettingsTab(["profile", "app"])).toBe("app");
  });

  it("survives blocked or broken storage", () => {
    sessionStorage.setItem("pipestory.scroll", "not json");
    expect(savedScroll("x")).toBe(0);
    const get = Storage.prototype.getItem;
    Storage.prototype.getItem = () => { throw new Error("blocked"); };
    try {
      expect(savedMode(["story"] as const, "story")).toBe("story");
      expect(() => saveMode("data")).not.toThrow();
    } finally {
      Storage.prototype.getItem = get;
    }
  });
});
