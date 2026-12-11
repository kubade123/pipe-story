// F2/I1 on the phone: bets and the rating from the saved copy; a tap shows at once and waits for the PC.
import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { describe, expect, it } from "vitest";
import BetSide from "$shared/BetSide.svelte";
import Rating from "$shared/Rating.svelte";
import { feedback, phoneFeedback } from "../lib/phone";

describe("phone bets and rating (browser stand-in)", () => {
  it("a rating tap comes back applied and counted as waiting for the PC", async () => {
    const r = await phoneFeedback.rate("2026-11-30", "no", ["too_long"]);
    expect(r.rating).toEqual({ rating: "no", reasons: ["too_long"] });
    expect(r.pending).toBeGreaterThan(0);
    expect((await feedback("2026-11-30")).rating?.rating).toBe("no");
    expect((await phoneFeedback.rate("2026-11-30", "none", [])).rating).toBeNull();
  });

  it("the Rating card works through the phone's source and says it waits for the PC", async () => {
    render(Rating, { date: "2026-12-01", source: phoneFeedback });
    await fireEvent.click(screen.getByTestId("rate-so"));
    await waitFor(() => expect(screen.getByTestId("rate-reasons")).toBeTruthy());
    await fireEvent.click(screen.getByTestId("reason-not_funny"));
    await waitFor(async () => expect((await feedback("2026-12-01")).rating?.reasons).toEqual(["not_funny"]));
    expect(screen.getByTestId("rate-thanks").textContent).toMatch(/Waiting for the PC/);
  });

  it("no side buttons for a prediction without a claim", async () => {
    render(BetSide, { date: "2026-12-02", source: phoneFeedback });
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByTestId("bet-side")).toBeNull();
  });
});
