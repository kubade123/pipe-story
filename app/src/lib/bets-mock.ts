// Browser-only stand-in for `pipestory bets ...` and `pipestory ratings ...` (vite dev preview, screenshots, tests).
import type { BetsShow, FeedbackView, RatingRow, RatingSummary, Side } from "./bets";

const configured = typeof location !== "undefined" && new URLSearchParams(location.search).has("configured");
const sides = new Map<string, Side>();
const rated = new Map<string, RatingRow>();
if (configured) rated.set("2026-11-27", { rating: "so", reasons: ["too_long"], ms: 0 });

export function betsMock(args: string[]): unknown {
  const opt = (k: string) => { const i = args.indexOf(k); return i >= 0 ? args[i + 1] : undefined; };
  const date = opt("--date") ?? "";
  if (args[1] === "side") {
    const s = opt("--side");
    if (s === "agree" || s === "disagree") sides.set(date, s); else sides.delete(date);
    return { ok: true, date, side: sides.get(date) ?? null };
  }
  const out: BetsShow = {
    date,
    yesterday: configured && date === "2026-11-29"
      ? { date: "2026-11-28", prediction: "Tebakanku: besok waktu layarmu lebih sedikit dari hari ini.", verdict: "hit", side: "agree", you_right: true }
      : null,
    own: { checkable: configured, side: sides.get(date) ?? null },
    score: configured
      ? { narrator: { hit: 5, of: 8 }, you: { right: 3, of: 5 }, unknown: 2 }
      : { narrator: { hit: 0, of: 0 }, you: { right: 0, of: 0 }, unknown: 0 },
  };
  return out;
}

export function ratingsMock(args: string[]): unknown {
  const opt = (k: string) => { const i = args.indexOf(k); return i >= 0 ? args[i + 1] : undefined; };
  const date = opt("--date") ?? "";
  if (args[1] === "set") {
    const r = opt("--rating");
    if (r === "yes" || r === "so" || r === "no") {
      const reasons = r === "yes" ? [] : (opt("--reasons") ?? "").split(",").filter(Boolean);
      rated.set(date, { rating: r, reasons: reasons as RatingRow["reasons"], ms: Date.now() });
    } else rated.delete(date);
    return { ok: true, date, rating: rated.get(date) ?? null };
  }
  if (args[1] === "summary") {
    const rows = [...rated.values()];
    const why = new Map<string, number>();
    rows.forEach((x) => x.reasons.forEach((r) => why.set(r, (why.get(r) ?? 0) + 1)));
    const base = configured ? { yes: 9, so: 4, no: 2 } : { yes: 0, so: 0, no: 0 };
    const s: RatingSummary = {
      days: 30, total: base.yes + base.so + base.no + rows.length,
      yes: base.yes + rows.filter((x) => x.rating === "yes").length,
      so: base.so + rows.filter((x) => x.rating === "so").length,
      no: base.no + rows.filter((x) => x.rating === "no").length,
      reasons: configured ? [{ reason: "too_long", n: 4 }, { reason: "not_funny", n: 2 }] : [],
    };
    return s;
  }
  return { date, rating: rated.get(date) ?? null };
}

// The phone's browser stand-in: the same data, with taps counted as waiting for the PC until a sync.
export const feedbackMock = {
  pending: 0,
  view(date: string): FeedbackView {
    const b = betsMock(["bets", "show", "--date", date]) as BetsShow;
    const r = (ratingsMock(["ratings", "get", "--date", date]) as { rating: RatingRow | null }).rating;
    return {
      yesterday: b.yesterday && { date: b.yesterday.date, prediction: b.yesterday.prediction, verdict: b.yesterday.verdict },
      checkable: b.own.checkable, side: b.own.side, rating: r ? { rating: r.rating, reasons: r.reasons } : null,
      score: b.score, pending: feedbackMock.pending,
    };
  },
  side(date: string, side: string): FeedbackView { betsMock(["bets", "side", "--date", date, "--side", side]); feedbackMock.pending++; return feedbackMock.view(date); },
  rate(date: string, rating: string, reasons: string[]): FeedbackView { ratingsMock(["ratings", "set", "--date", date, "--rating", rating, "--reasons", reasons.join(",")]); feedbackMock.pending++; return feedbackMock.view(date); },
};
