import { render } from "@testing-library/svelte";
import { describe, expect, it } from "vitest";
import EpisodeView from "../lib/Episode.svelte";
import FeedCard from "../lib/FeedCard.svelte";
import { setLang } from "../lib/i18n.svelte";
import Poster from "../lib/Poster.svelte";
import { GENRES, credits, fitTitle, wrap } from "../lib/poster";
import type { Episode, IndexEntry } from "../lib/types";
import fixture from "./fixture-episode.json";

const ep = fixture as unknown as Episode;
const cast = [
  { name: "You", role: "hero" as const },
  { name: "ClickHouse", role: "villain" as const },
  { name: "Spotify", role: "temptation" as const },
  { name: "Slack", role: "sidekick" as const },
];

describe("poster episode (0.24)", () => {
  it("credits line from the cast, in both languages", () => {
    expect(credits(cast, "en")).toBe("Starring You, with ClickHouse as the villain, Spotify as the temptation");
    expect(credits([{ name: "Lo", role: "hero" }, { name: "ClickHouse", role: "villain" }], "id")).toBe("Dibintangi Lo, dengan ClickHouse sebagai villain");
    expect(credits([{ name: "You", role: "hero" }], "en")).toBe("Starring You");
  });

  it("wraps and fits long titles without losing words in the middle", () => {
    expect(wrap("one two three four five six", 9, 5)).toEqual(["one two", "three", "four five", "six"]);
    const cut = wrap("alpha beta gamma delta epsilon zeta", 10, 2);
    expect(cut.length).toBe(2);
    expect(cut[1].endsWith("…")).toBe(true);
    const f = fitTitle("A very long title that goes on and on across the poster", 500, 4, 0.6, 92, 40);
    expect(f.lines.length).toBeLessThanOrEqual(4);
    expect(f.size).toBeGreaterThanOrEqual(40);
  });

  it("draws every genre with its own badge, the title, the tagline and the credits", () => {
    for (const g of GENRES) {
      const { container, unmount } = render(Poster, { poster: { genre: g, tagline: "A tagline for the poster" }, title: "The Byzantine Morning", episodeNo: 3, dateLabel: "Friday, 27 November", cast, uid: g });
      const svg = container.querySelector("svg")!;
      expect(svg.getAttribute("data-genre")).toBe(g);
      const text = svg.textContent ?? "";
      expect(text).toContain("A tagline for the poster");
      expect(text.toLowerCase().replace(/\s/g, "")).toContain("thebyzantinemorning");
      expect(text).toContain("Episode 3 · Friday, 27 November");
      expect(text).toContain("Starring You");
      unmount();
    }
  });

  it("with a picture it is blurred and toned (never readable), without one it is the genre's colours", () => {
    const a = render(Poster, { poster: { genre: "action", tagline: "x" }, title: "T", episodeNo: 1, src: "data:image/png;base64,AAAA" });
    expect(a.container.querySelector("image")?.getAttribute("filter")).toMatch(/url\(#.*duo\)/);
    expect(a.container.querySelector("feGaussianBlur")?.getAttribute("stdDeviation")).toBe("16");
    a.unmount();
    const b = render(Poster, { poster: { genre: "action", tagline: "x" }, title: "T", episodeNo: 1 });
    expect(b.container.querySelector("image")).toBeNull();
  });

  it("follows the story's language", () => {
    setLang("id");
    try {
      const { container } = render(Poster, { poster: { genre: "comedy", tagline: "Fokus itu kata yang berat." }, title: "Judul", episodeNo: 2, cast, lang: "id" });
      expect(container.querySelector("svg")?.textContent).toContain("Komedi");
      expect(container.querySelector("svg")?.textContent).toContain("Dibintangi");
    } finally {
      setLang("en");
    }
  });

  it("the episode page shows the poster on top and it collapses", async () => {
    const withPoster = { ...ep, poster: { genre: "thriller", tagline: "Some days fight back." } } as Episode;
    const { container } = render(EpisodeView, { episode: withPoster });
    const panel = container.querySelector('[data-testid="poster-panel"]')!;
    expect(panel).toBeTruthy();
    expect(panel.querySelector('[data-testid="poster"]')?.getAttribute("data-genre")).toBe("thriller");
    // above the title
    expect(panel.compareDocumentPosition(container.querySelector("h1")!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    (panel.querySelector('[data-testid="poster-toggle"]') as HTMLButtonElement).click();
    await Promise.resolve();
    await new Promise((r) => setTimeout(r, 0));
    expect(container.querySelector('[data-testid="poster-panel"] [data-testid="poster"]')).toBeNull();
  });

  it("an episode with no genre shows no poster (and nothing breaks)", () => {
    const { container } = render(EpisodeView, { episode: ep });
    expect(container.querySelector('[data-testid="poster-panel"]')).toBeNull();
  });

  it("the feed card's thumbnail is the poster when the episode has a genre", () => {
    const e = { story_date: "2026-11-27", episode_no: 4, title: "Three Meetings", dek: "d", date_label: "x", voice: "roast", validation_status: "passed", markdown_path: "", file: "", poster: { genre: "horror", tagline: "t" } } as IndexEntry;
    const { container } = render(FeedCard, { e, onopen: () => {} });
    expect(container.querySelector('[data-testid="thumb"] svg')?.getAttribute("data-genre")).toBe("horror");
    const plain = render(FeedCard, { e: { ...e, poster: null }, onopen: () => {} });
    expect(plain.container.querySelector('[data-testid="thumb"] svg')).toBeNull();
  });
});
