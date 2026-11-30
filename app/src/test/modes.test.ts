import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { createRawSnippet } from "svelte";
import { beforeEach, describe, expect, it, vi } from "vitest";
import data from "../../public/demo/modes/2026-11-27.data.json";
import portfolio from "../../public/demo/modes/2026-11-27.portfolio.json";
import learner28 from "../../public/demo/modes/2026-11-28.learner.json";
import balance from "../../public/demo/modes/2026-11-27.balance.json";

const api = vi.hoisted(() => ({ modeShow: vi.fn(), modeRegenerate: vi.fn(), modeList: vi.fn(), portfolioDecide: vi.fn(), portfolioRollup: vi.fn(), learnerAnswer: vi.fn() }));
vi.mock("../lib/modes/api", () => api);

import DayView from "../lib/DayView.svelte";
import { setLang, t, tl } from "../lib/i18n.svelte";
import type { ModePage, PageMode } from "../lib/modes/types";

const story = createRawSnippet(() => ({ render: () => "<p data-testid='story'>The story</p>" }));
const pages: Record<string, unknown> = { data, portfolio, balance, learner: learner28 };
const load = (d: string, m: PageMode) => Promise.resolve(structuredClone(pages[m]) as ModePage);

describe("episode modes (M7)", () => {
  beforeEach(() => Object.values(api).forEach((f) => f.mockReset()));

  it("story first, then each tab loads its page; arrow keys move between tabs", async () => {
    const loader = vi.fn(load);
    render(DayView, { date: "2026-11-27", story, load: loader });
    expect(screen.getByTestId("story")).toBeTruthy();
    expect(loader).not.toHaveBeenCalled(); // nothing is built until a tab is opened
    await fireEvent.click(screen.getByTestId("mode-tab-data"));
    expect(await screen.findByTestId("mode-page-data")).toBeTruthy();
    expect(loader).toHaveBeenCalledWith("2026-11-27", "data");
    expect(screen.getByTestId("data-commentary").textContent).toBe((data as { commentary: string }).commentary);
    expect(screen.getByTestId("data-metrics").querySelectorAll("tbody tr").length).toBe((data as { metrics: unknown[] }).metrics.length);
    expect(screen.getByTestId("chart-hourly").getAttribute("aria-label")).toMatch(/Busiest hour/);
    expect(screen.getByTestId("chart-trend")).toBeTruthy();
    const tab = screen.getByTestId("mode-tab-data");
    expect(tab.getAttribute("aria-selected")).toBe("true");
    await fireEvent.keyDown(tab, { key: "ArrowRight" });
    expect(await screen.findByTestId("mode-page-portfolio")).toBeTruthy();
    await fireEvent.keyDown(screen.getByTestId("mode-tab-portfolio"), { key: "End" });
    expect(await screen.findByTestId("mode-page-balance")).toBeTruthy();
    expect(screen.getByTestId("balance-ideas").children.length).toBe((balance as { suggestions: unknown[] }).suggestions.length);
  });

  it("portfolio: confirm, edit, reject and the roll-up (copy, never post)", async () => {
    api.portfolioDecide.mockResolvedValue({ ok: true, entry: {}, confirmed_total: 1 });
    api.portfolioRollup.mockResolvedValue({ kind: "week", key: "2026-W48", label: "Week of 23 November 2026", count: 1, bullets: ["Fixed the dedupe query (SQL)"],
      linkedin: "This week I fixed the dedupe query. #building", writer: "template", validation_status: "template", from: "", to: "", entries: [] });
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.assign(navigator, { clipboard: { writeText } });
    render(DayView, { date: "2026-11-27", mode: "portfolio", story, load });
    const entries = await screen.findAllByTestId("pf-entry");
    expect(entries.every((e) => e.dataset.status === "pending")).toBe(true);
    const ids = (portfolio as { entries: { candidate_id: string }[] }).entries.map((e) => e.candidate_id);
    await fireEvent.click(screen.getAllByTestId("pf-confirm")[0]);
    await waitFor(() => expect(screen.getAllByTestId("pf-entry")[0].dataset.status).toBe("confirmed"));
    expect(api.portfolioDecide).toHaveBeenCalledWith("2026-11-27", ids[0], "confirm", undefined);
    await fireEvent.click(screen.getAllByTestId("pf-edit")[0]);
    await fireEvent.input(screen.getByTestId("pf-title"), { target: { value: "Fixed the dedupe query" } });
    await fireEvent.input(screen.getByTestId("pf-skills"), { target: { value: "SQL, DuckDB" } });
    await fireEvent.click(screen.getByTestId("pf-save"));
    await waitFor(() => expect(api.portfolioDecide).toHaveBeenLastCalledWith("2026-11-27", ids[1], "confirm", expect.objectContaining({ title: "Fixed the dedupe query", skills: ["SQL", "DuckDB"] })));
    expect(await screen.findByText("Fixed the dedupe query")).toBeTruthy();
    await fireEvent.click(screen.getAllByTestId("pf-reject")[0]);
    await waitFor(() => expect(screen.getAllByTestId("pf-entry")[2].dataset.status).toBe("rejected"));
    expect(screen.getByTestId("portfolio-counts").textContent).toContain("0 waiting");
    await fireEvent.click(screen.getByTestId("rollup-week"));
    expect(await screen.findByTestId("rollup-linkedin")).toBeTruthy();
    expect(api.portfolioRollup).toHaveBeenCalledWith("week", "2026-W48");
    await fireEvent.click(screen.getByTestId("copy-linkedin"));
    expect(writeText).toHaveBeenCalledWith("This week I fixed the dedupe query. #building");
    expect(await screen.findByText("Copied")).toBeTruthy();
  });

  it("learner: yesterday's questions are answered today", async () => {
    api.learnerAnswer.mockResolvedValue({ ok: true, card: { box: 1, due: "2026-12-01" } });
    render(DayView, { date: "2026-11-28", mode: "learner", story, load });
    const cards = await screen.findAllByTestId("review-card");
    expect(cards.length).toBe(3);
    // the cloze card: neither the answer nor the note's sentence shows before "Show answer"
    const due = (learner28 as { review: { due: { question: string; answer: string; topic: string }[] } }).review.due;
    const k = due.findIndex((c) => c.question.includes("___"));
    const card = cards[k];
    expect(card.textContent).not.toContain(due[k].answer);
    expect(card.textContent).not.toContain(due[k].topic);
    expect(card.querySelector("[data-testid=review-label]")!.textContent).toContain("your note");
    await fireEvent.click(screen.getAllByRole("button", { name: "Show answer" })[k]);
    expect(screen.getByTestId("review-answer").textContent).toBe(due[k].answer);
    expect(card.textContent).toContain(due[k].topic);
    await fireEvent.click(screen.getAllByRole("button", { name: "Hide answer" })[0]);
    const id = (learner28 as { review: { due: { card_id: string }[] } }).review.due[0].card_id;
    await fireEvent.click(screen.getAllByTestId("review-remembered")[0]);
    await waitFor(() => expect(screen.getAllByTestId("review-card").length).toBe(2));
    expect(api.learnerAnswer).toHaveBeenCalledWith(id, "remembered", "2026-11-28");
    expect(screen.getByTestId("review-answered").textContent).toContain("next review 2026-12-01");
    await fireEvent.click(screen.getAllByTestId("review-skip")[0]);
    await waitFor(() => expect(screen.getAllByTestId("review-card").length).toBe(1));
  });

  it("a page that fails or is missing says so; Balance can be left out; read-only hides actions", async () => {
    render(DayView, { date: "2026-11-27", mode: "data", story, load: () => Promise.reject(new Error("no data for 2026-11-27")) });
    expect((await screen.findByRole("alert")).textContent).toContain("no data for 2026-11-27");
    document.body.innerHTML = "";
    render(DayView, { date: "2026-11-27", mode: "balance", modes: ["story", "data"], story, load });
    expect(screen.queryByTestId("mode-tab-balance")).toBeNull();
    expect(screen.getByTestId("story")).toBeTruthy(); // a hidden mode falls back to the story
    document.body.innerHTML = "";
    render(DayView, { date: "2026-11-27", mode: "portfolio", readonly: true, story, load });
    await screen.findAllByTestId("pf-entry");
    expect(screen.queryByTestId("pf-confirm")).toBeNull();
    expect(screen.queryByTestId("rollup-week")).toBeNull();
  });

  it("in Indonesian the review card also hides the answer until it is shown", async () => {
    setLang("id");
    try {
      render(DayView, { date: "2026-11-28", mode: "learner", story, load });
      const cards = await screen.findAllByTestId("review-card");
      const due = (learner28 as { review: { due: { question: string; answer: string; topic: string }[] } }).review.due;
      const k = due.findIndex((c) => c.question.includes("___"));
      expect(cards[k].textContent).not.toContain(due[k].answer);
      expect(cards[k].textContent).not.toContain(due[k].topic);
      expect(cards[k].querySelector("[data-testid=review-label]")!.textContent).toContain("catatanmu");
      await fireEvent.click(screen.getAllByRole("button", { name: "Lihat jawaban" })[k]);
      expect(screen.getByTestId("review-answer").textContent).toBe(due[k].answer);
    } finally {
      setLang("en");
    }
  });

  it("strings come from the shared catalog, English and Indonesian", () => {
    expect(t("ui.modes.portfolio.pending", { count: 2 })).toBe("2 waiting for you");
    expect(tl("id")("ui.modes.tabs.learner")).toBe("Belajar");
  });
});
