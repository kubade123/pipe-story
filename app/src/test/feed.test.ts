import { describe, expect, it } from "vitest";
import { castOf, episodesWith, isoWeek, readMinutes, sameWeek, searchEpisodes, storytellerMark, weekBars, weekStart } from "../lib/feed";
import type { IndexEntry, Role } from "../lib/types";

const ep = (d: string, n: number, cast: [string, string, string][], extra: Partial<IndexEntry> = {}): IndexEntry => ({
  story_date: d, episode_no: n, title: `Day ${n}`, dek: "a dek", date_label: d, voice: "roast", validation_status: "passed", markdown_path: "", file: "",
  cast: cast.map(([cast_id, name, role]) => ({ cast_id, name, role: role as Role })),
  ...extra,
});
// newest first, like episodes/index.json
const INDEX = [
  ep("2026-11-29", 3, [["app:code", "VS Code", "sidekick"], ["file:model.py", "model.py", "villain"]], { screen_min: 360 }),
  ep("2026-11-28", 2, [["app:code", "VS Code", "sidekick"], ["domain:wiki", "en.wikipedia.org", "temptation"]], { screen_min: 262, quiet_day: false }),
  ep("2026-11-24", 1, [["app:code", "VS Code", "villain"], ["file:model.py", "model.py", "villain"]], { screen_min: 41, quiet_day: true, soul_name: "Mbak Senja", voice: "mbak-senja" }),
];

describe("feed helpers (0.9)", () => {
  it("castOf: recurring cast, most episodes first, its usual role, fresh when in the newest episode", () => {
    const c = castOf(INDEX);
    expect(c.map((x) => [x.name, x.episodes, x.role, x.fresh])).toEqual([
      ["VS Code", 3, "sidekick", true],
      ["model.py", 2, "villain", true],
      ["en.wikipedia.org", 1, "temptation", false],
    ]);
    expect(castOf(INDEX, 1)).toHaveLength(1);
    expect(episodesWith(INDEX, "file:model.py").map((e) => e.episode_no)).toEqual([3, 1]);
  });

  it("searchEpisodes: every word must match title, storyteller or cast", () => {
    expect(searchEpisodes(INDEX, "wikipedia").map((e) => e.episode_no)).toEqual([2]);
    expect(searchEpisodes(INDEX, "senja model").map((e) => e.episode_no)).toEqual([1]);
    expect(searchEpisodes(INDEX, "  ")).toEqual([]);
  });

  it("weeks: Monday start, ISO week number, the 7 bars and this week's episodes", () => {
    expect(weekStart("2026-11-29")).toBe("2026-11-23");
    expect(weekStart("2026-11-23")).toBe("2026-11-23");
    expect(isoWeek("2026-11-27")).toEqual([2026, 48]);
    expect(isoWeek("2027-01-01")).toEqual([2026, 53]);
    const bars = weekBars(INDEX, "2026-11-29");
    expect(bars.map((b) => b.min)).toEqual([null, 41, null, null, null, 262, 360]);
    expect(bars[1].quiet).toBe(true);
    expect(sameWeek(INDEX, "2026-11-28").map((e) => e.episode_no)).toEqual([1, 2, 3]);
  });

  it("storytellerMark and readMinutes", () => {
    expect(storytellerMark("roast")).toEqual({ letters: "R", cls: "v-roast" });
    expect(storytellerMark("mbak-senja", "Mbak Senja")).toEqual({ letters: "MS", cls: "v-custom" });
    expect(readMinutes(["word ".repeat(700)])).toBe(3);
    expect(readMinutes([""])).toBe(1);
  });
});
