import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({ momentSet: vi.fn(), momentMeme: vi.fn(), memeSave: vi.fn(), readShot: vi.fn(), readMyPhoto: vi.fn() }));
vi.mock("../lib/api", () => api);

import MomentLibrary from "../lib/MomentLibrary.svelte";
import { PAGE, filterMoments, monthsOf, onThisDay } from "../lib/momentLibrary";
import { MEME_H, MEME_W, memeLines, memeReady, memeText, pickMemePhoto } from "../lib/meme";
import type { Moment } from "../lib/types";

const M = (date: string, kind: Moment["kind"], title: string, extra: Partial<Moment> = {}): Moment => ({
  moment_id: `${date}-${kind}-0900`, story_date: date, kind, start: "09:00", end: "09:30", title, caption: `caption of ${title}`, score: 70, state: "auto", media: [], ...extra,
});
const LIST = [
  M("2026-11-29", "best", "Shipped before lunch"),
  M("2026-11-29", "funny", "Dua puluh tab", { start: "14:00", caption: "Anjir, café di tab ke-20" }),
  M("2026-10-30", "gaming", "Satu ronde lagi", { state: "starred" }),
  M("2026-10-02", "funny", "Old roast", { state: "discarded" }),
  M("2025-11-29", "learned", "Left join"),
];

describe("filterMoments", () => {
  it("is newest first and hides discarded by default", () => {
    const r = filterMoments(LIST);
    expect(r.map((m) => m.title)).toEqual(["Dua puluh tab", "Shipped before lunch", "Satu ronde lagi", "Left join"]);
    expect(filterMoments(LIST, { showDiscarded: true })).toHaveLength(5);
  });
  it("filters by kind, month and starred", () => {
    expect(filterMoments(LIST, { kind: "funny" }).map((m) => m.title)).toEqual(["Dua puluh tab"]);
    expect(filterMoments(LIST, { month: "2026-10" }).map((m) => m.title)).toEqual(["Satu ronde lagi"]);
    expect(filterMoments(LIST, { starredOnly: true }).map((m) => m.title)).toEqual(["Satu ronde lagi"]);
    expect(filterMoments(LIST, { kind: "funny", showDiscarded: true })).toHaveLength(2);
  });
  it("searches title and caption, ignoring case and accents, all words", () => {
    expect(filterMoments(LIST, { q: "CAFE" }).map((m) => m.title)).toEqual(["Dua puluh tab"]);
    expect(filterMoments(LIST, { q: "caption shipped" }).map((m) => m.title)).toEqual(["Shipped before lunch"]);
    expect(filterMoments(LIST, { q: "nothing here" })).toEqual([]);
  });
  it("lists the months and the same day in earlier years", () => {
    expect(monthsOf(LIST)).toEqual(["2026-11", "2026-10", "2025-11"]);
    const r = onThisDay(LIST, "2026-11-29");
    expect(r.map((x) => [x.moment.title, x.yearsAgo])).toEqual([["Left join", 1]]);
    expect(onThisDay(LIST, "2026-03-01")).toEqual([]);
  });
});

describe("meme text", () => {
  it("is capitals, one line of space, nothing markup-like, at most 48 characters", () => {
    expect(memeText("  halo\n  <b>dunia</b> ")).toBe("HALO B DUNIA /B");
    expect(memeText("x".repeat(80))).toHaveLength(48);
    expect(memeReady("ok", "")).toBe(false);
    expect(memeReady("Top", "Bottom")).toBe(true);
  });
  it("cuts too-long text at a word with an ellipsis, never mid-word", () => {
    const t = memeText("lo buka dua puluh tab buat nyari satu jawaban doang");
    expect(t).toBe("LO BUKA DUA PULUH TAB BUAT NYARI SATU JAWABAN…");
    expect(t.length).toBeLessThanOrEqual(48);
    expect(memeText("a short line")).toBe("A SHORT LINE");
    expect(memeText("x".repeat(80))).toBe("x".repeat(47).toUpperCase() + "…");
  });
  it("fits long text into at most three lines", () => {
    const r = memeLines("lo buka dua puluh tab buat nyari satu jawaban doang");
    expect(r.lines.length).toBeLessThanOrEqual(3);
    expect(r.size).toBeGreaterThanOrEqual(30);
  });
  it("always fits the card: at most 3 lines, each inside the width, both blocks inside the height", () => {
    for (const text of ["x", "lo buka dua puluh tab buat nyari satu jawaban doang", "W".repeat(48), "satu dua tiga empat lima enam tujuh delapan sembilan", "A ".repeat(24)]) {
      const r = memeLines(text);
      expect(r.lines.length).toBeLessThanOrEqual(3);
      for (const l of r.lines) expect(l.length * r.size * 0.7).toBeLessThanOrEqual(MEME_W - 60 + r.size);
      expect(2 * (r.lines.length * r.size * 1.05 + 30)).toBeLessThan(MEME_H);
    }
  });
  it("shows a picture only when the pipeline says it is safe; otherwise none (plain background)", () => {
    const a = { beat_id: "b1", shot_id: "s1", image: "shots/a.png" };
    const b = { beat_id: "b2", photo_id: "p1", image: "p.jpg" };
    expect(pickMemePhoto([a, b], { s1: false, p1: true })).toBe(b);
    expect(pickMemePhoto([a, b], { s1: false, p1: false })).toBeNull();
    expect(pickMemePhoto([a], {})).toBeNull();
  });
});

describe("Moments page", () => {
  beforeEach(() => Object.values(api).forEach((f) => f.mockReset()));
  const show = (list = LIST) => render(MomentLibrary, { load: async () => list, today: "2026-11-29" });

  it("shows the grid, the on-this-day strip and filters it", async () => {
    show();
    expect(await screen.findByTestId("on-this-day")).toBeTruthy();
    expect(screen.getByTestId("lib-count").textContent).toBe("4 moments");
    expect(screen.getAllByTestId("lib-moment").filter((e) => !e.closest("[data-testid=on-this-day]"))).toHaveLength(4);
    await fireEvent.input(screen.getByTestId("lib-search"), { target: { value: "ronde" } });
    await waitFor(() => expect(screen.getByTestId("lib-count").textContent).toBe("1 moment"));
    await fireEvent.input(screen.getByTestId("lib-search"), { target: { value: "zzz" } });
    expect(await screen.findByTestId("lib-none")).toBeTruthy();
  });

  it("pages a long list", async () => {
    const many = Array.from({ length: PAGE + 5 }, (_, i) => M(`2026-0${(i % 9) + 1}-${String((i % 27) + 1).padStart(2, "0")}`, "best", `T${i}`, { moment_id: `id-${i}` }));
    show(many);
    await screen.findByTestId("lib-count");
    expect(screen.getAllByTestId("lib-moment")).toHaveLength(PAGE);
    await fireEvent.click(screen.getByRole("button", { name: "Show more" }));
    expect(screen.getAllByTestId("lib-moment")).toHaveLength(PAGE + 5);
  });

  it("opens a moment, stars it and makes a meme with a plain background for private text", async () => {
    api.momentSet.mockResolvedValue({ ok: true });
    api.momentMeme.mockResolvedValue({ ok: true, top: "Dua puluh tab", bottom: "Nol progress", source: "narrator", photos: { s1: false } });
    const shot = { beat_id: "b1", kind: "shot", source: "shot", time: "14:00", big: "", lines: [], caption: "", image: "shots/a.png", shot_id: "s1" } as const;
    const withShot = [M("2026-11-28", "funny", "Funny one", { media: [{ type: "photo", photo: { ...shot, lines: [] } }] })];
    const onopen = vi.fn();
    render(MomentLibrary, { load: async () => withShot, today: "2026-11-29", onopen });
    await fireEvent.click((await screen.findAllByTestId("lib-moment"))[0]);
    expect(screen.getByTestId("moment-detail")).toBeTruthy();
    await fireEvent.click(screen.getByRole("button", { name: /Star this moment/ }));
    await waitFor(() => expect(api.momentSet).toHaveBeenCalledWith("2026-11-28-funny-0900", "starred"));
    await fireEvent.click(screen.getByRole("button", { name: "Open the episode" }));
    expect(onopen).toHaveBeenCalledWith("2026-11-28");
    await fireEvent.click(screen.getByRole("button", { name: "Make a meme" }));
    expect(await screen.findByTestId("meme-plain")).toBeTruthy(); // the screenshot had private text: no picture
    expect((screen.getByTestId("meme-top") as HTMLInputElement).value).toBe("Dua puluh tab");
    expect(screen.getByTestId("meme-svg").textContent).toContain("DUA PULUH TAB");
    expect(screen.getByTestId("meme-svg").querySelector("image")).toBeNull();
  });

  it("says so when there are no moments yet", async () => {
    show([]);
    expect(await screen.findByTestId("lib-empty")).toBeTruthy();
  });
});
