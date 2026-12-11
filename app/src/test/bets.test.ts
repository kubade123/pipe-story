// F2 predictions as bets (the side buttons, "Prediksi kemarin") and I1 the story rating.
import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { describe, expect, it } from "vitest";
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

  it("speaks Indonesian in an Indonesian episode", () => {
    render(Rating, { date: "2026-11-30", storyLang: "id" });
    expect(screen.getByText("Kerasa kayak hari gua?")).toBeTruthy();
    expect(screen.getByText("Lumayan")).toBeTruthy();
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
