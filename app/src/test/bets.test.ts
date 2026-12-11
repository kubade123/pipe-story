// F2 predictions as bets (the side buttons, "Prediksi kemarin") and I1 the story rating.
import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { afterEach, describe, expect, it } from "vitest";
import { setLang } from "../lib/i18n.svelte";
import type { FeedbackSource, FeedbackView } from "../lib/bets";
import BetSide from "../lib/BetSide.svelte";
import BetYesterday from "../lib/BetYesterday.svelte";
import Rating from "../lib/Rating.svelte";
import { betsMock, ratingsMock } from "../lib/bets-mock";

describe("bets mock (the browser stand-in for the pipeline)", () => {
  it("keeps the side taken and gives it back", () => {
    betsMock(["bets", "side", "--date", "2026-11-30", "--side", "agree"]);
    expect((betsMock(["bets", "show", "--date", "2026-11-30"]) as { own: { side: string } }).own.side).toBe("agree");
    betsMock(["bets", "side", "--date", "2026-11-30", "--side", "none"]);
    expect((betsMock(["bets", "show", "--date", "2026-11-30"]) as { own: { side: string | null } }).own.side).toBeNull();
  });
});

describe("Rating", () => {
  it("one tap saves; so-so and no offer reasons; a second tap takes it back", async () => {
    render(Rating, { date: "2026-11-30" });
    expect(screen.getByText("Does this feel like your day?")).toBeTruthy();
    expect(screen.queryByTestId("rate-reasons")).toBeNull();
    await fireEvent.click(screen.getByTestId("rate-no"));
    await waitFor(() => expect(screen.getByTestId("rate-reasons")).toBeTruthy());
    await fireEvent.click(screen.getByTestId("reason-too_long"));
    await waitFor(() => expect((ratingsMock(["ratings", "get", "--date", "2026-11-30"]) as { rating: { rating: string; reasons: string[] } }).rating)
      .toMatchObject({ rating: "no", reasons: ["too_long"] }));
    await fireEvent.click(screen.getByTestId("rate-no"));
    await waitFor(() => expect((ratingsMock(["ratings", "get", "--date", "2026-11-30"]) as { rating: unknown }).rating).toBeNull());
    expect(screen.queryByTestId("rate-reasons")).toBeNull();
  });

});

describe("bets in an episode", () => {
  it("shows nothing without data (a plain browser, no checkable prediction)", async () => {
    render(BetSide, { date: "2026-11-30" });
    render(BetYesterday, { date: "2026-11-30" });
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByTestId("bet-side")).toBeNull();
    expect(screen.queryByTestId("bet-yesterday")).toBeNull();
  });
});

// the cards are app chrome: they follow the UI language, whatever language the episode was written in
describe("the cards follow the app's UI language", () => {
  afterEach(() => setLang("en"));
  const view: FeedbackView = {
    yesterday: { date: "2026-11-29", prediction: "My prediction: a quiet one.", verdict: "hit", you_right: true },
    checkable: true, side: null, rating: { rating: "so", reasons: ["too_long"] }, score: { narrator: { hit: 5, of: 8 }, you: { right: 3, of: 5 }, unknown: 0 }, pending: 1,
  };
  const source: FeedbackSource = { read: async () => view, side: async () => view, rate: async () => view };

  it("Indonesian UI: Indonesian cards, the English prediction text stays as written", async () => {
    setLang("id");
    render(Rating, { date: "2026-11-30", source });
    render(BetSide, { date: "2026-11-30", source });
    render(BetYesterday, { date: "2026-11-30", source });
    await screen.findByTestId("bet-yesterday");
    for (const w of ["Kerasa kayak hari gua?", "Lumayan", "Terlalu panjang", "Lo tim siapa?", "Setuju", "Ga setuju", "Prediksi kemarin", "kebukti", "Narator 5/8", "Lo 3/5"])
      expect(document.body.textContent).toContain(w);
    for (const w of ["Yesterday's prediction", "Whose side", "Does this feel", "Too long", "Agree"]) expect(document.body.textContent).not.toContain(w);
    expect(document.body.textContent).toContain("My prediction: a quiet one.");
  });

  it("English UI: English cards", async () => {
    setLang("en");
    render(BetYesterday, { date: "2026-11-30", source });
    await screen.findByTestId("bet-yesterday");
    expect(document.body.textContent).toContain("Yesterday's prediction");
    expect(document.body.textContent).toContain("Narrator 5/8");
  });
});
