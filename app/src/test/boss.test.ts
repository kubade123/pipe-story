// Weekly boss fight: the side-panel card and the Home card render the pipeline's facts.
import { render, screen, within } from "@testing-library/svelte";
import { describe, expect, it, vi } from "vitest";
import type { BossState, Episode } from "../lib/types";
import fixture from "./fixture-episode.json";

const api = vi.hoisted(() => ({
  onThisDay: vi.fn(async () => []),
  getStars: vi.fn(async () => ({ episode: false, acts: [] })),
  listNotes: vi.fn(async () => []),
  onAppEvent: vi.fn(async () => () => {}),
}));
vi.mock("../lib/api", () => api);

import BossHome from "../lib/BossHome.svelte";
import EpisodeView from "../lib/Episode.svelte";

const boss = (over: Partial<BossState> = {}, lines: BossState["today"]["lines"] = []): BossState => ({
  boss: { cast_id: "domain:youtube.com", kind: "domain", ref: "youtube.com", name: "YouTube" },
  hp: 62, max_hp: 100, week_start: "2026-11-23", week_end: "2026-11-29", result: null,
  today: { damage: 20, heal: 5, lines }, ...over,
});

describe("Boss card", () => {
  const withBoss = (b: BossState) => ({ ...(structuredClone(fixture) as unknown as Episode), boss: b });

  it("shows the boss, HP and today's hits and heals with times", () => {
    render(EpisodeView, { episode: withBoss(boss({}, [
      { kind: "hit", hp: 10, time: "09:00", minutes: 60, what: "VS Code" },
      { kind: "bonus", hp: 10, time: "14:00", minutes: 0, what: "push" },
      { kind: "heal", hp: 5, time: "15:00", minutes: 20, what: "YouTube" },
    ])) });
    const card = screen.getByTestId("boss-card");
    expect(within(card).getByTestId("boss-hp").textContent).toBe("62 / 100 HP");
    expect(card.textContent).toContain("YouTube");
    const rows = within(card).getAllByRole("listitem").map((r) => r.textContent?.replace(/\s+/g, " ").trim());
    expect(rows).toEqual(["09:0060 min in VS Code: −10 HP", "14:00Pushed code: −10 HP", "15:0020 min down a rabbit hole: +5 HP"]);
  });

  it("says so in one line on a quiet day", () => {
    render(EpisodeView, { episode: withBoss(boss()) });
    expect(screen.getByTestId("boss-quiet").textContent).toContain("Quiet day");
  });

  it("shows the weekly result with the final HP", () => {
    render(EpisodeView, { episode: withBoss(boss({ hp: 0, result: "won" })) });
    expect(screen.getByTestId("boss-result").textContent).toContain("Boss defeated!");
    expect(screen.getByTestId("boss-result").textContent).toContain("Final HP: 0");
  });

  it("is absent without a boss", () => {
    render(EpisodeView, { episode: fixture as unknown as Episode });
    expect(screen.queryByTestId("boss-card")).toBeNull();
  });
});

describe("Boss on Home", () => {
  it("shows the current HP, or the result", () => {
    const { unmount } = render(BossHome, { boss: { name: "YouTube", cast_id: "domain:youtube.com", hp: 62, result: null } });
    expect(screen.getByTestId("boss-home").textContent).toContain("62 HP left");
    unmount();
    render(BossHome, { boss: { name: "YouTube", cast_id: "domain:youtube.com", hp: 30, result: "fled" } });
    expect(screen.getByTestId("boss-home").textContent).toContain("Boss got away...");
  });
});
