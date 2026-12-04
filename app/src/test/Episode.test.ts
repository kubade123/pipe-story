import { fireEvent, render, screen, within } from "@testing-library/svelte";
import { describe, expect, it, vi } from "vitest";
import EpisodeView from "../lib/Episode.svelte";
import { setLang } from "../lib/i18n.svelte";
import type { Episode } from "../lib/types";
import fixture from "./fixture-episode.json";

const ep = fixture as unknown as Episode;

describe("Episode view (fixture day 2026-11-27, fake provider)", () => {
  it("renders the journal structure", () => {
    const { container } = render(EpisodeView, { episode: ep });
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("The Byzantine Morning");
    expect(container.querySelector(".hero .eyebrow")?.textContent).toMatch(/^Episode 1 · Friday, 27 November/);
    expect(container.querySelector(".dek")?.textContent).toContain("loses a morning to Reddit");
    expect(container.querySelector(".coldopen p")?.textContent).toMatch(/^At 10:31/);
    expect(container.querySelector(".prev")?.textContent).toContain("pilot");
    // cast with roles and appearance counts
    const cast = container.querySelector(".cast-list") as HTMLElement;
    expect(within(cast).getByText("main.rs")).toBeTruthy();
    expect(within(cast).getByText("The villain")).toBeTruthy();
    // day strip: stats and band
    expect(container.querySelector(".stats")?.textContent).toContain("9h 10m");
    expect(container.querySelectorAll(".band rect").length).toBeGreaterThan(5);
    // acts on the rail with times, highlights and receipt chips
    const acts = container.querySelectorAll(".chapter");
    expect(acts.length).toBe(6);
    expect([...acts].map((a) => a.querySelector(".when")?.textContent)).toEqual(["08:00", "10:31", "13:00", "17:45", "17:45", "23:30"]);
    expect(acts[1].querySelector("mark")?.textContent).toBe("7 pages on 5 sites");
    expect([...acts[1].querySelectorAll(".chip")].map((c) => c.textContent)).toEqual(["7 pages in 13m", "5 sites"]);
    expect(screen.getByText("Will main.rs survive the weekend?")).toBeTruthy();
    expect(screen.getByRole("complementary", { name: "What I've learned about you" }).querySelectorAll("li").length).toBe(2);
    expect(container.querySelector("footer")?.textContent).toContain("2026-11-27-ep01.md");
    // reduced motion / no IntersectionObserver in jsdom: every act is shown as read
    expect(container.querySelectorAll(".chapter.seen").length).toBe(6);
  });

  it("0.18: tells the person's own words, the lenses with their guesses marked, and the question", () => {
    const { container } = render(EpisodeView, { episode: ep });
    const words = container.querySelector('[data-testid="in-your-words"]') as HTMLElement;
    expect(words.querySelector("blockquote")?.textContent).toBe("“worth it”");
    expect(words.querySelector("figcaption")?.textContent).toContain("long lunch");
    const lenses = [...container.querySelectorAll(".lens")];
    expect(lenses.map((l) => l.getAttribute("data-lens"))).toEqual(["energy", "zoom_out"]);
    expect(lenses[0].querySelector(".kicker")?.textContent).toBe("Energy");
    // a guess is shown as a guess, and only where there is one
    expect(lenses[0].querySelector('[data-testid="lens-guess"]')?.textContent).toMatch(/^A guess: Maybe nobody asked/);
    expect(lenses[1].querySelector('[data-testid="lens-guess"]')).toBeNull();
    expect(container.querySelector('[data-testid="question"] p')?.textContent).toBe("When in the day do you feel most like yourself?");
    // order: story, own words, lenses, question, then next time
    const order = [".chapter", '[data-testid="in-your-words"]', ".lens", '[data-testid="question"]', ".next"].map((q) => container.querySelector(q)!);
    for (let i = 1; i < order.length; i++) expect(order[i - 1].compareDocumentPosition(order[i]) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("the side panel's labels follow the app's language; the lens text follows the story's", () => {
    setLang("id");
    try {
      const { container } = render(EpisodeView, { episode: { ...ep, soundtrack: { listened: "12m", top_artists: [], tracks: [{ start: "10:00", title: "Song", artist: null, app: "Spotify", device: "pc", minutes: 12, beat_id: null }] } } as unknown as Episode });
      const side = container.querySelector('[data-testid="episode-side"]') as HTMLElement;
      expect(side.querySelector(".lenses .sect")?.textContent).toBe("Cara lain melihat hari ini");
      expect(side.querySelector(".lens .kicker")?.textContent).toBe("Energi");
      expect(side.querySelector(".lens .lh")?.textContent).toBe("The afternoon carried you");
      expect(side.querySelector(".question .eyebrow")?.textContent).toBe("Satu pertanyaan untuk malam ini");
      expect(side.querySelector('[data-testid="soundtrack"]')?.textContent).toContain("Soundtrack hari ini");
    } finally {
      setLang("en");
    }
  });

  it("0.18: Go deeper asks for the long cut; the deeper episode offers the short one; quiet days offer neither", async () => {
    const onvoice = vi.fn();
    const r = render(EpisodeView, { episode: ep, onvoice });
    await fireEvent.click(screen.getByRole("button", { name: "Go deeper" }));
    expect(onvoice).toHaveBeenCalledWith("roast", "deep");
    await r.rerender({ episode: { ...ep, depth: "deep" } as Episode, onvoice });
    await fireEvent.click(screen.getByRole("button", { name: "Short version" }));
    expect(onvoice).toHaveBeenLastCalledWith("roast", "standard");
    await r.rerender({ episode: ep, onvoice, busyVoice: "roast", busyDeeper: true });
    expect(screen.getByRole("status").textContent).toContain("deeper cut");
    await r.rerender({ episode: { ...ep, quiet_day: true, can_go_deeper: false } as Episode, onvoice });
    expect(screen.queryByRole("button", { name: "Go deeper" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Short version" })).toBeNull();
  });

  it("voice switch asks for a regeneration and shows progress", async () => {
    const onvoice = vi.fn();
    const r = render(EpisodeView, { episode: ep, onvoice });
    const roast = screen.getByRole("button", { name: "Roast" });
    expect(roast.getAttribute("aria-pressed")).toBe("true");
    await fireEvent.click(roast);
    expect(onvoice).not.toHaveBeenCalled();
    await fireEvent.click(screen.getByRole("button", { name: "Noir" }));
    expect(onvoice).toHaveBeenCalledWith("noir");
    await r.rerender({ episode: ep, onvoice, busyVoice: "noir" });
    expect(screen.getByRole("status").textContent).toContain("Noir");
    expect((screen.getByRole("button", { name: "Coach" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("draws a polaroid per act from the generated cards (icon, favicon or monogram)", () => {
    const photos = [
      { beat_id: ep.acts[1].beat_id, kind: "tabs", source: "card", time: "10:31", big: "7 pages", caption: "7 pages, 5 sites",
        lines: [{ label: "reddit.com", icon: "data:image/png;base64,iVBORw0KGgo=", value: null }, { label: "news.ycombinator.com", icon: null, value: null }] },
      { beat_id: ep.acts[0].beat_id, kind: "focus", source: "card", time: "08:00", big: "2h 30m", caption: "2h 30m in VS Code", app: "Code.exe",
        lines: [{ label: "VS Code", icon: null, value: null }] },
    ];
    const { container } = render(EpisodeView, { episode: { ...ep, photos } as Episode });
    const acts = container.querySelectorAll(".chapter");
    const tabs = acts[1].querySelector('[data-testid="polaroid"]') as HTMLElement;
    expect(tabs.dataset.kind).toBe("tabs");
    expect(tabs.querySelector("figcaption")?.textContent).toBe("7 pages, 5 sites");
    expect(tabs.querySelector("img.ico")?.getAttribute("src")).toMatch(/^data:image\/png/);
    expect(tabs.querySelector(".mono")?.textContent).toBe("NE");
    expect(tabs.querySelector('[role="img"]')?.getAttribute("aria-label")).toContain("reddit.com");
    expect(acts[0].querySelector('[data-testid="polaroid"] .mono')?.textContent).toBe("VC");
    expect(container.querySelectorAll('[data-testid="polaroid"]').length).toBe(2);
  });

  it("links to the previous and next episodes", async () => {
    const onnav = vi.fn();
    const prev = { story_date: "2026-11-26", episode_no: 1, title: "Before", dek: "", date_label: "", voice: "roast", validation_status: "passed", markdown_path: "", file: "" } as const;
    const next = { ...prev, story_date: "2026-11-28", episode_no: 3, title: "After" };
    render(EpisodeView, { episode: ep, prev, next, onnav });
    const nav = screen.getByRole("navigation", { name: "Other episodes" });
    expect(nav.textContent).toContain("Before");
    await fireEvent.click(within(nav).getByText("After"));
    expect(onnav).toHaveBeenCalledWith("2026-11-28");
  });

  it("explains template episodes", () => {
    const t = { ...ep, validation_status: "template", model: "template", fallback_reason: "Ollama is not reachable" } as Episode;
    render(EpisodeView, { episode: t });
    expect(screen.getByText(/Template episode: Ollama is not reachable/)).toBeTruthy();
    expect(screen.getByText(/Written by the PipeStory template/)).toBeTruthy();
  });
});
