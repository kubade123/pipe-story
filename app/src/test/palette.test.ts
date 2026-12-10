import { describe, expect, it } from "vitest";
import { fold, itemScore, rank, wordScore, type PaletteItem } from "../lib/palette";

const item = (id: string, label: string, extra: Partial<PaletteItem> = {}): PaletteItem => ({ id, group: "action", label, run: () => {}, ...extra });

describe("palette ranking", () => {
  it("folds case and accents", () => {
    expect(fold("  Épisode  HARI ini ")).toBe("episode hari ini");
  });

  it("a word at the start beats a word inside, which beats letters in order", () => {
    expect(wordScore("run", "run episode now")).toBeGreaterThan(wordScore("run", "rerun episode"));
    expect(wordScore("rn", "run episode now")).toBeGreaterThan(0);
    expect(wordScore("rne", "run episode now")).toBeGreaterThan(0);
    expect(wordScore("rpe", "run episode now")).toBe(0); // too spread out
    expect(wordScore("pause", "lagu untuk kamu yang masih melek jam satu")).toBe(0);
    expect(wordScore("xyz", "run episode now")).toBe(0);
    expect(wordScore("r", "run")).toBeGreaterThan(0); // one letter: only as a prefix or inside
    expect(wordScore("x", "run")).toBe(0);
  });

  it("every typed word has to match", () => {
    const run = item("run", "Run episode now", { keywords: "build make" });
    expect(itemScore("run now", run)).toBeGreaterThan(0);
    expect(itemScore("run banana", run)).toBe(0);
    expect(itemScore("build", run)).toBeGreaterThan(0); // keywords count
  });

  it("puts the best match first and keeps the given order on ties", () => {
    const items = [
      item("a", "Pause tracking for 1 hour"),
      item("b", "Resume tracking"),
      item("c", "Pause tracking for 15 minutes"),
      item("d", "Open data folder"),
    ];
    expect(rank(items, "pause").map((i) => i.id)).toEqual(["a", "c"]);
    expect(rank(items, "resume")[0].id).toBe("b");
    expect(rank(items, "track").map((i) => i.id)).toEqual(["a", "b", "c"]);
    expect(rank(items, "zzz")).toEqual([]);
    expect(rank(items, "fldr")[0].id).toBe("d"); // letters in order
  });

  it("an exact label wins over a longer one that contains it", () => {
    const items = [item("long", "Settings: Storage and more"), item("exact", "Storage")];
    expect(rank(items, "storage")[0].id).toBe("exact");
  });

  it("finds an episode by its date or title", () => {
    const eps = [
      item("e1", "Ep. 3 · The quiet merge", { group: "episode", keywords: "2026-12-08 12-08" }),
      item("e2", "Ep. 4 · Friday deploy", { group: "episode", keywords: "2026-12-10 12-10" }),
    ];
    expect(rank(eps, "12-10").map((i) => i.id)).toEqual(["e2"]);
    expect(rank(eps, "deploy").map((i) => i.id)).toEqual(["e2"]);
    expect(rank(eps, "2026-12").map((i) => i.id)).toEqual(["e1", "e2"]);
  });

  it("with no query the groups come in a fixed order", () => {
    const items = [item("s", "S", { group: "settings" }), item("a", "A"), item("g", "G", { group: "go" }), item("e", "E", { group: "episode" })];
    expect(rank(items, "").map((i) => i.id)).toEqual(["g", "a", "e", "s"]);
  });
});
