import { fireEvent, render, screen, within } from "@testing-library/svelte";
import { describe, expect, it, vi } from "vitest";
import EpisodeView from "../lib/Episode.svelte";
import type { Episode } from "../lib/types";
import fixture from "./fixture-episode.json";

const ep = fixture as unknown as Episode;

describe("Episode view (fixture day 2026-11-27, fake provider)", () => {
  it("renders the journal structure", () => {
    const { container } = render(EpisodeView, { episode: ep });
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("The Byzantine Morning");
    expect(container.querySelector(".hero .eyebrow")?.textContent).toBe("Episode 1 · Friday, 27 November");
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
    expect(screen.getByRole("status").textContent).toContain("noir");
    expect((screen.getByRole("button", { name: "Coach" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("explains template episodes", () => {
    const t = { ...ep, validation_status: "template", model: "template", fallback_reason: "Ollama is not reachable" } as Episode;
    render(EpisodeView, { episode: t });
    expect(screen.getByText(/Template episode: Ollama is not reachable/)).toBeTruthy();
  });
});
